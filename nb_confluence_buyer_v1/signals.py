"""
signals.py - S1 (OI), S2 (price/EMA9), S3 (order flow), the EMA9 exit rule and the ATR
behind the scalp exits.

Pure functions over closed-candle arrays (oldest first, last element = the
candle that just closed). Each returns a Signal: direction +1 bullish, -1
bearish, 0 none, plus a reason and the values that went into it (for logs).
"""

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd


@dataclass
class Signal:
    direction: int = 0
    reason: str = ""
    values: dict = field(default_factory=dict)


def ema(values, period):
    """EMA with alpha = 2/(period+1), seeded with the first value (pandas ewm adjust=False)."""
    x = np.asarray(values, dtype=float)
    out = np.empty_like(x)
    if x.size == 0:
        return out
    a = 2.0 / (period + 1.0)
    out[0] = x[0]
    for i in range(1, x.size):
        out[i] = a * x[i] + (1.0 - a) * out[i - 1]
    return out


def _cross_up(a, b, t):
    return a[t] > b[t] and a[t - 1] <= b[t - 1]


def _cross_down(a, b, t):
    return a[t] < b[t] and a[t - 1] >= b[t - 1]


def bars_since_cross(a, b, lookback, up=True):
    """0 if the cross happened on the last candle, 1 one candle earlier, ...; None if not within lookback."""
    n = len(a)
    for k in range(min(lookback, n - 1)):
        t = n - 1 - k
        if (_cross_up if up else _cross_down)(a, b, t):
            return k
    return None


def count_crosses(a, b, window):
    """EMA crossings (either way) in transitions ending on the last `window` candles."""
    s = np.sign(np.asarray(a, dtype=float) - np.asarray(b, dtype=float))
    for i in range(1, len(s)):          # treat 'touching' as keeping the previous side
        if s[i] == 0:
            s[i] = s[i - 1]
    n = len(s)
    c = 0
    for t in range(max(1, n - window), n):
        if s[t] != 0 and s[t - 1] != 0 and s[t] != s[t - 1]:
            c += 1
    return c


# --------------------------------------------------------------------------- #
# S1 - futures open interest
# --------------------------------------------------------------------------- #
def s1_oi(fut_close, oi, period=9, lookback=3):
    c = np.asarray(fut_close, dtype=float)
    o = np.asarray(oi, dtype=float)
    need = period + lookback + 1
    if len(o) < need or len(c) < 2:
        return Signal(0, "S1 warm-up: %d/%d OI candles" % (len(o), need), {})
    bad = np.flatnonzero(~(np.isfinite(o) & (o > 0)))
    if bad.size:
        if bad[-1] == len(o) - 1:
            return Signal(0, "S1 OI missing on this candle", {})
        # Older candles without OI (e.g. the history API returned none): run the EMA over the
        # unbroken stretch of candles that have it, so a gap never poisons the average.
        o = o[bad[-1] + 1:]
        if len(o) < need:
            return Signal(0, "S1 OI missing in recent candles (%d/%d with OI)" % (len(o), need), {})
    e = ema(o, period)
    v = {"oi": o[-1], "oi_ema": e[-1], "d_oi": o[-1] - o[-2], "fut_close": c[-1], "d_fut": c[-1] - c[-2]}
    if not o[-1] > e[-1]:
        return Signal(0, "OI below EMA9", v)
    k = bars_since_cross(o, e, lookback, up=True)
    v["oi_cross_ago"] = k
    if k is None:
        return Signal(0, "OI above EMA9 but no cross in last %d" % lookback, v)
    if not o[-1] > o[-2]:
        return Signal(0, "OI not rising on this candle", v)
    if c[-1] > c[-2]:
        return Signal(1, "long buildup", v)
    if c[-1] < c[-2]:
        return Signal(-1, "short buildup", v)
    return Signal(0, "futures close unchanged", v)


# --------------------------------------------------------------------------- #
# S2 - index price vs EMA9
# --------------------------------------------------------------------------- #
def s2_price(close, period=9, lookback=3, whipsaw_window=6, whipsaw_max=2):
    c = np.asarray(close, dtype=float)
    need = period + whipsaw_window + 1
    if len(c) < need:
        return Signal(0, "S2 warm-up: %d/%d candles" % (len(c), need), {})
    e = ema(c, period)
    crosses = count_crosses(c, e, whipsaw_window)
    v = {"close": c[-1], "ema9": e[-1], "crosses6": crosses}
    if crosses > whipsaw_max:
        return Signal(0, "whipsaw: %d EMA9 crosses in last %d" % (crosses, whipsaw_window), v)
    if c[-1] > e[-1]:
        k = bars_since_cross(c, e, lookback, up=True)
        v["px_cross_ago"] = k
        if k is not None:
            return Signal(1, "close crossed above EMA9 %d bar(s) ago" % k, v)
        return Signal(0, "above EMA9, no fresh cross", v)
    if c[-1] < e[-1]:
        k = bars_since_cross(c, e, lookback, up=False)
        v["px_cross_ago"] = k
        if k is not None:
            return Signal(-1, "close crossed below EMA9 %d bar(s) ago" % k, v)
        return Signal(0, "below EMA9, no fresh cross", v)
    return Signal(0, "close equals EMA9", v)


def ema_exit(close, direction, period=9, mode="close"):
    """True when the index closed back across EMA9 against a position of `direction`.

    mode "close": the close is on the wrong side of EMA9 (default).
    mode "cross": only a fresh cross against the position on this candle.
    mode "off":   never.
    """
    c = np.asarray(close, dtype=float)
    if len(c) < 2 or str(mode).lower() == "off":
        return False, float("nan")
    e = ema(c, period)
    if str(mode).lower() == "cross":
        if direction > 0:
            return bool(c[-1] < e[-1] and c[-2] >= e[-2]), float(e[-1])
        return bool(c[-1] > e[-1] and c[-2] <= e[-2]), float(e[-1])
    if direction > 0:
        return bool(c[-1] < e[-1]), float(e[-1])
    return bool(c[-1] > e[-1]), float(e[-1])


def candle_atr(starts, highs, lows, closes, period=14):
    """ATR after each candle: the mean true range of the last `period` candles (NaN before that).

    True range = max(high - low, |high - previous close|, |low - previous close|), except that a
    session's first candle counts only its own high - low (the overnight gap is not intraday range).
    `starts` are candle start times (UTC epoch seconds); sessions are IST days."""
    h = np.asarray(highs, dtype=float)
    lo = np.asarray(lows, dtype=float)
    c = np.asarray(closes, dtype=float)
    n = len(c)
    if n == 0:
        return np.full(0, np.nan)
    day = (np.asarray(starts, dtype=np.int64) + 19800) // 86400
    pc = np.full(n, np.nan)
    pc[1:] = c[:-1]
    pc[1:][day[1:] != day[:-1]] = np.nan
    tr = h - lo
    with np.errstate(invalid="ignore"):
        gap = np.maximum(np.abs(h - pc), np.abs(lo - pc))
        tr = np.where(np.isfinite(pc) & (gap > tr), gap, tr)
    p = max(1, int(period))
    return pd.Series(tr).rolling(p, min_periods=p).mean().to_numpy(dtype=float)


# --------------------------------------------------------------------------- #
# S3 - order flow on the futures candle
# --------------------------------------------------------------------------- #
def s3_orderflow(flow, fut_close, vwap, delta_min_frac=0.10, imb_bull=1.2, imb_bear=0.83, max_gap=20.0,
                 min_depth_samples=60):
    v = {"delta": None, "volume": None, "imbalance": None, "vwap": vwap, "fut_close": fut_close}
    if not flow or not flow.get("present"):
        return Signal(0, "no futures trades/ticks in candle", v)
    vol = float(flow.get("volume") or 0.0)
    delta = float(flow.get("delta") or 0.0)
    imb = flow.get("imbalance")
    v.update({"delta": delta, "volume": vol, "imbalance": imb, "depth_src": flow.get("depth_src"),
              "depth_samples": flow.get("depth_samples"), "max_gap": flow.get("max_gap")})
    if not flow.get("complete"):
        return Signal(0, "partial candle (feed started/reconnected mid-candle)", v)
    if flow.get("max_gap", 0) > max_gap:
        return Signal(0, "feed gap %.0fs in candle" % flow.get("max_gap", 0), v)
    if (flow.get("depth_samples") or 0) < min_depth_samples:
        return Signal(0, "too few depth samples (%s)" % flow.get("depth_samples"), v)
    if vol <= 0:
        return Signal(0, "zero futures volume", v)
    frac = abs(delta) / vol
    d_dir = 0
    if frac >= delta_min_frac:
        d_dir = 1 if delta > 0 else -1 if delta < 0 else 0
    i_dir = 0
    if imb is not None and not (isinstance(imb, float) and math.isnan(imb)):
        if imb >= imb_bull:
            i_dir = 1
        elif imb <= imb_bear:
            i_dir = -1
    w_dir = 0
    if vwap is not None and not (isinstance(vwap, float) and math.isnan(vwap)) and fut_close is not None:
        w_dir = 1 if fut_close > vwap else -1 if fut_close < vwap else 0
    v.update({"delta_frac": frac, "d_dir": d_dir, "i_dir": i_dir, "w_dir": w_dir})
    if d_dir != 0 and d_dir == i_dir == w_dir:
        return Signal(d_dir, "delta, depth and VWAP agree", v)
    return Signal(0, "order flow mixed (delta %+d, depth %+d, vwap %+d)" % (d_dir, i_dir, w_dir), v)
