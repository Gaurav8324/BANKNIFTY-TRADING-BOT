"""
feed.py - DhanHQ v2 market feed (WebSocket) and the live per-minute order-flow state.

* MarketFeed: wss://api-feed.dhan.co (binary, little-endian). Full packets (code 8, 162 bytes: LTP, LTQ, LTT,
  ATP, volume, total buy / sell quantity, OI, 5-level depth) for everything traded or measured; Ticker
  packets (code 2) for indices.
* LiveState: latest quote per instrument and, for the instruments that need them, closed 1-minute bars
  built from the feed: OHLC, volume (from the cumulative day volume in each packet, so a short disconnect
  loses no volume: it lands in the first minute after it), and the TICK delta: every traded quantity is
  classified by the quote rule (at or above the previous best ask = buyer-initiated, at or below the
  previous best bid = seller-initiated, in between: tick rule). Option "tapes" keep the recent classified
  trades so a strategy can read who is aggressive in the option it is about to trade.

The feed runs in a daemon thread, reconnects with backoff and re-subscribes. Packets can arrive stacked in one
WebSocket message; they are split by packet size.
"""

import json
import logging
import struct
import threading
import time
from collections import deque

flog = logging.getLogger("ofs.feed")

SEG_NAME = {0: "IDX_I", 1: "NSE_EQ", 2: "NSE_FNO", 3: "NSE_CURRENCY", 4: "BSE_EQ", 5: "MCX_COMM",
            7: "BSE_CURRENCY", 8: "BSE_FNO"}
FEED_SIZES = {2: 16, 4: 50, 5: 12, 6: 16, 7: 8, 8: 162, 50: 10}
REQ_TICKER, REQ_QUOTE, REQ_FULL = 15, 17, 21
UNSUB = {REQ_TICKER: 16, REQ_QUOTE: 18, REQ_FULL: 22}
DISCONNECT_REASONS = {805: "too many connections/requests", 806: "Data APIs not subscribed",
                      807: "access token expired", 808: "authentication failed", 809: "access token invalid",
                      810: "client id invalid"}
FATAL_DISCONNECTS = {806, 807, 808, 809, 810}

_TICK = struct.Struct("<fi")
_QUOTE = struct.Struct("<fHifiiiffff")
_FULL = struct.Struct("<fHifiiiiiiffff")
_DEPTH5 = struct.Struct("<iiHHff")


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


class Inst:
    __slots__ = ("security_id", "segment", "bars", "tape", "ltp", "ltt", "atp", "volume", "oi", "bid", "ask",
                 "bid_qty", "ask_qty", "total_buy", "total_sell", "last_trade_px", "last_side", "recv_ts",
                 "packets", "minutes", "trades", "day_high", "day_low", "day_open", "prev_close", "first_ts",
                 "base_ts")

    def __init__(self, security_id, segment, bars, tape):
        self.security_id, self.segment, self.bars, self.tape = security_id, segment, bars, tape
        self.ltp = self.ltt = self.atp = self.volume = self.oi = None
        self.bid = self.ask = None
        self.bid_qty = self.ask_qty = None
        self.total_buy = self.total_sell = None
        self.last_trade_px = None
        self.last_side = 0
        self.recv_ts = 0.0
        self.packets = 0
        self.minutes = {}                     # minute start epoch -> [o, h, l, c, v, buy, sell, n]
        self.trades = deque(maxlen=4000)      # (ts, side, qty, px) for tape instruments
        self.day_high = self.day_low = self.day_open = self.prev_close = None
        self.first_ts = 0.0                   # first packet received
        self.base_ts = 0.0                    # first packet with a cumulative volume (volume counted from then)


class LiveState:
    """Thread-safe store fed by the WebSocket thread, read by the strategy loop."""

    def __init__(self, clock, keep_minutes=90):
        self.clock = clock
        self.keep_minutes = keep_minutes
        self.lock = threading.RLock()
        self.inst = {}
        self.session_open_ts = 0.0     # epoch of the session's first minute: a day's first cumulative volume seen
        #                                inside that minute is the opening volume and counts in it
        self.ltt_offset = None        # 0 if LTT is a true epoch, 19800 if IST-shifted; detected at run time
        self._ltt_votes = deque(maxlen=31)
        self.fatal = None
        self.connected = False
        self.down_since = None
        self.gaps = deque(maxlen=200)  # (from_ts, to_ts) of feed outages

    def register(self, security_id, segment, bars=False, tape=False):
        with self.lock:
            sid = str(security_id)
            it = self.inst.get(sid)
            if it is None:
                it = self.inst[sid] = Inst(sid, segment, bars, tape)
            else:
                it.bars = it.bars or bars
                it.tape = it.tape or tape
            return it

    def on_connected(self, connected):
        with self.lock:
            now = self.clock.ts()
            if connected and not self.connected and self.down_since is not None:
                self.gaps.append((self.down_since, now))
            if not connected and self.connected:
                self.down_since = now
            if connected:
                self.down_since = None
            self.connected = connected

    def _event_ts(self, ltt, recv):
        if ltt and ltt > 0:
            if self.ltt_offset is None:
                d = ltt - recv
                if abs(d - 19800) < 900:
                    self._ltt_votes.append(19800)
                elif abs(d) < 900:
                    self._ltt_votes.append(0)
                if len(self._ltt_votes) >= 15:
                    votes = list(self._ltt_votes)
                    self.ltt_offset = max(set(votes), key=votes.count)
                    flog.info("Feed LTT epoch offset detected: %+d s", self.ltt_offset)
            if self.ltt_offset is not None:
                ev = ltt - self.ltt_offset
                if abs(ev - recv) <= 3.0:
                    return ev
        return recv

    def on_packets(self, packets, recv=None):
        recv = self.clock.ts() if recv is None else recv
        with self.lock:
            for p in packets:
                code = p["code"]
                if code == 50:
                    reason = int(p.get("reason", 0))
                    flog.error("Market feed disconnect packet: %s %s", reason, DISCONNECT_REASONS.get(reason, ""))
                    if reason in FATAL_DISCONNECTS:
                        self.fatal = reason
                    continue
                it = self.inst.get(p["security_id"])
                if it is None:
                    continue
                it.packets += 1
                it.recv_ts = recv
                if not it.first_ts:
                    it.first_ts = recv
                if code == 2:
                    ltp = float(p["ltp"])
                    if ltp > 0:
                        it.ltp, it.ltt = ltp, p["ltt"]
                        if it.bars:
                            self._minute(it, self._event_ts(p["ltt"], recv), ltp, 0.0, 0)
                elif code in (4, 8):
                    self._on_trade_packet(it, p, recv)
                elif code == 5:
                    it.oi = p["oi"]
                elif code == 6:
                    it.prev_close = p["prev_close"]

    def _on_trade_packet(self, it, p, recv):
        ltp = float(p["ltp"])
        vol = p.get("volume")
        prev_vol = it.volume
        ev = self._event_ts(p.get("ltt"), recv)
        if vol is not None and prev_vol is not None and vol > prev_vol and ltp > 0:
            dv = float(vol - prev_vol)
            if it.ask and ltp >= it.ask:
                side = 1
            elif it.bid and ltp <= it.bid:
                side = -1
            elif it.last_trade_px is not None and ltp > it.last_trade_px:
                side = 1
            elif it.last_trade_px is not None and ltp < it.last_trade_px:
                side = -1
            else:
                side = it.last_side
            it.last_trade_px = ltp
            it.last_side = side
            if it.bars:
                self._minute(it, ev, ltp, dv, side)
            if it.tape:
                it.trades.append((ev, side, dv, ltp))
        elif it.bars and ltp > 0 and prev_vol is None:
            opening = (vol and self.session_open_ts and self.session_open_ts <= ev < self.session_open_ts + 60)
            self._minute(it, ev, ltp, float(vol) if opening else 0.0, 0)
        if ltp > 0:
            it.ltp = ltp
        it.ltt = p.get("ltt")
        if vol is not None:
            if prev_vol is None:
                it.base_ts = recv
            it.volume = vol
        if p.get("atp"):
            it.atp = float(p["atp"])
        if p.get("oi"):
            it.oi = p["oi"]
        if p.get("total_buy") is not None:
            it.total_buy, it.total_sell = p["total_buy"], p["total_sell"]
        if p.get("day_high"):
            it.day_high = float(p["day_high"])
        if p.get("day_low"):
            it.day_low = float(p["day_low"])
        if p.get("day_open"):
            it.day_open = float(p["day_open"])
        if p.get("bids"):
            b0, a0 = p["bids"][0], p["asks"][0]
            it.bid = b0[0] if b0[0] > 0 else None
            it.ask = a0[0] if a0[0] > 0 else None
            it.bid_qty = sum(q for _, q, _ in p["bids"])
            it.ask_qty = sum(q for _, q, _ in p["asks"])

    def _minute(self, it, ev, px, dv, side):
        m = int(ev // 60) * 60
        mb = it.minutes.get(m)
        if mb is None:
            mb = it.minutes[m] = [px, px, px, px, 0.0, 0.0, 0.0, 0]
            if len(it.minutes) > self.keep_minutes:
                for k in sorted(it.minutes)[:-self.keep_minutes]:
                    del it.minutes[k]
        mb[1] = max(mb[1], px)
        mb[2] = min(mb[2], px)
        mb[3] = px
        if dv > 0:
            mb[4] += dv
            mb[7] += 1
            if side > 0:
                mb[5] += dv
            elif side < 0:
                mb[6] += dv

    # ------------------------------------------------------------- readers
    def quote(self, security_id):
        """Latest (ltp, bid, ask, age_seconds) or None."""
        with self.lock:
            it = self.inst.get(str(security_id))
            if it is None or it.ltp is None:
                return None
            return it.ltp, it.bid, it.ask, self.clock.ts() - it.recv_ts

    def snapshot(self, security_id):
        with self.lock:
            it = self.inst.get(str(security_id))
            if it is None:
                return None
            return {"ltp": it.ltp, "oi": it.oi, "atp": it.atp, "volume": it.volume, "recv_ts": it.recv_ts,
                    "packets": it.packets, "bid": it.bid, "ask": it.ask, "bid_qty": it.bid_qty,
                    "ask_qty": it.ask_qty, "total_buy": it.total_buy, "total_sell": it.total_sell,
                    "day_open": it.day_open, "day_high": it.day_high, "day_low": it.day_low,
                    "prev_close": it.prev_close}

    def minute_bars(self, security_id, since, before):
        """Closed 1-minute bars with since <= start and start + 60 <= before, oldest first:
        (start_epoch, o, h, l, c, v, buy, sell, n)."""
        with self.lock:
            it = self.inst.get(str(security_id))
            if it is None:
                return []
            return [(m,) + tuple(b) for m, b in sorted(it.minutes.items()) if since <= m and m + 60 <= before]

    def tape(self, security_id, since_ts):
        """(buy_qty, sell_qty, trades) of the classified trades of a tape instrument since since_ts."""
        with self.lock:
            it = self.inst.get(str(security_id))
            if it is None:
                return 0.0, 0.0, 0
            b = s = 0.0
            n = 0
            for ts, side, q, _ in reversed(it.trades):
                if ts < since_ts:
                    break
                n += 1
                if side > 0:
                    b += q
                elif side < 0:
                    s += q
            return b, s, n

    def had_gap(self, t0, t1):
        """True if the feed was down at any time between t0 and t1."""
        with self.lock:
            if not self.connected and (self.down_since is None or self.down_since <= t1):
                return True
            return any(a <= t1 and b >= t0 for a, b in self.gaps)

    def complete_bar(self, security_id, start):
        """The feed-built 1-minute bar starting at `start`, as (o, h, l, c, v, buy, sell, n), when the feed
        covered that whole minute (its volume count had started before the minute and the connection held);
        else None."""
        with self.lock:
            it = self.inst.get(str(security_id))
            if it is None or not it.base_ts or it.base_ts >= start:
                return None
            b = it.minutes.get(int(start))
            if b is None:
                return None
            if self.had_gap(start, start + 60):
                return None
            return tuple(b)

    def covered(self, security_id, start):
        """True when the feed counted the instrument's volume from before `start` and the connection held through
        that minute: a minute without a feed bar then had no trade."""
        with self.lock:
            it = self.inst.get(str(security_id))
            return bool(it is not None and it.base_ts and it.base_ts < start and not self.had_gap(start, start + 60))

    def first_packet(self, security_id):
        with self.lock:
            it = self.inst.get(str(security_id))
            return it.first_ts if it is not None else 0.0


class MarketFeed(threading.Thread):
    """Dhan v2 market feed client. Never logs its URL (it carries the token)."""

    def __init__(self, client_id, token, live, stale_seconds=20, market_open_fn=None):
        super().__init__(name="market-feed", daemon=True)
        self._url = "wss://api-feed.dhan.co?version=2&token=%s&clientId=%s&authType=2" % (token, client_id)
        self.live = live
        self.stale = float(stale_seconds)
        self.market_open_fn = market_open_fn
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

    def unsubscribe(self, segment, security_id):
        key = (segment, str(security_id))
        with self.sub_lock:
            mode = self.subs.pop(key, None)
            if mode is not None:
                self.pending.append((UNSUB[mode], [key]))

    @staticmethod
    def _messages(mode, keys):
        for i in range(0, len(keys), 100):
            chunk = keys[i:i + 100]
            yield json.dumps({"RequestCode": int(mode), "InstrumentCount": len(chunk),
                              "InstrumentList": [{"ExchangeSegment": s, "SecurityId": sid} for s, sid in chunk]})

    def run(self):
        from websockets.sync.client import connect
        backoff = 1.0
        while not self.stop_event.is_set():
            try:
                self.ws = connect(self._url, open_timeout=10, close_timeout=2, ping_interval=None,
                                  max_size=2 ** 22, max_queue=8192, compression=None)
                self.connected = True
                self.live.on_connected(True)
                flog.info("market feed connected")
                with self.sub_lock:
                    groups = {}
                    for key, mode in self.subs.items():
                        groups.setdefault(mode, []).append(key)
                    self.pending.clear()
                for mode, keys in groups.items():
                    for m in self._messages(mode, keys):
                        self.ws.send(m)
                backoff = 1.0
                last_msg = time.monotonic()
                while not self.stop_event.is_set():
                    with self.sub_lock:
                        todo = list(self.pending)
                        self.pending.clear()
                    for mode, keys in todo:
                        for m in self._messages(mode, keys):
                            self.ws.send(m)
                    try:
                        msg = self.ws.recv(timeout=1.0)
                    except TimeoutError:
                        open_now = self.market_open_fn() if self.market_open_fn else True
                        if time.monotonic() - last_msg > self.stale and open_now:
                            raise ConnectionError("no data for %ss" % self.stale)
                        continue
                    last_msg = time.monotonic()
                    if isinstance(msg, (bytes, bytearray)):
                        self.live.on_packets(parse_market_feed(bytes(msg)), self.live.clock.ts())
                    if self.live.fatal is not None:
                        raise ConnectionAbortedError("fatal disconnect")
            except Exception as e:
                self.failures += 1
                if self.connected:
                    flog.warning("market feed disconnected: %s", e)
                else:
                    flog.warning("market feed connect failed (%d): %s", self.failures, type(e).__name__)
            finally:
                self.connected = False
                self.live.on_connected(False)
                try:
                    if self.ws is not None:
                        self.ws.close()
                except Exception:
                    pass
                self.ws = None
            if self.live.fatal is not None:
                self.gave_up = True
                flog.error("market feed stopped (fatal=%s)", self.live.fatal)
                return
            self.stop_event.wait(backoff)
            backoff = min(backoff * 2, 30.0)

    def stop(self):
        self.stop_event.set()
        try:
            if self.ws is not None:
                self.ws.close()
        except Exception:
            pass
