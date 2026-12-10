import struct
from datetime import datetime

import pytest

import data as D
import feed as F

SEG = {"IDX_I": 0, "NSE_FNO": 2}


def hdr(code, length, seg, sid):
    return struct.pack("<BHBi", code, length, SEG[seg], int(sid))


def ticker(sid, ltp, ltt, seg="IDX_I"):
    return hdr(2, 16, seg, sid) + struct.pack("<fi", ltp, ltt)


def full(sid, ltp, ltt, volume, atp=0.0, oi=0, bids=None, asks=None, ltq=75, seg="NSE_FNO"):
    body = struct.pack("<fHifiiiiiiffff", ltp, ltq, ltt, atp, volume, 1000, 2000, oi, oi, oi, ltp, ltp, ltp, ltp)
    bids = bids or [(ltp - 0.1 * (k + 1), 100) for k in range(5)]
    asks = asks or [(ltp + 0.1 * (k + 1), 100) for k in range(5)]
    depth = b"".join(struct.pack("<iiHHff", bq, aq, 1, 1, bp, ap) for (bp, bq), (ap, aq) in zip(bids, asks))
    pk = hdr(8, 162, seg, sid) + body + depth
    assert len(pk) == 162
    return pk


def oi_packet(sid, oi):
    return hdr(5, 12, "NSE_FNO", sid) + struct.pack("<i", oi)


def disconnect(code):
    return hdr(50, 10, "NSE_FNO", 0) + struct.pack("<h", code)


def depth20(sid, side, levels, seg="NSE_FNO"):
    code = 41 if side == "bid" else 51
    head = struct.pack("<HBBiI", 332, code, SEG[seg], int(sid), 7)
    body = b"".join(struct.pack("<dII", p, q, 3) for p, q in levels)
    return head + body


class FakeClock:
    def __init__(self, t):
        self.t = float(t)

    def ts(self):
        return self.t

    def now(self):
        return D.ist_from_epoch(self.t)


def at(hhmmss):
    return D.epoch_from_ist(datetime.fromisoformat("2026-12-07T" + hhmmss))


# ----------------------------------------------------------------- parsers
def test_parse_market_feed_stacked_packets():
    t = int(at("10:00:01"))
    msg = ticker(13, 26012.5, t) + full(58875, 26100.0, t, 123456, atp=26090.5, oi=9876543) + oi_packet(58875, 9876600)
    out = F.parse_market_feed(msg)
    assert [p["code"] for p in out] == [2, 8, 5]
    assert out[0]["security_id"] == "13" and out[0]["segment"] == "IDX_I"
    assert out[0]["ltp"] == pytest.approx(26012.5) and out[0]["ltt"] == t
    f = out[1]
    assert f["segment"] == "NSE_FNO" and f["volume"] == 123456 and f["oi"] == 9876543
    assert f["atp"] == pytest.approx(26090.5, abs=0.01)
    assert len(f["bids"]) == 5 and f["bids"][0][1] == 100 and f["asks"][0][0] == pytest.approx(26100.1, abs=1e-3)
    assert out[2]["oi"] == 9876600


def test_parse_disconnect_and_truncated():
    out = F.parse_market_feed(disconnect(807))
    assert out[0]["code"] == 50 and out[0]["reason"] == 807
    assert F.parse_market_feed(full(1, 10.0, 1, 1)[:100]) == []      # incomplete packet is ignored


def test_parse_depth20():
    lv = [(26100.0 - k * 0.1, 50 + k) for k in range(20)]
    msg = depth20(58875, "bid", lv) + depth20(58875, "ask", [(p + 5, q) for p, q in lv])
    out = F.parse_depth20(msg)
    assert [p["side"] for p in out] == ["bid", "ask"]
    assert out[0]["levels"][0] == (26100.0, 50, 3) and len(out[1]["levels"]) == 20


# --------------------------------------------------------------- live state
@pytest.fixture
def live(cfg):
    clock = FakeClock(at("09:59:00"))
    st = F.LiveState(cfg, clock)
    st.register("58875", "NSE_FNO", flow=True)
    st.register("13", "IDX_I", flow=False)
    st.on_connected(True)
    return st, clock


def feed_at(st, clock, t, packets):
    clock.t = t
    st.on_market_packets(F.parse_market_feed(packets), recv=t)


def test_candle_flow_volume_delta_depth_vwap(live):
    st, clock = live
    start = at("10:00:00")
    vol = 1000
    # first packet only seeds the cumulative volume (no trade counted)
    feed_at(st, clock, start + 0.5, full(58875, 26100.0, int(start), vol, atp=26050, oi=500))
    px = 26100.0
    for i in range(1, 280):
        t = start + 0.5 + i
        side = 1 if i % 3 else -1                     # 2/3 of the trades lift the ask
        prev_bid, prev_ask = px - 0.1, px + 0.1
        trade = prev_ask if side > 0 else prev_bid
        vol += 100
        bids = [(trade - 0.1 * (k + 1), 300) for k in range(5)]   # bid-heavy book (ratio 1.5)
        asks = [(trade + 0.1 * (k + 1), 200) for k in range(5)]
        feed_at(st, clock, t, full(58875, trade, int(t), vol, atp=26050 + i * 0.01, oi=500 + i, bids=bids, asks=asks))
        px = trade
        st.sample_depth(t)
    res = st.close_candle("58875", int(start))
    assert res["present"] and res["complete"]
    assert res["volume"] == pytest.approx(279 * 100)
    buys = sum(1 for i in range(1, 280) if i % 3)
    assert res["buy_vol"] == pytest.approx(buys * 100)
    assert res["delta"] == pytest.approx((buys - (279 - buys)) * 100)
    assert res["imbalance"] == pytest.approx(1.5)
    assert res["depth_samples"] == 279 and res["depth_src"] == "5"
    assert res["oi"] == 500 + 279 and res["atp"] == pytest.approx(26050 + 2.79, abs=0.01)
    assert res["open"] == pytest.approx(26100.1, abs=0.01) and res["max_gap"] < 21


def test_twenty_level_depth_preferred_when_streaming(live):
    st, clock = live
    start = at("10:00:00")
    feed_at(st, clock, start + 1, full(58875, 26100.0, int(start), 1000))
    clock.t = start + 2
    st.on_depth20_packets(F.parse_depth20(depth20(58875, "bid", [(26099.9 - k * 0.1, 10) for k in range(20)])),
                          recv=start + 2)
    st.on_depth20_packets(F.parse_depth20(depth20(58875, "ask", [(26100.1 + k * 0.1, 40) for k in range(20)])),
                          recv=start + 2)
    st.sample_depth(start + 2)
    res = st.close_candle("58875", int(start))
    assert st.depth20_ok and res["depth_src"] == "20"
    assert res["imbalance"] == pytest.approx(0.25)


def test_partial_candle_after_connect(cfg):
    clock = FakeClock(at("10:02:00"))
    st = F.LiveState(cfg, clock)
    st.register("58875", "NSE_FNO", flow=True)
    st.on_connected(True)                                # connected mid-candle
    feed_at(st, clock, at("10:02:01"), full(58875, 26100.0, int(at("10:02:01")), 1000))
    feed_at(st, clock, at("10:02:02"), full(58875, 26100.2, int(at("10:02:02")), 1100))
    res = st.close_candle("58875", int(at("10:00:00")))
    assert res["present"] and not res["complete"]


def test_ltt_offset_detection_ist_shifted(cfg):
    clock = FakeClock(at("10:00:00"))
    st = F.LiveState(cfg, clock)
    st.register("13", "IDX_I")
    st.on_connected(True)
    for i in range(20):
        t = at("10:04:40") + i            # LTT stamped as IST wall clock seconds
        feed_at(st, clock, t + 0.3, ticker(13, 26000 + i, int(t) + 19800))
    assert st.ltt_offset == 19800
    # a tick traded at 10:04:59.9 but received after the boundary lands in the 10:00 candle
    feed_at(st, clock, at("10:05:00.4"), ticker(13, 26050.0, int(at("10:04:59")) + 19800))
    res = st.close_candle("13", int(at("10:00:00")))
    assert res["close"] == pytest.approx(26050.0)


def test_fatal_disconnect_sets_flag(live):
    st, clock = live
    feed_at(st, clock, at("10:00:00"), disconnect(807))
    assert st.fatal == 807


def test_quote_reader(live):
    st, clock = live
    feed_at(st, clock, at("10:00:01"), full(58875, 26100.0, int(at("10:00:01")), 1000))
    clock.t = at("10:00:03")
    ltp, bid, ask, age = st.quote("58875")
    assert ltp == pytest.approx(26100.0) and bid == pytest.approx(26099.9, abs=1e-3) and age == pytest.approx(2.0)


def test_minute_bars_for_vpin_from_cumulative_volume(live):
    st, clock = live
    start = at("10:00:00")
    feed_at(st, clock, start + 0.5, full(58875, 26100.0, int(start), 1000))      # seeds the cumulative volume
    feed_at(st, clock, start + 10, full(58875, 26101.0, int(start + 10), 1300))
    feed_at(st, clock, start + 50, full(58875, 26099.0, int(start + 50), 1500))
    feed_at(st, clock, start + 70, full(58875, 26104.0, int(start + 70), 1650))
    st.on_connected(False)                                                        # 40 s outage ...
    st.on_connected(True)
    feed_at(st, clock, start + 115, full(58875, 26098.0, int(start + 115), 2650))  # ... its volume is not lost
    feed_at(st, clock, start + 130, full(58875, 26097.0, int(start + 130), 2700))
    feed_at(st, clock, start + 140, ticker(13, 26000.0, int(start + 140)))         # index ticks build no bars
    bars = st.minute_bars("58875", start, start + 120)
    assert [b["start"] for b in bars] == [start, start + 60]                     # 10:02 still open
    assert bars[0]["volume"] == 500 and bars[0]["open"] == 26101.0 and bars[0]["close"] == 26099.0
    assert bars[0]["high"] == 26101.0 and bars[0]["low"] == 26099.0
    assert bars[1]["volume"] == 1150 and bars[1]["close"] == 26098.0
    assert st.minute_bars("58875", start + 60, start + 180)[-1]["volume"] == 50
    assert st.minute_bars("13", start, start + 180) == []
    assert len(st.minute_bars("58875", start, start + 120)) == 2                  # reading does not consume
