"""
ofcore.py - the order-flow engine shared by the three strategies, their replay mode and the offline backtest.

Everything is computed from 1-minute bars (open, high, low, close, volume, OI), the only order-flow data
Dhan keeps history for. Live, the bars are built from the market feed; in a replay they come from Dhan's
history API. The live strategy and its backtest therefore make the same decisions from the same numbers.
Neither the feed nor the history says which side started a trade, so every delta here is an estimate. The live
strategy also estimates a trade-level delta from the feed (quote rule, else tick rule) and logs it next to the bar
delta for comparison only; decisions use the bar delta.

Per 1-minute bar
  delta     buy minus sell volume, by Bulk Volume Classification (BVC; Easley, Lopez de Prado and O'Hara,
            2016): buy share = N(dP / sigma), dP the bar's close-to-close change, sigma the standard deviation
            of the last 375 such changes (one session; overnight gaps excluded), N the normal distribution.
  profile   the bar's volume spread evenly over the price bins its high-low range covers.

Per session
  VWAP of the typical price, with volume-weighted standard-deviation bands; cumulative delta (CVD);
  the developing volume profile with its POC / VAH / VAL (70 % value area, CBOT method) and the previous
  session's final POC / VAH / VAL / high / low / close.

Per N-minute "order-flow candle" (a footprint candle from 1-minute bars)
  OHLC, volume, delta, the lowest and highest running delta inside the candle (min / max delta), the
  candle's own POC / VAH / VAL and where its POC sits in its range, the CVD at the candle's low and high,
  ATR of the candles, relative volume against the same slot of earlier sessions, OI and its change.

Setups (find_setups), all evaluated on a closed candle, with levels known before that candle opened:
  responsive  price probes a value edge (VAL / VAH, VWAP -/+ k sd, previous session's VAL / VAH), is
              rejected (closes back inside) and the order flow confirms: the candle's delta turned the
              other way, the CVD diverged from price at the new extreme, or selling / buying was absorbed.
              Target: back to value (VWAP or POC). The classic auction-market "fade the edge" trade.
  initiative  a trend day (price above a rising VWAP, CVD rising, value migrating with it) pulls back
              into the VWAP zone and the order flow defends it (delta with the trend on the pullback
              candle). Target: a multiple of the risk.
"""

import math
from collections import deque

SQRT2 = math.sqrt(2.0)


def norm_cdf(x):
    return 0.5 * (1.0 + math.erf(x / SQRT2))


def hhmm(minute):
    """Minute of the day -> 'HH:MM'."""
    return "%02d:%02d" % (int(minute) // 60, int(minute) % 60)


def parse_hhmm(text):
    h, m = str(text).strip().split(":")
    return int(h) * 60 + int(m)


# --------------------------------------------------------------------------- #
# volume profile helpers
# --------------------------------------------------------------------------- #
def spread_volume(profile, low, high, vol, bin_size):
    """Add `vol` spread evenly over the bins [low, high] covers (dict bin index -> volume)."""
    if vol <= 0:
        return
    a = int(math.floor(low / bin_size))
    b = int(math.floor(high / bin_size))
    if b < a:
        b = a
    share = vol / (b - a + 1)
    for k in range(a, b + 1):
        profile[k] = profile.get(k, 0.0) + share


def value_area(profile, bin_size, pct=0.70):
    """(poc, vah, val) prices of a profile, or None. POC = centre of the busiest bin (ties: the one nearer the
    profile's middle); the value area grows from the POC one bin at a time towards the busier side until it
    holds `pct` of the volume. VAH / VAL are the outer edges of the value area's top / bottom bins."""
    if not profile:
        return None
    lo_k = min(profile)
    hi_k = max(profile)
    n = hi_k - lo_k + 1
    vols = [0.0] * n
    total = 0.0
    for k, vv in profile.items():
        vols[k - lo_k] = vv
        total += vv
    if total <= 0:
        return None
    mid = (n - 1) / 2.0
    best = 0
    for i in range(1, n):
        if vols[i] > vols[best] + 1e-12 or (abs(vols[i] - vols[best]) <= 1e-12 and abs(i - mid) < abs(best - mid)):
            best = i
    lo = hi = best
    acc = vols[best]
    target = pct * total
    while acc < target - 1e-9 and (lo > 0 or hi < n - 1):
        up = vols[hi + 1] if hi < n - 1 else -1.0
        dn = vols[lo - 1] if lo > 0 else -1.0
        if up >= dn:
            hi += 1
            acc += up
        else:
            lo -= 1
            acc += dn
    poc = (lo_k + best + 0.5) * bin_size
    return poc, (lo_k + hi + 1) * bin_size, (lo_k + lo) * bin_size


def default_bin_size(price, tick=0.05, pct=0.0005):
    """A price bin of about `pct` of the price (5 bps), a whole number of ticks, at least one tick."""
    if price <= 0:
        return max(tick, 0.05)
    raw = price * pct
    n = max(1, int(round(raw / tick)))
    return round(n * tick, 6)


# --------------------------------------------------------------------------- #
# candle record
# --------------------------------------------------------------------------- #
class Candle:
    """One closed N-minute order-flow candle and the session state at its close."""

    __slots__ = ("day", "slot", "start", "end", "o", "h", "l", "c", "v", "delta", "dmin", "dmax", "nbars",
                 "cvd", "cvd_lo", "cvd_hi", "vwap", "sd", "spoc", "svah", "sval", "ppoc", "pvah", "pval",
                 "phigh", "plow", "pclose", "shigh", "slow", "sopen", "orh", "orl", "atr", "rvol", "oi", "doi",
                 "cpoc", "cvah", "cval", "first", "tick_delta", "bin")

    def __init__(self):
        self.day = self.slot = self.start = self.end = None
        self.o = self.h = self.l = self.c = self.v = None
        self.delta = self.dmin = self.dmax = self.nbars = None
        self.cvd = self.cvd_lo = self.cvd_hi = self.vwap = self.sd = None
        self.spoc = self.svah = self.sval = self.ppoc = self.pvah = self.pval = None
        self.phigh = self.plow = self.pclose = self.shigh = self.slow = self.sopen = None
        self.orh = self.orl = self.atr = self.rvol = self.oi = self.doi = None
        self.cpoc = self.cvah = self.cval = self.first = self.tick_delta = self.bin = None

    @property
    def dpct(self):
        return self.delta / self.v if self.v else 0.0

    @property
    def clv(self):
        """Close location in the candle's range: 0 = at the low, 1 = at the high."""
        rng = self.h - self.l
        return (self.c - self.l) / rng if rng > 0 else 0.5

    @property
    def poc_pos(self):
        rng = self.h - self.l
        return (self.cpoc - self.l) / rng if (rng > 0 and self.cpoc is not None) else 0.5

    def brief(self):
        """One log line: the candle's order flow and the session's levels."""
        return ("%s-%s O%.2f H%.2f L%.2f C%.2f V%.0f delta %+.0f (%+.0f%%, min %+.0f max %+.0f) CVD %+.0f "
                "VWAP %.2f sd %.2f POC %.2f VA %.2f-%.2f ATR %s rvol %s%s"
                % (_hm(self.start), _hm(self.end), self.o, self.h, self.l, self.c, self.v, self.delta,
                   100.0 * self.dpct, self.dmin, self.dmax, self.cvd, self.vwap, self.sd or 0.0, self.spoc,
                   self.sval, self.svah, ("%.2f" % self.atr) if self.atr else "-",
                   ("%.2f" % self.rvol) if self.rvol else "-",
                   (" tick-delta %+.0f" % self.tick_delta) if self.tick_delta is not None else ""))


def _hm(minute):
    return "%02d:%02d" % (int(minute) // 60, int(minute) % 60) if minute is not None else "--:--"


# --------------------------------------------------------------------------- #
# the engine
# --------------------------------------------------------------------------- #
class FlowEngine:
    """Feed 1-minute bars in time order with add_bar(); it returns a Candle whenever one closes.

    session_start: minute of the day the session (and the candle grid) starts, e.g. 555 for 09:15.
    bin_size: price bin of the volume profiles; None = default_bin_size() of the session's first price.
    """

    def __init__(self, candle_minutes=5, session_start=555, bin_size=None, tick=0.05, sigma_bars=375,
                 atr_period=14, rvol_sessions=10, value_area_pct=0.70, or_minutes=15, keep_candles=600):
        self.n = int(candle_minutes)
        self.session_start = int(session_start)
        self.fixed_bin = bin_size
        self.tick = tick
        self.sigma_bars = int(sigma_bars)
        self.atr_period = int(atr_period)
        self.rvol_sessions = int(rvol_sessions)
        self.va_pct = value_area_pct
        self.or_minutes = int(or_minutes)
        self.candles = deque(maxlen=keep_candles)
        self._dps = deque()
        self._s1 = 0.0
        self._s2 = 0.0
        self._trs = deque(maxlen=self.atr_period)
        self._slot_vol = {}
        self.day = None
        self.prev_levels = None          # (poc, vah, val, high, low, close) of the previous session
        self._reset_session(None)
        self._cur = None

    # ----- session -----
    def _reset_session(self, day):
        self.day = day
        self.bin = self.fixed_bin
        self.last_close = None
        self.pv = self.vv = self.p2v = 0.0
        self.cvd = 0.0
        self.profile = {}
        self.shigh = None
        self.slow = None
        self.sopen = None
        self.orh = None
        self.orl = None
        self.session_candles = 0
        self.last_oi = None
        self.last_candle_close = None
        self.prev_candle_oi = None

    def _end_session(self):
        if self.day is None or not self.profile:
            return
        va = value_area(self.profile, self.bin, self.va_pct)
        if va:
            self.prev_levels = (va[0], va[1], va[2], self.shigh, self.slow, self.last_close)

    # ----- sigma of 1-minute changes (BVC) -----
    def _add_dp(self, dp):
        self._dps.append(dp)
        self._s1 += dp
        self._s2 += dp * dp
        if len(self._dps) > self.sigma_bars:
            old = self._dps.popleft()
            self._s1 -= old
            self._s2 -= old * old

    def sigma(self):
        n = len(self._dps)
        if n < 30:
            return 0.0
        mean = self._s1 / n
        var = self._s2 / n - mean * mean
        return math.sqrt(var) if var > 0 else 0.0

    def bar_delta(self, o, c, v):
        """BVC delta of a bar (uses the sigma *before* this bar is added)."""
        dp = c - (self.last_close if self.last_close is not None else o)
        s = self.sigma()
        if v <= 0:
            return 0.0, dp
        if s <= 0:
            return (v if dp > 0 else -v if dp < 0 else 0.0), dp
        return v * (2.0 * norm_cdf(dp / s) - 1.0), dp

    # ----- candle grid -----
    def slot_of(self, minute):
        return (int(minute) - self.session_start) // self.n

    def slot_end(self, slot):
        """Minute of the day at which candle `slot` closes (its last minute + 1)."""
        return self.session_start + (slot + 1) * self.n

    # ----- main entry point -----
    def add_bar(self, day, minute, o, h, l, c, v, oi=0.0, tick_delta=None):
        """Add the 1-minute bar starting at `minute` of `day`. Returns the list of candles that closed (0, 1,
        or 2 when a gap skipped a candle's last minute: the older candle is closed first)."""
        out = []
        if day != self.day:
            if self._cur is not None:
                out.append(self._close_candle())
            self._end_session()
            self._reset_session(day)
        if self.bin is None:
            self.bin = default_bin_size(c, self.tick)
        slot = self.slot_of(minute)
        if slot < 0:
            return out
        if self._cur is not None and slot != self._cur["slot"]:
            out.append(self._close_candle())
        delta, dp = self.bar_delta(o, c, v)
        if self.last_close is not None:
            self._add_dp(dp)
        self.last_close = c
        # session
        tp = (h + l + c) / 3.0
        self.pv += tp * v
        self.p2v += tp * tp * v
        self.vv += v
        before = self.cvd
        self.cvd += delta
        spread_volume(self.profile, l, h, v, self.bin)
        if self.sopen is None:
            self.sopen = o
        self.shigh = h if self.shigh is None else max(self.shigh, h)
        self.slow = l if self.slow is None else min(self.slow, l)
        if minute < self.session_start + self.or_minutes:
            self.orh = h if self.orh is None else max(self.orh, h)
            self.orl = l if self.orl is None else min(self.orl, l)
        if oi:
            self.last_oi = oi
        # candle
        cur = self._cur
        if cur is None:
            cur = self._cur = {"slot": slot, "start": minute, "o": o, "h": h, "l": l, "c": c, "v": 0.0,
                               "delta": 0.0, "run": 0.0, "dmin": 0.0, "dmax": 0.0, "nbars": 0, "prof": {},
                               "cvd0": before, "tick": None}
        cur["h"] = max(cur["h"], h)
        cur["l"] = min(cur["l"], l)
        cur["c"] = c
        cur["v"] += v
        cur["delta"] += delta
        cur["run"] += delta
        cur["dmin"] = min(cur["dmin"], cur["run"])
        cur["dmax"] = max(cur["dmax"], cur["run"])
        cur["nbars"] += 1
        spread_volume(cur["prof"], l, h, v, self.bin)
        if tick_delta is not None:
            cur["tick"] = (cur["tick"] or 0.0) + tick_delta
        if minute + 1 >= self.slot_end(slot):
            out.append(self._close_candle())
        return out

    def close_if_due(self, minute_now):
        """Live: close the open candle once its end time has passed (when its last minute had no bar)."""
        if self._cur is not None and minute_now >= self.slot_end(self._cur["slot"]):
            return self._close_candle()
        return None

    def _close_candle(self):
        cur = self._cur
        self._cur = None
        k = Candle()
        k.day = self.day
        k.slot = cur["slot"]
        k.start = self.session_start + cur["slot"] * self.n
        k.end = self.slot_end(cur["slot"])
        k.o, k.h, k.l, k.c, k.v = cur["o"], cur["h"], cur["l"], cur["c"], cur["v"]
        k.delta, k.dmin, k.dmax, k.nbars = cur["delta"], cur["dmin"], cur["dmax"], cur["nbars"]
        k.tick_delta = cur["tick"]
        k.cvd = self.cvd
        k.cvd_lo = cur["cvd0"] + cur["dmin"]
        k.cvd_hi = cur["cvd0"] + cur["dmax"]
        if self.vv > 0:
            vwap = self.pv / self.vv
            var = self.p2v / self.vv - vwap * vwap
            k.vwap, k.sd = vwap, (math.sqrt(var) if var > 0 else 0.0)
        else:
            k.vwap, k.sd = k.c, 0.0
        va = value_area(self.profile, self.bin, self.va_pct)
        k.spoc, k.svah, k.sval = va if va else (k.c, k.h, k.l)
        cva = value_area(cur["prof"], self.bin, self.va_pct)
        k.cpoc, k.cvah, k.cval = cva if cva else (k.c, k.h, k.l)
        if self.prev_levels:
            k.ppoc, k.pvah, k.pval, k.phigh, k.plow, k.pclose = self.prev_levels
        k.shigh, k.slow, k.sopen, k.orh, k.orl = self.shigh, self.slow, self.sopen, self.orh, self.orl
        # ATR (the session's first candle uses its own range: no overnight gap)
        first = self.session_candles == 0
        if first or self.last_candle_close is None:
            tr = k.h - k.l
        else:
            pc = self.last_candle_close
            tr = max(k.h - k.l, abs(k.h - pc), abs(k.l - pc))
        self._trs.append(tr)
        k.atr = sum(self._trs) / len(self._trs) if len(self._trs) >= min(5, self.atr_period) else None
        # relative volume against the same slot of earlier sessions
        hist = self._slot_vol.get(k.slot)
        if hist and len(hist) >= 3:
            avg = sum(hist) / len(hist)
            k.rvol = k.v / avg if avg > 0 else None
        else:
            k.rvol = None
        if hist is None:
            hist = self._slot_vol[k.slot] = deque(maxlen=self.rvol_sessions)
        hist.append(k.v)
        k.oi = self.last_oi
        k.doi = (self.last_oi - self.prev_candle_oi) if (self.last_oi and self.prev_candle_oi) else 0.0
        self.prev_candle_oi = self.last_oi
        k.first = first
        k.bin = self.bin
        self.session_candles += 1
        self.last_candle_close = k.c
        self.candles.append(k)
        return k

    def session_history(self):
        """Today's closed candles, oldest first."""
        out = []
        for k in reversed(self.candles):
            if k.day != self.day:
                break
            out.append(k)
        out.reverse()
        return out


# --------------------------------------------------------------------------- #
# setups
# --------------------------------------------------------------------------- #
class Signal:
    __slots__ = ("side", "kind", "level", "ref", "stop", "target", "score", "why")

    def __init__(self, side, kind, level, ref, stop, target, score, why):
        self.side, self.kind, self.level, self.ref = side, kind, level, ref
        self.stop, self.target, self.score, self.why = stop, target, score, why

    @property
    def risk(self):
        return abs(self.ref - self.stop)

    @property
    def rr(self):
        r = self.risk
        return abs(self.target - self.ref) / r if r > 0 else 0.0

    def __repr__(self):
        return "Signal(%s %s @%s ref=%.2f stop=%.2f tgt=%.2f rr=%.2f | %s)" % (
            self.side, self.kind, self.level, self.ref, self.stop, self.target, self.rr, self.why)


DEFAULT_SETUP = {
    # which setups
    "responsive": True,
    "initiative": True,
    # responsive: value edges probed
    "r_levels": ("VA", "SD", "PVA"),     # developing VA edges, VWAP -/+ k sd, previous session's VA edges
    "r_sd_k": 2.0,
    "r_va_min_candles": 6,               # developing VA counts only after this many candles of the session
    "r_flow": "any",                     # delta | div | absorb | any | all2 (at least two) | none
    "r_delta_min": 0.05,                 # candle delta / volume in the trade's direction
    "r_absorb_k": 1.5,                   # |min (or max) running delta| >= k x the average |candle delta|
    "r_div_lookback": 6,                 # candles searched for the prior extreme (CVD divergence)
    "r_clv_min": 0.5,                    # close in the upper half (long) / lower half (short) of the candle
    "r_target": "near",                  # vwap | poc | near (the nearer of the two in the trade's direction)
    # initiative
    "i_slope_candles": 6,                # VWAP / CVD / POC compared with this many candles ago
    "i_zone_sd": 0.25,                   # the pullback must reach VWAP + this many sd (long; minus for short)
    "i_delta_min": 0.10,
    "i_need_poc_migration": True,
    "i_rr": 1.2,
    # momentum: the session trends away from VWAP and the order flow is with it
    "momentum": False,
    "m_z_min": 0.5,                      # close at least this many sd beyond VWAP ...
    "m_z_max": 2.0,                      # ... and at most this many (not chasing the extreme)
    "m_slope_candles": 6,
    "m_slope_min": 0.1,                  # VWAP moved at least this many ATR over m_slope_candles
    "m_cvd_min": 0.03,                   # session CVD / session volume at least this, in the trade's direction
    "m_or_break": True,                  # close beyond the opening range
    "m_delta_min": 0.0,                  # the candle's delta / volume at least this, in the trade's direction
    "m_pullback": "none",                # none | ret3 (the last 3 candles moved against the trend) | vwapzone
    "m_zone_sd": 0.75,                   # vwapzone: the candle reached VWAP +- this many sd
    "m_stop": "candle",                  # candle (beyond the candle's extreme) | vwap (beyond the VWAP)
    "m_rr": 1.0,
    # shared
    "stop_buf_atr": 0.15,                # stop beyond the candle's extreme by this many ATR
    "stop_min_atr": 0.4,                 # stop distance at least this many ATR (widened up to it)
    "stop_max_atr": 1.6,                 # ... and at most this many (else no trade)
    "min_rr": 0.8,                       # target at least this many times the risk (else no trade)
    "max_rr": 2.0,                       # target capped at this many times the risk
    "min_rvol": 0.0,                     # candle volume at least this many times its slot's average
    "max_vwap_atr": 0.0,                 # > 0: no responsive trade further than this many ATR from VWAP ...
}


def _avg_abs_delta(hist, n=20):
    vals = [abs(k.delta) for k in list(hist)[-n - 1:-1]]
    return sum(vals) / len(vals) if vals else 0.0


def _bounded_stop(side, ref, raw_stop, atr, p):
    """Clamp the stop distance to [stop_min_atr, stop_max_atr] x ATR; None when it is too wide."""
    dist = (ref - raw_stop) if side == "LONG" else (raw_stop - ref)
    lo, hi = p["stop_min_atr"] * atr, p["stop_max_atr"] * atr
    if dist > hi:
        return None
    dist = max(dist, lo)
    return ref - dist if side == "LONG" else ref + dist


def _flow_confirms(side, k, hist, p):
    """Which order-flow confirmations the candle shows for a responsive trade; returns a list of names."""
    got = []
    sgn = 1.0 if side == "LONG" else -1.0
    if k.v > 0 and sgn * k.dpct >= p["r_delta_min"]:
        got.append("delta")
    avg = _avg_abs_delta(hist)
    if avg > 0:
        if side == "LONG" and k.dmin <= -p["r_absorb_k"] * avg and k.clv >= 0.6:
            got.append("absorb")
        if side == "SHORT" and k.dmax >= p["r_absorb_k"] * avg and k.clv <= 0.4:
            got.append("absorb")
    look = [x for x in list(hist)[-p["r_div_lookback"] - 1:-1] if x.day == k.day]
    if look:
        if side == "LONG":
            j = min(look, key=lambda x: x.l)
            if k.l < j.l and k.cvd_lo > j.cvd_lo:
                got.append("div")
        else:
            j = max(look, key=lambda x: x.h)
            if k.h > j.h and k.cvd_hi < j.cvd_hi:
                got.append("div")
    return got


def _flow_ok(got, mode):
    if mode == "none":
        return True
    if mode == "any":
        return bool(got)
    if mode == "all2":
        return len(got) >= 2
    return mode in got


def find_setups(hist, p=None):
    """Signals on the last candle of `hist` (a sequence of Candle, oldest first). Levels come from the
    candle before it, so nothing the candle itself moved is used as its own level."""
    p = p or DEFAULT_SETUP
    if len(hist) < 3:
        return []
    k = hist[-1]
    prev = hist[-2]
    if k.atr is None or k.atr <= 0 or prev.day != k.day or k.v <= 0:
        return []
    if p["min_rvol"] > 0 and (k.rvol is None or k.rvol < p["min_rvol"]):
        return []
    out = []
    ses = [x for x in hist if x.day == k.day]
    ncand = len(ses)
    atr = k.atr

    # ---------------- responsive: fade a value edge back into value ----------------
    if p["responsive"]:
        for side in ("LONG", "SHORT"):
            levels = []
            if "VA" in p["r_levels"] and ncand - 1 >= p["r_va_min_candles"]:
                levels.append(("VAL" if side == "LONG" else "VAH", prev.sval if side == "LONG" else prev.svah))
            if "SD" in p["r_levels"] and prev.sd and prev.sd > 0:
                lvl = prev.vwap - p["r_sd_k"] * prev.sd if side == "LONG" else prev.vwap + p["r_sd_k"] * prev.sd
                levels.append(("VWAP%s%gsd" % ("-" if side == "LONG" else "+", p["r_sd_k"]), lvl))
            if "PVA" in p["r_levels"] and k.pval is not None:
                levels.append(("pVAL" if side == "LONG" else "pVAH", k.pval if side == "LONG" else k.pvah))
            hit = None
            for name, lvl in levels:
                if lvl is None:
                    continue
                if side == "LONG" and k.l <= lvl < k.c:
                    hit = (name, lvl) if hit is None or lvl < hit[1] else hit       # the deepest level probed
                if side == "SHORT" and k.h >= lvl > k.c:
                    hit = (name, lvl) if hit is None or lvl > hit[1] else hit
            if hit is None:
                continue
            if side == "LONG" and k.clv < p["r_clv_min"]:
                continue
            if side == "SHORT" and k.clv > 1.0 - p["r_clv_min"]:
                continue
            if p["max_vwap_atr"] > 0 and abs(k.c - prev.vwap) > p["max_vwap_atr"] * atr:
                continue
            got = _flow_confirms(side, k, hist, p)
            if not _flow_ok(got, p["r_flow"]):
                continue
            ref = k.c
            raw = (k.l - p["stop_buf_atr"] * atr) if side == "LONG" else (k.h + p["stop_buf_atr"] * atr)
            stop = _bounded_stop(side, ref, raw, atr, p)
            if stop is None:
                continue
            risk = abs(ref - stop)
            cands = []
            if p["r_target"] in ("vwap", "near"):
                cands.append(k.vwap)
            if p["r_target"] in ("poc", "near"):
                cands.append(k.spoc)
            cands = [t for t in cands if (t > ref if side == "LONG" else t < ref)]
            if not cands:
                continue
            tgt = min(cands) if side == "LONG" else max(cands)
            if abs(tgt - ref) < p["min_rr"] * risk:
                continue
            cap = p["max_rr"] * risk
            tgt = min(tgt, ref + cap) if side == "LONG" else max(tgt, ref - cap)
            score = (abs(tgt - ref) / risk) * (1.0 + 0.5 * len(got))
            out.append(Signal(side, "responsive", hit[0], ref, stop, tgt, score,
                              "%s probed %.2f, closed back inside; flow: %s" % (hit[0], hit[1], ",".join(got) or "-")))

    # ---------------- initiative: trend-day pullback to VWAP, defended by the flow ----------------
    if p["initiative"]:
        m = p["i_slope_candles"]
        if ncand > m:
            back = ses[-1 - m]
            for side in ("LONG", "SHORT"):
                sgn = 1.0 if side == "LONG" else -1.0
                if sgn * (k.c - k.vwap) <= 0:
                    continue
                if sgn * (k.vwap - back.vwap) <= 0 or sgn * (k.cvd - back.cvd) <= 0:
                    continue
                if p["i_need_poc_migration"] and sgn * (k.spoc - back.spoc) < 0:
                    continue
                zone = prev.vwap + sgn * p["i_zone_sd"] * (prev.sd or 0.0)
                if side == "LONG" and not (k.l <= zone and k.c > prev.vwap):
                    continue
                if side == "SHORT" and not (k.h >= zone and k.c < prev.vwap):
                    continue
                if sgn * k.dpct < p["i_delta_min"]:
                    continue
                ref = k.c
                raw = (k.l - p["stop_buf_atr"] * atr) if side == "LONG" else (k.h + p["stop_buf_atr"] * atr)
                stop = _bounded_stop(side, ref, raw, atr, p)
                if stop is None:
                    continue
                risk = abs(ref - stop)
                tgt = ref + sgn * p["i_rr"] * risk
                score = p["i_rr"] * (1.0 + abs(k.dpct))
                out.append(Signal(side, "initiative", "VWAP", ref, stop, tgt, score,
                                  "trend %s: pullback to VWAP %.2f held, delta %+.0f%%"
                                  % ("up" if side == "LONG" else "down", prev.vwap, 100 * k.dpct)))

    # ---------------- momentum: trend away from VWAP with the session's order flow behind it ----------------
    if p.get("momentum"):
        m = p["m_slope_candles"]
        if ncand > m and k.sd and k.sd > 0:
            back = ses[-1 - m]
            sv = sum(x.v for x in ses)
            for side in ("LONG", "SHORT"):
                sgn = 1.0 if side == "LONG" else -1.0
                z = sgn * (k.c - k.vwap) / k.sd
                if not (p["m_z_min"] <= z <= p["m_z_max"]):
                    continue
                if sgn * (k.vwap - back.vwap) < p["m_slope_min"] * atr:
                    continue
                if sv <= 0 or sgn * k.cvd / sv < p["m_cvd_min"]:
                    continue
                if p["m_or_break"] and (k.orh is None or (k.c <= k.orh if side == "LONG" else k.c >= k.orl)):
                    continue
                if sgn * k.dpct < p["m_delta_min"]:
                    continue
                if p["m_pullback"] == "ret3":
                    b3 = ses[-4] if ncand >= 4 else ses[0]
                    if sgn * (k.c - b3.c) >= 0:
                        continue
                elif p["m_pullback"] == "vwapzone":
                    zone = prev.vwap + sgn * p["m_zone_sd"] * (prev.sd or 0.0)
                    if (side == "LONG" and k.l > zone) or (side == "SHORT" and k.h < zone):
                        continue
                ref = k.c
                if p["m_stop"] == "vwap":
                    raw = (k.vwap - p["stop_buf_atr"] * atr) if side == "LONG" else (k.vwap + p["stop_buf_atr"] * atr)
                else:
                    raw = (k.l - p["stop_buf_atr"] * atr) if side == "LONG" else (k.h + p["stop_buf_atr"] * atr)
                stop = _bounded_stop(side, ref, raw, atr, p)
                if stop is None:
                    continue
                risk = abs(ref - stop)
                tgt = ref + sgn * p["m_rr"] * risk
                score = z * (1.0 + sgn * k.cvd / sv)
                out.append(Signal(side, "momentum", "VWAP%+.1fsd" % (sgn * z), ref, stop, tgt, score,
                                  "trend %s: %.1f sd %s VWAP %.2f, VWAP %+.1f ATR in %d candles, session delta %+.0f%%, "
                                  "candle delta %+.0f%%" % ("up" if side == "LONG" else "down", z,
                                                            "above" if side == "LONG" else "below", k.vwap,
                                                            (k.vwap - back.vwap) / atr, m, 100 * k.cvd / sv,
                                                            100 * k.dpct)))
    return out


def best_signal(signals):
    if not signals:
        return None
    return max(signals, key=lambda s: s.score)


# --------------------------------------------------------------------------- #
# exits on the underlying, minute by minute (shared by the replay / backtest and the live position check)
# --------------------------------------------------------------------------- #
class ExitPlan:
    """Underlying-price exits of one trade: stop, target, optional breakeven, time stop."""

    __slots__ = ("side", "entry", "stop", "target", "risk", "be_at_r", "be_done", "deadline", "best")

    def __init__(self, side, entry, stop, target, deadline_minute=None, be_at_r=0.0):
        self.side = side
        self.entry = entry
        self.stop = stop
        self.target = target
        self.risk = abs(entry - stop)
        self.be_at_r = be_at_r
        self.be_done = False
        self.deadline = deadline_minute
        self.best = entry

    def check_bar(self, minute, o, h, l, c):
        """Walk one 1-minute bar (assumed path: open, the adverse extreme, the favourable extreme, close).
        Returns (reason, price) when the trade ends in this bar, else None."""
        long_ = self.side == "LONG"
        # gap through a level at the open
        if long_:
            if o <= self.stop:
                return ("breakeven" if self.be_done else "stop"), o
            if o >= self.target:
                return "target", o
        else:
            if o >= self.stop:
                return ("breakeven" if self.be_done else "stop"), o
            if o <= self.target:
                return "target", o
        # adverse first (conservative)
        if long_ and l <= self.stop:
            return ("breakeven" if self.be_done else "stop"), self.stop
        if (not long_) and h >= self.stop:
            return ("breakeven" if self.be_done else "stop"), self.stop
        if long_ and h >= self.target:
            return "target", self.target
        if (not long_) and l <= self.target:
            return "target", self.target
        # breakeven after the bar (it can only act from the next bar on)
        fav = h if long_ else l
        self.best = max(self.best, fav) if long_ else min(self.best, fav)
        if self.be_at_r > 0 and not self.be_done and self.risk > 0:
            if (self.best - self.entry if long_ else self.entry - self.best) >= self.be_at_r * self.risk:
                self.stop = self.entry
                self.be_done = True
        if self.deadline is not None and minute + 1 >= self.deadline:
            return "time", c
        return None

    def check_price(self, price):
        """Live check on a single price (stop first). Returns the reason or None."""
        if self.side == "LONG":
            if price <= self.stop:
                return "breakeven" if self.be_done else "stop"
            if price >= self.target:
                return "target"
            self.best = max(self.best, price)
            fav = self.best - self.entry
        else:
            if price >= self.stop:
                return "breakeven" if self.be_done else "stop"
            if price <= self.target:
                return "target"
            self.best = min(self.best, price)
            fav = self.entry - self.best
        if self.be_at_r > 0 and not self.be_done and self.risk > 0 and fav >= self.be_at_r * self.risk:
            self.stop = self.entry
            self.be_done = True
        return None


# --------------------------------------------------------------------------- #
# option pricing (Black-Scholes; used to size, to estimate premium moves and in the offline backtest)
# --------------------------------------------------------------------------- #
def bs_price(spot, strike, t_years, vol, right, rate=0.0):
    """European option price. right 'CE' / 'PE'. Intrinsic value when t or vol is 0."""
    if t_years <= 0 or vol <= 0:
        return max(0.0, spot - strike) if right == "CE" else max(0.0, strike - spot)
    sq = vol * math.sqrt(t_years)
    d1 = (math.log(spot / strike) + (rate + 0.5 * vol * vol) * t_years) / sq
    d2 = d1 - sq
    if right == "CE":
        return spot * norm_cdf(d1) - strike * math.exp(-rate * t_years) * norm_cdf(d2)
    return strike * math.exp(-rate * t_years) * norm_cdf(-d2) - spot * norm_cdf(-d1)


def bs_delta(spot, strike, t_years, vol, right, rate=0.0):
    if t_years <= 0 or vol <= 0:
        if right == "CE":
            return 1.0 if spot > strike else 0.0
        return -1.0 if spot < strike else 0.0
    sq = vol * math.sqrt(t_years)
    d1 = (math.log(spot / strike) + (rate + 0.5 * vol * vol) * t_years) / sq
    return norm_cdf(d1) if right == "CE" else norm_cdf(d1) - 1.0


def implied_vol(price, spot, strike, t_years, right, lo=0.01, hi=3.0):
    """Bisection implied volatility, None when the price is outside the no-arbitrage range."""
    if price <= 0 or t_years <= 0:
        return None
    intrinsic = max(0.0, spot - strike) if right == "CE" else max(0.0, strike - spot)
    if price < intrinsic - 1e-9:
        return None
    if bs_price(spot, strike, t_years, hi, right) < price:
        return None
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if bs_price(spot, strike, t_years, mid, right) > price:
            hi = mid
        else:
            lo = mid
    return 0.5 * (lo + hi)


# --------------------------------------------------------------------------- #
# charges
# --------------------------------------------------------------------------- #
CHARGE_RATES = {
    # brokerage per order (Rs), plus % rates of turnover: stt/ctt on sells, stamp on buys, txn, sebi, ipft
    "NSE_OPT": {"brokerage": 20.0, "brokerage_pct": None, "stt_sell": 0.15, "stamp_buy": 0.003,
                "txn": 0.03503, "sebi": 0.0001, "ipft": 0.0005, "gst": 18.0},
    "MCX_OPT": {"brokerage": 20.0, "brokerage_pct": None, "stt_sell": 0.05, "stamp_buy": 0.003,
                "txn": 0.0418, "sebi": 0.0001, "ipft": 0.0, "gst": 18.0},
    "NSE_EQ_INTRADAY": {"brokerage": 20.0, "brokerage_pct": 0.03, "stt_sell": 0.025, "stamp_buy": 0.003,
                        "txn": 0.00297, "sebi": 0.0001, "ipft": 0.0001, "gst": 18.0},
}


class Charges:
    """Estimated broker + statutory charges of one executed order (rates in % of turnover)."""

    def __init__(self, rates):
        self.r = dict(rates)

    def order(self, side, turnover):
        if turnover <= 0:
            return 0.0
        r = self.r
        brk = r["brokerage"]
        if r.get("brokerage_pct"):
            brk = min(brk, turnover * r["brokerage_pct"] / 100.0)
        txn = turnover * r["txn"] / 100.0
        sebi = turnover * r["sebi"] / 100.0
        ipft = turnover * r.get("ipft", 0.0) / 100.0
        stt = turnover * r["stt_sell"] / 100.0 if side == "SELL" else 0.0
        stamp = turnover * r["stamp_buy"] / 100.0 if side == "BUY" else 0.0
        gst = (brk + txn + sebi + ipft) * r["gst"] / 100.0
        return brk + txn + sebi + ipft + stt + stamp + gst

    def round_trip(self, buy_turnover, sell_turnover):
        return self.order("BUY", buy_turnover) + self.order("SELL", sell_turnover)
