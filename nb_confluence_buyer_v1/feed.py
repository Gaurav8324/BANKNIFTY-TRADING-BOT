"""
feed.py - DhanHQ v2 WebSocket feeds and live per-candle state.

* MarketFeed: wss://api-feed.dhan.co (binary, little-endian). Full packets
  (code 8, 162 bytes: LTP/LTQ/LTT/ATP/volume/OI + 5-level depth) for futures and
  the open option; Ticker packets (code 2) for the indices.
* Depth20Feed: wss://depth-api-feed.dhan.co/twentydepth (code 41 bid / 51 ask,
  20 x {f64 price, u32 qty, u32 orders}). Optional: if the plan or the server
  refuses it we fall back to the 5-level depth inside Full packets.
* LiveState: latest quote per instrument + one open "bucket" per 5-min candle
  per instrument with OHLC, volume, buy/sell-classified volume (quote rule with
  tick-rule fallback), 1-second depth samples, OI and ATP (the exchange's
  session VWAP) at candle close; plus 1-minute OHLCV bars of the futures (for
  VPIN). Bar volume comes from the cumulative day volume in each packet, so a
  short disconnect loses no volume: it lands in the first minute after it.

Both feeds run in daemon threads, reconnect with backoff and re-subscribe.
Packets can arrive stacked in one WebSocket message; we split by packet size.
"""

import json
import logging
import struct
import threading
import time
from collections import deque

log = logging.getLogger("nbcb.feed")

CANDLE = 300
SEG_NAME = {0: "IDX_I", 1: "NSE_EQ", 2: "NSE_FNO", 3: "NSE_CURRENCY", 4: "BSE_EQ", 5: "MCX_COMM",
            7: "BSE_CURRENCY", 8: "BSE_FNO"}
FEED_SIZES = {2: 16, 4: 50, 5: 12, 6: 16, 7: 8, 8: 162, 50: 10}
REQ_TICKER, REQ_QUOTE, REQ_FULL = 15, 17, 21
DISCONNECT_REASONS = {805: "too many connections/requests", 806: "Data APIs not subscribed",
                      807: "access token expired", 808: "authentication failed", 809: "access token invalid",
                      810: "client id invalid"}
FATAL_DISCONNECTS = {806, 807, 808, 809, 810}

_TICK = struct.Struct("<fi")
_QUOTE = struct.Struct("<fHifiiiffff")
_FULL = struct.Struct("<fHifiiiiiiffff")
_DEPTH5 = struct.Struct("<iiHHff")
_DEPTH20 = struct.Struct("<dII")


# --------------------------------------------------------------------------- #
# binary parsers
# --------------------------------------------------------------------------- #
def parse_market_feed(buf):
    """Split and decode one WebSocket message from the market feed."""
    out = []
    i, n = 0, len(buf)
    while i + 8 <= n:
        code = buf[i]
        seg = buf[i + 3]
        sid = struct.unpack_from("<i", buf, i + 4)[0]
        size = FEED_SIZES.get(code)
        if size is None:
            hdr_len = struct.unpack_from("<H", buf, i + 1)[0]
            size = hdr_len if 8 <= hdr_len <= n - i else 0
            if not size:
                break
        if i + size > n:
            break
        p = {"code": code, "segment": SEG_NAME.get(seg, str(seg)), "security_id": str(sid)}
        if code == 2:
            p["ltp"], p["ltt"] = _TICK.unpack_from(buf, i + 8)
        elif code == 4:
            (p["ltp"], p["ltq"], p["ltt"], p["atp"], p["volume"], p["total_sell"], p["total_buy"],
             p["day_open"], p["day_close"], p["day_high"], p["day_low"]) = _QUOTE.unpack_from(buf, i + 8)
        elif code == 5:
            p["oi"] = struct.unpack_from("<i", buf, i + 8)[0]
        elif code == 6:
            p["prev_close"], p["prev_oi"] = _TICK.unpack_from(buf, i + 8)
        elif code == 8:
            (p["ltp"], p["ltq"], p["ltt"], p["atp"], p["volume"], p["total_sell"], p["total_buy"], p["oi"],
             p["oi_high"], p["oi_low"], p["day_open"], p["day_close"], p["day_high"],
             p["day_low"]) = _FULL.unpack_from(buf, i + 8)
            bids, asks = [], []
            for k in range(5):
                bq, aq, bo, ao, bp, ap = _DEPTH5.unpack_from(buf, i + 62 + 20 * k)
                bids.append((bp, bq, bo))
                asks.append((ap, aq, ao))
            p["bids"], p["asks"] = bids, asks
        elif code == 50:
            p["reason"] = struct.unpack_from("<h", buf, i + 8)[0]
        out.append(p)
        i += size
    return out


def parse_depth20(buf):
    """Split and decode one message from the 20-level depth feed."""
    out = []
    i, n = 0, len(buf)
    while i + 12 <= n:
        hdr_len = struct.unpack_from("<H", buf, i)[0]
        code = buf[i + 2]
        seg = buf[i + 3]
        sid = struct.unpack_from("<i", buf, i + 4)[0]
        if code in (41, 51):
            size = 12 + 20 * 16
        elif code == 50:
            size = 14
        else:
            size = hdr_len if 12 <= hdr_len <= n - i else 0
            if not size:
                break
        if i + size > n:
            break
        p = {"code": code, "segment": SEG_NAME.get(seg, str(seg)), "security_id": str(sid)}
        if code in (41, 51):
            levels = []
            for k in range(20):
                price, qty, orders = _DEPTH20.unpack_from(buf, i + 12 + 16 * k)
                levels.append((price, qty, orders))
            p["side"] = "bid" if code == 41 else "ask"
            p["levels"] = levels
        elif code == 50:
            p["reason"] = struct.unpack_from("<h", buf, i + 12)[0]
        out.append(p)
        i += size
    return out


# --------------------------------------------------------------------------- #
# live state
# --------------------------------------------------------------------------- #
class Bucket:
    __slots__ = ("start", "open", "high", "low", "close", "volume", "buy_vol", "sell_vol", "n_trades",
                 "bid_sum", "ask_sum", "ratio_sum", "n_samples", "depth_src", "oi", "atp",
                 "first_recv", "last_recv", "max_gap", "complete")

    def __init__(self, start, complete):
        self.start = start
        self.open = self.high = self.low = self.close = None
        self.volume = self.buy_vol = self.sell_vol = 0.0
        self.n_trades = 0
        self.bid_sum = self.ask_sum = self.ratio_sum = 0.0
        self.n_samples = 0
        self.depth_src = ""
        self.oi = None
        self.atp = None
        self.first_recv = None
        self.last_recv = None
        self.max_gap = 0.0
        self.complete = complete

    def price(self, px):
        if self.open is None:
            self.open = self.high = self.low = px
        else:
            self.high = max(self.high, px)
            self.low = min(self.low, px)
        self.close = px


class Inst:
    __slots__ = ("security_id", "segment", "flow", "ltp", "ltt", "atp", "volume", "oi", "total_buy",
                 "total_sell", "bids", "asks", "d20_bid", "d20_ask", "d20_bid_ts", "d20_ask_ts",
                 "bid_ts", "last_trade_px", "last_side", "recv_ts", "packets", "buckets", "minutes",
                 "connected_since")

    def __init__(self, security_id, segment, flow):
        self.security_id = security_id
        self.segment = segment
        self.flow = flow
        self.ltp = self.ltt = self.atp = self.volume = self.oi = None
        self.total_buy = self.total_sell = None
        self.bids = self.asks = None
        self.d20_bid = self.d20_ask = None
        self.d20_bid_ts = self.d20_ask_ts = 0.0
        self.bid_ts = 0.0
        self.last_trade_px = None
        self.last_side = 0
        self.recv_ts = 0.0
        self.packets = 0
        self.buckets = {}
        self.minutes = {}             # minute start -> [open, high, low, close, volume] (futures only)
        self.connected_since = None


class LiveState:
    """Thread-safe store fed by the WebSocket threads, read by the strategy loop."""

    def __init__(self, cfg, clock):
        self.cfg = cfg
        self.clock = clock
        self.lock = threading.RLock()
        self.inst = {}
        self.ltt_offset = None        # 0 if LTT is true epoch, 19800 if IST-shifted; detected at runtime
        self._ltt_votes = deque(maxlen=31)
        self.fatal = None
        self.depth20_ok = False
        self.feed_connected = False
        self._sampler = None
        self._stop = threading.Event()

    # -- registration --------------------------------------------------------
    def register(self, security_id, segment, flow=False):
        with self.lock:
            sid = str(security_id)
            if sid not in self.inst:
                self.inst[sid] = Inst(sid, segment, flow)
            else:
                self.inst[sid].flow = self.inst[sid].flow or flow
            return self.inst[sid]

    def on_connected(self, connected):
        with self.lock:
            self.feed_connected = connected
            now = self.clock.ts()
            for it in self.inst.values():
                if connected:
                    if it.connected_since is None:
                        it.connected_since = now
                else:
                    it.connected_since = None
                    for b in it.buckets.values():
                        b.complete = False

    # -- time helpers ----------------------------------------------------------
    def _event_ts(self, ltt, recv):
        if ltt and ltt > 0:
            if self.ltt_offset is None:
                d = ltt - recv
                if abs(d - 19800) < 900:
                    self._ltt_votes.append(19800)
                elif abs(d) < 900:
                    self._ltt_votes.append(0)
                if len(self._ltt_votes) >= 15:
                    self.ltt_offset = max(set(self._ltt_votes), key=list(self._ltt_votes).count)
                    log.info("Feed LTT epoch offset detected: %+d s", self.ltt_offset)
            if self.ltt_offset is not None:
                ev = ltt - self.ltt_offset
                if abs(ev - recv) <= 3.0:
                    return ev
        return recv

    def _bucket(self, it, ts):
        start = int(ts // CANDLE) * CANDLE
        b = it.buckets.get(start)
        if b is None:
            complete = it.connected_since is not None and it.connected_since <= start + 1.0
            b = Bucket(start, complete)
            it.buckets[start] = b
            if len(it.buckets) > 4:
                for k in sorted(it.buckets)[:-4]:
                    del it.buckets[k]
        return b

    def _touch(self, it, b, recv):
        if b.last_recv is not None:
            b.max_gap = max(b.max_gap, recv - b.last_recv)
        else:
            gap0 = recv - b.start
            if gap0 > 0:
                b.max_gap = max(b.max_gap, gap0)
            b.first_recv = recv
        b.last_recv = recv

    # -- feed callbacks ----------------------------------------------------------
    def on_market_packets(self, packets, recv=None):
        recv = self.clock.ts() if recv is None else recv
        with self.lock:
            for p in packets:
                code = p["code"]
                if code == 50:
                    reason = int(p.get("reason", 0))
                    log.error("Market feed disconnect packet: %s %s", reason, DISCONNECT_REASONS.get(reason, ""))
                    if reason in FATAL_DISCONNECTS:
                        self.fatal = reason
                    continue
                it = self.inst.get(p["security_id"])
                if it is None:
                    continue
                it.packets += 1
                it.recv_ts = recv
                if code == 2:
                    self._on_ticker(it, p, recv)
                elif code == 8:
                    self._on_full(it, p, recv)
                elif code == 4:
                    self._on_full(it, p, recv)   # same trade fields, no depth/OI
                elif code == 5:
                    it.oi = p["oi"]
                    b = self._bucket(it, recv)
                    b.oi = p["oi"]

    def _on_ticker(self, it, p, recv):
        ltp = float(p["ltp"])
        if ltp <= 0:
            return
        it.ltp = ltp
        it.ltt = p["ltt"]
        b = self._bucket(it, self._event_ts(p["ltt"], recv))
        self._touch(it, b, recv)
        b.price(ltp)

    def _on_full(self, it, p, recv):
        ltp = float(p["ltp"])
        vol = p.get("volume")
        prev_vol = it.volume
        prev_bid, prev_ask = self.best_bid_ask(it)
        ev = self._event_ts(p.get("ltt"), recv)
        b = self._bucket(it, ev)
        self._touch(it, b, recv)
        if vol is not None and prev_vol is not None and vol > prev_vol and ltp > 0:
            dv = float(vol - prev_vol)
            if prev_ask and ltp >= prev_ask:
                side = 1
            elif prev_bid and ltp <= prev_bid:
                side = -1
            elif it.last_trade_px is not None and ltp > it.last_trade_px:
                side = 1
            elif it.last_trade_px is not None and ltp < it.last_trade_px:
                side = -1
            else:
                side = it.last_side
            b.volume += dv
            b.n_trades += 1
            if side > 0:
                b.buy_vol += dv
            elif side < 0:
                b.sell_vol += dv
            b.price(ltp)
            it.last_trade_px = ltp
            it.last_side = side
            if it.flow:
                self._minute(it, ev, ltp, dv)
        if ltp > 0:
            it.ltp = ltp
        it.ltt = p.get("ltt")
        if vol is not None:
            it.volume = vol
        if p.get("atp"):
            it.atp = float(p["atp"])
            b.atp = it.atp
        if p.get("oi"):
            it.oi = p["oi"]
            b.oi = p["oi"]
        if p.get("total_buy") is not None:
            it.total_buy, it.total_sell = p["total_buy"], p["total_sell"]
        if p.get("bids"):
            it.bids, it.asks = p["bids"], p["asks"]
            it.bid_ts = recv

    @staticmethod
    def _minute(it, ev, px, dv):
        m = int(ev // 60) * 60
        mb = it.minutes.get(m)
        if mb is None:
            mb = it.minutes[m] = [px, px, px, px, 0.0]
            if len(it.minutes) > 30:
                for k in sorted(it.minutes)[:-30]:
                    del it.minutes[k]
        mb[1] = max(mb[1], px)
        mb[2] = min(mb[2], px)
        mb[3] = px
        mb[4] += dv

    def on_depth20_packets(self, packets, recv=None):
        recv = self.clock.ts() if recv is None else recv
        with self.lock:
            for p in packets:
                if p["code"] == 50:
                    reason = int(p.get("reason", 0))
                    log.error("20-depth feed disconnect packet: %s %s", reason, DISCONNECT_REASONS.get(reason, ""))
                    continue
                it = self.inst.get(p["security_id"])
                if it is None:
                    continue
                if p["side"] == "bid":
                    it.d20_bid, it.d20_bid_ts = p["levels"], recv
                else:
                    it.d20_ask, it.d20_ask_ts = p["levels"], recv
                self.depth20_ok = True

    # -- readers ---------------------------------------------------------------------
    def best_bid_ask(self, it):
        now = self.clock.ts()
        bid = ask = None
        if it.d20_bid and now - it.d20_bid_ts < 5 and it.d20_bid[0][0] > 0:
            bid = it.d20_bid[0][0]
        if it.d20_ask and now - it.d20_ask_ts < 5 and it.d20_ask[0][0] > 0:
            ask = it.d20_ask[0][0]
        if it.bids and (bid is None or it.bid_ts >= it.d20_bid_ts):
            if it.bids[0][0] > 0:
                bid = it.bids[0][0]
        if it.asks and (ask is None or it.bid_ts >= it.d20_ask_ts):
            if it.asks[0][0] > 0:
                ask = it.asks[0][0]
        return bid, ask

    def quote(self, security_id):
        """Latest (ltp, bid, ask, age_seconds) or None."""
        with self.lock:
            it = self.inst.get(str(security_id))
            if it is None or it.ltp is None:
                return None
            bid, ask = self.best_bid_ask(it)
            return it.ltp, bid, ask, self.clock.ts() - it.recv_ts

    def snapshot(self, security_id):
        with self.lock:
            it = self.inst.get(str(security_id))
            if it is None:
                return None
            return {"ltp": it.ltp, "oi": it.oi, "atp": it.atp, "volume": it.volume, "recv_ts": it.recv_ts,
                    "packets": it.packets}

    def depth_totals(self, it, now):
        mode = str(self.cfg.DEPTH_SOURCE).lower()
        if mode in ("auto", "20") and it.d20_bid and it.d20_ask and now - it.d20_bid_ts < 5 \
                and now - it.d20_ask_ts < 5:
            return sum(q for _, q, _ in it.d20_bid), sum(q for _, q, _ in it.d20_ask), "20"
        if mode == "totals" and it.total_buy is not None and now - it.recv_ts < 30:
            return float(it.total_buy), float(it.total_sell), "totals"
        if mode in ("auto", "5", "20") and it.bids and now - it.bid_ts < 30:
            return sum(q for _, q, _ in it.bids), sum(q for _, q, _ in it.asks), "5"
        return None

    def sample_depth(self, now=None):
        now = self.clock.ts() if now is None else now
        with self.lock:
            for it in self.inst.values():
                if not it.flow:
                    continue
                tot = self.depth_totals(it, now)
                if tot is None:
                    continue
                bq, aq, src = tot
                b = self._bucket(it, now)
                b.bid_sum += bq
                b.ask_sum += aq
                if aq > 0:
                    b.ratio_sum += bq / aq
                b.n_samples += 1
                if src not in b.depth_src:
                    b.depth_src += src if not b.depth_src else "+" + src

    def start_sampler(self):
        if self._sampler is not None:
            return

        def loop():
            period = float(self.cfg.DEPTH_SAMPLE_SECONDS)
            nxt = time.monotonic()
            while not self._stop.is_set():
                try:
                    self.sample_depth()
                except Exception as e:  # never let the sampler die
                    log.warning("depth sampler error: %s", e)
                nxt += period
                time.sleep(max(0.05, nxt - time.monotonic()))

        self._sampler = threading.Thread(target=loop, name="depth-sampler", daemon=True)
        self._sampler.start()

    def stop(self):
        self._stop.set()

    def minute_bars(self, security_id, since, before):
        """Closed 1-minute bars (start >= since, start + 60 <= before), oldest first; bars stay available."""
        with self.lock:
            it = self.inst.get(str(security_id))
            if it is None:
                return []
            return [{"start": m, "open": b[0], "high": b[1], "low": b[2], "close": b[3], "volume": b[4]}
                    for m, b in sorted(it.minutes.items()) if m >= since and m + 60 <= before]

    def close_candle(self, security_id, start):
        """Pop the bucket for candle `start` and summarise it."""
        with self.lock:
            it = self.inst.get(str(security_id))
            if it is None:
                return None
            b = it.buckets.pop(int(start), None)
            if b is None:
                return {"start": int(start), "present": False, "ltp": it.ltp, "oi": it.oi, "atp": it.atp,
                        "connected": self.feed_connected}
            end_gap = (start + CANDLE) - (b.last_recv or start)
            if self.cfg.DEPTH_IMBALANCE_METHOD == "mean_of_ratios":
                imb = b.ratio_sum / b.n_samples if b.n_samples else float("nan")
            else:
                imb = b.bid_sum / b.ask_sum if b.ask_sum > 0 else float("nan")
            return {
                "start": b.start, "present": b.open is not None,
                "open": b.open, "high": b.high, "low": b.low, "close": b.close,
                "volume": b.volume, "buy_vol": b.buy_vol, "sell_vol": b.sell_vol,
                "delta": b.buy_vol - b.sell_vol, "n_trades": b.n_trades,
                "imbalance": imb, "depth_samples": b.n_samples, "depth_src": b.depth_src,
                "oi": b.oi if b.oi is not None else it.oi, "atp": b.atp if b.atp is not None else it.atp,
                "max_gap": max(b.max_gap, end_gap), "complete": b.complete, "ltp": it.ltp,
                "connected": self.feed_connected,
            }


# --------------------------------------------------------------------------- #
# WebSocket clients
# --------------------------------------------------------------------------- #
class _WSClient(threading.Thread):
    name_ = "ws"

    def __init__(self, url, live, cfg):
        super().__init__(name=self.name_, daemon=True)
        self._url = url                      # contains the token: never log it
        self.live = live
        self.cfg = cfg
        self.stop_event = threading.Event()
        self.pending = deque()
        self.subs = {}
        self.sub_lock = threading.Lock()
        self.ws = None
        self.failures = 0
        self.connected = False
        self.gave_up = False

    def subscribe(self, segment, security_id, mode):
        key = (segment, str(security_id))
        with self.sub_lock:
            if self.subs.get(key) == mode:
                return
            self.subs[key] = mode
            self.pending.append((mode, [key]))

    def _sub_messages(self, mode, keys):
        raise NotImplementedError

    def _handle(self, msg, recv):
        raise NotImplementedError

    def _on_state(self, connected):
        pass

    def run(self):
        from websockets.sync.client import connect
        backoff = 1.0
        while not self.stop_event.is_set():
            try:
                self.ws = connect(self._url, open_timeout=10, close_timeout=2, ping_interval=None,
                                  max_size=2 ** 22, max_queue=4096, compression=None)
                self.connected = True
                self._on_state(True)
                log.info("%s connected", self.name_)
                with self.sub_lock:
                    groups = {}
                    for key, mode in self.subs.items():
                        groups.setdefault(mode, []).append(key)
                    self.pending.clear()
                for mode, keys in groups.items():
                    for m in self._sub_messages(mode, keys):
                        self.ws.send(m)
                backoff = 1.0
                last_msg = time.monotonic()
                while not self.stop_event.is_set():
                    with self.sub_lock:
                        todo = list(self.pending)
                        self.pending.clear()
                    for mode, keys in todo:
                        for m in self._sub_messages(mode, keys):
                            self.ws.send(m)
                    try:
                        msg = self.ws.recv(timeout=1.0)
                    except TimeoutError:
                        if time.monotonic() - last_msg > float(self.cfg.WS_STALE_SECONDS) and self._market_open():
                            raise ConnectionError("no data for %ss" % self.cfg.WS_STALE_SECONDS)
                        continue
                    last_msg = time.monotonic()
                    if isinstance(msg, (bytes, bytearray)):
                        self._handle(bytes(msg), self.live.clock.ts())
                    if self._fatal():
                        raise ConnectionAbortedError("fatal disconnect")
            except Exception as e:
                self.failures += 1
                if self.connected:
                    log.warning("%s disconnected: %s", self.name_, e)
                else:
                    log.warning("%s connect failed (%d): %s", self.name_, self.failures, type(e).__name__)
            finally:
                self.connected = False
                self._on_state(False)
                try:
                    if self.ws is not None:
                        self.ws.close()
                except Exception:
                    pass
                self.ws = None
            if self._fatal() or self._give_up():
                self.gave_up = True
                log.error("%s stopped (fatal=%s failures=%d)", self.name_, self.live.fatal, self.failures)
                return
            self.stop_event.wait(backoff)
            backoff = min(backoff * 2, 30.0)

    def _market_open(self):
        return True

    def _fatal(self):
        return False

    def _give_up(self):
        return False

    def stop(self):
        self.stop_event.set()
        try:
            if self.ws is not None:
                self.ws.close()
        except Exception:
            pass


class MarketFeed(_WSClient):
    name_ = "market-feed"

    def __init__(self, client_id, token, live, cfg, market_open_fn=None):
        url = "wss://api-feed.dhan.co?version=2&token=%s&clientId=%s&authType=2" % (token, client_id)
        super().__init__(url, live, cfg)
        self.market_open_fn = market_open_fn

    def _sub_messages(self, mode, keys):
        for i in range(0, len(keys), 100):
            chunk = keys[i:i + 100]
            yield json.dumps({"RequestCode": int(mode), "InstrumentCount": len(chunk),
                              "InstrumentList": [{"ExchangeSegment": s, "SecurityId": sid} for s, sid in chunk]})

    def _handle(self, msg, recv):
        self.live.on_market_packets(parse_market_feed(msg), recv)

    def _on_state(self, connected):
        self.live.on_connected(connected)

    def _market_open(self):
        return self.market_open_fn() if self.market_open_fn else True

    def _fatal(self):
        return self.live.fatal is not None


class Depth20Feed(_WSClient):
    name_ = "depth20-feed"

    def __init__(self, client_id, token, live, cfg, market_open_fn=None):
        url = "wss://depth-api-feed.dhan.co/twentydepth?token=%s&clientId=%s&authType=2" % (token, client_id)
        super().__init__(url, live, cfg)
        self.market_open_fn = market_open_fn
        self.received = 0

    def _sub_messages(self, mode, keys):
        for i in range(0, len(keys), 50):
            chunk = keys[i:i + 50]
            yield json.dumps({"RequestCode": 23, "InstrumentCount": len(chunk),
                              "InstrumentList": [{"ExchangeSegment": s, "SecurityId": sid} for s, sid in chunk]})

    def _handle(self, msg, recv):
        pk = parse_depth20(msg)
        self.received += len(pk)
        self.live.on_depth20_packets(pk, recv)

    def _market_open(self):
        return self.market_open_fn() if self.market_open_fn else True

    def _give_up(self):
        # Plan without 20-level depth (or endpoint refusing us): stop after a few
        # failures without ever receiving data; the 5-level depth is used instead.
        return self.received == 0 and self.failures >= int(self.cfg.DEPTH20_MAX_FAILURES)
