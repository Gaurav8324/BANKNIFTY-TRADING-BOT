"""
vpin.py - S5: VPIN (Volume-Synchronized Probability of Informed Trading) on the futures.

Easley, Lopez de Prado & O'Hara (2012), "Flow Toxicity and Liquidity in a High-Frequency World":

1. Classify each 1-minute futures bar's volume as buying or selling with Bulk Volume
   Classification (BVC): buy share = N(dP / sigma), where dP is the bar's price change, sigma
   the standard deviation of recent 1-minute changes and N the standard normal CDF. BVC needs
   only bars, which is what Dhan provides (its feed and history are snapshots and bars, not
   tick-by-tick trades).
2. Pour the classified volume, in time order, into equal-volume buckets of about 1/50 of a
   session's volume (past sessions: their own volume / 50; today: recent average daily volume / 50).
3. VPIN = sum |buy - sell| / sum volume over the last n buckets: 0 = perfectly balanced flow,
   1 = all of it one way.

A VPIN high against its own recent history (percentile) means one-sided, "toxic" flow: liquidity
providers keep getting run over and price tends to move. The net flow (buy - sell) of the last
few buckets gives the direction: S5 = +1 (toxic buying), -1 (toxic selling) or 0.

Pure functions over a DataFrame of 1-minute bars (index = bar start, UTC epoch seconds).
"""

import math
from dataclasses import dataclass, replace

import numpy as np
import pandas as pd

from data import at, epoch_from_ist, expiry_for, ist_from_epoch
from risk import scalp_exit, scalp_plan
from signals import Signal, candle_atr

_VP_IST = 19800          # IST offset, seconds
_VP_BAR = 60             # bar length, seconds
_VP_MIN_SESSION_BARS = 120   # a day needs this many 1-minute bars to count as a session for the bucket size
_VP_SQRT2 = math.sqrt(2.0)


@dataclass
class VpinResult:
    ready: bool = False
    reason: str = ""
    vpin: float = float("nan")         # VPIN at the last completed bucket
    cdf: float = float("nan")          # share of recent bucket VPIN values <= this one (0..1)
    flow: float = float("nan")         # net (buy - sell) / volume over the last few buckets (-1..1)
    bucket_size: float = float("nan")  # today's bucket size (contracts' quantity)
    buckets_today: int = 0
    buckets: int = 0
    bars: int = 0
    sessions: int = 0


# --------------------------------------------------------------------------- #
# building blocks
# --------------------------------------------------------------------------- #
def vp_days(starts):
    """IST trading-day number of each bar."""
    return (np.asarray(starts, dtype=np.int64) + _VP_IST) // 86400


def vp_price_changes(days, opens, closes):
    """1-minute price changes; a session's first bar uses close - open (the overnight gap is not flow)."""
    c = np.asarray(closes, dtype=float)
    o = np.asarray(opens, dtype=float)
    dp = np.empty(len(c))
    if len(c) == 0:
        return dp
    dp[1:] = c[1:] - c[:-1]
    first = np.ones(len(c), dtype=bool)
    first[1:] = np.asarray(days)[1:] != np.asarray(days)[:-1]
    dp[first] = c[first] - o[first]
    return dp


def vp_rolling_sigma(dp, bars=375, min_bars=30):
    """Std of the previous `bars` price changes (never including the bar being classified)."""
    s = pd.Series(np.asarray(dp, dtype=float)).rolling(int(bars), min_periods=int(min_bars)).std(ddof=0)
    return s.shift(1).to_numpy(dtype=float)


def vp_buy_share(dp, sigma):
    """BVC: share of each bar's volume that was buying = N(dP / sigma). NaN where sigma is unknown."""
    out = np.full(len(dp), np.nan)
    for i in range(len(dp)):
        s, d = sigma[i], dp[i]
        if not (math.isfinite(s) and math.isfinite(d)):
            continue
        out[i] = 0.5 if s <= 0 else 0.5 * (1.0 + math.erf(d / (s * _VP_SQRT2)))
    return out


def vp_bucket_sizes(days, volumes, today_day, per_day=50, adv_days=5):
    """Bucket size per day, so that each session splits into about `per_day` buckets.

    A completed session (>= 120 bars, before today) uses its own volume / per_day: every past session
    then has the same number of buckets however busy it was, which keeps the VPIN history comparable
    across the monthly futures roll (the new contract's earlier sessions traded a fraction of its
    normal volume). Today, whose total is not known yet, and any short session use the mean volume of
    the previous `adv_days` full sessions / per_day, but never less than the previous full session.
    Returns (sizes {day: size}, number of full sessions before today)."""
    d = np.asarray(days, dtype=np.int64)
    v = np.asarray(volumes, dtype=float)
    uniq, inv = np.unique(d, return_inverse=True)
    tot = np.bincount(inv, weights=v, minlength=len(uniq)) if len(uniq) else np.array([])
    cnt = np.bincount(inv, minlength=len(uniq)) if len(uniq) else np.array([])
    total = {int(x): float(t) for x, t in zip(uniq, tot)}
    bars = {int(x): int(n) for x, n in zip(uniq, cnt)}
    full = [x for x in sorted(total) if x < today_day and bars[x] >= _VP_MIN_SESSION_BARS]

    def from_average(day):
        prev = [x for x in full if x < day][-int(adv_days):]
        if prev:
            adv = max(sum(total[x] for x in prev) / len(prev), total[prev[-1]])
            if adv > 0:
                return adv / float(per_day)
        return None

    sizes = {}
    for day in sorted(set(total) | {int(today_day)}):
        if day > today_day:
            continue
        own = day < today_day and bars.get(day, 0) >= _VP_MIN_SESSION_BARS and total[day] > 0
        size = total[day] / float(per_day) if own else from_average(day)
        if size:
            sizes[day] = size
    return sizes, len(full)


def vp_fill_buckets(days, starts, volumes, share, sizes):
    """Equal-volume buckets, in time order. A bar larger than the room left spills into new buckets.

    A session's unfinished last bucket is dropped (bucket sizes change from day to day).
    Returns dict of arrays: end (start of the bar that completed it), buy, sell, size, day."""
    end, buy, sell, size_l, day_l = [], [], [], [], []
    cur, vb, vs, filled = None, 0.0, 0.0, 0.0
    for i in range(len(volumes)):
        d = int(days[i])
        if d != cur:
            cur, vb, vs, filled = d, 0.0, 0.0, 0.0
        size = sizes.get(d)
        f = share[i]
        v = float(volumes[i])
        if not size or not math.isfinite(f) or not v > 0:
            continue
        while v > 1e-9:
            take = min(v, size - filled)
            vb += take * f
            vs += take * (1.0 - f)
            filled += take
            v -= take
            if filled >= size * (1.0 - 1e-9):
                end.append(int(starts[i]))
                buy.append(vb)
                sell.append(vs)
                size_l.append(size)
                day_l.append(d)
                vb = vs = filled = 0.0
    return {"end": np.asarray(end, dtype=np.int64), "buy": np.asarray(buy, dtype=float),
            "sell": np.asarray(sell, dtype=float), "size": np.asarray(size_l, dtype=float),
            "day": np.asarray(day_l, dtype=np.int64)}


def vp_series(buy, sell, size, window=25):
    """VPIN after each bucket: sum |buy - sell| / sum size over the last `window` buckets (NaN before)."""
    imb = np.abs(np.asarray(buy, dtype=float) - np.asarray(sell, dtype=float))
    sz = np.asarray(size, dtype=float)
    n = len(imb)
    out = np.full(n, np.nan)
    w = int(window)
    if w >= 1 and n >= w:
        ci = np.concatenate([[0.0], np.cumsum(imb)])
        cs = np.concatenate([[0.0], np.cumsum(sz)])
        k = np.arange(w, n + 1)
        out[w - 1:] = (ci[k] - ci[k - w]) / (cs[k] - cs[k - w])
    return out


# --------------------------------------------------------------------------- #
# VPIN state at a candle close
# --------------------------------------------------------------------------- #
def compute_vpin(df, upto, today_day=None, buckets_per_day=50, window=25, adv_days=5, sigma_bars=375,
                 cdf_buckets=500, flow_buckets=5, min_history=100, max_stale=600):
    """VPIN, its percentile and the recent net flow from the 1-minute bars that closed by `upto`."""
    r = VpinResult()
    if df is None or len(df) == 0:
        r.reason = "VPIN: no 1-minute futures bars"
        return r
    t = df[df.index.to_numpy(dtype=np.int64) + _VP_BAR <= upto + 0.001]
    if len(t) == 0:
        r.reason = "VPIN: no closed 1-minute futures bars"
        return r
    starts = t.index.to_numpy(dtype=np.int64)
    opens = t["open"].to_numpy(dtype=float)
    closes = t["close"].to_numpy(dtype=float)
    vols = np.nan_to_num(t["volume"].to_numpy(dtype=float), nan=0.0)
    ok = np.isfinite(opens) & np.isfinite(closes)
    starts, opens, closes, vols = starts[ok], opens[ok], closes[ok], vols[ok]
    days = vp_days(starts)
    if today_day is None:
        today_day = int((int(upto) - 1 + _VP_IST) // 86400)
    r.bars = len(starts)
    sizes, r.sessions = vp_bucket_sizes(days, vols, today_day, buckets_per_day, adv_days)
    if today_day not in sizes:
        r.reason = "VPIN warm-up: no earlier session to size the buckets"
        return r
    r.bucket_size = sizes[today_day]
    dp = vp_price_changes(days, opens, closes)
    share = vp_buy_share(dp, vp_rolling_sigma(dp, sigma_bars))
    b = vp_fill_buckets(days, starts, vols, share, sizes)
    r.buckets = len(b["end"])
    r.buckets_today = int((b["day"] == today_day).sum())
    if r.buckets < window:
        r.reason = "VPIN warm-up: %d/%d buckets" % (r.buckets, window)
        return r
    vp = vp_series(b["buy"], b["sell"], b["size"], window)
    r.vpin = float(vp[-1])
    hist = vp[np.isfinite(vp)][:-1][-int(cdf_buckets):]
    if len(hist) < min_history:
        r.reason = "VPIN warm-up: %d/%d buckets of history" % (len(hist), min_history)
        return r
    r.cdf = float(((hist < r.vpin).sum() + 0.5 * (hist == r.vpin).sum()) / len(hist))   # mid-rank for ties
    if upto - (int(starts[-1]) + _VP_BAR) > max_stale:
        r.reason = "VPIN: no futures bars for %d min" % ((upto - int(starts[-1]) - _VP_BAR) // 60)
        return r
    k = int(flow_buckets)
    if r.buckets_today < k:
        r.reason = "VPIN: %d/%d buckets completed today" % (r.buckets_today, k)
        return r
    r.flow = float((b["buy"][-k:] - b["sell"][-k:]).sum() / b["size"][-k:].sum())
    r.ready = True
    r.reason = "ok"
    return r


# --------------------------------------------------------------------------- #
# S5 signal and the flow exit
# --------------------------------------------------------------------------- #
def s5_vpin(r, cdf_min=0.80, flow_min=0.15):
    """+1 toxic buying, -1 toxic selling, 0 otherwise."""
    v = {"vpin": r.vpin, "cdf": r.cdf, "flow": r.flow, "bucket": r.bucket_size, "buckets_today": r.buckets_today}
    if not r.ready:
        return Signal(0, r.reason, v)
    pct = int(round(r.cdf * 100))
    if r.cdf < cdf_min:
        return Signal(0, "VPIN pct %d < %d: flow not toxic" % (pct, int(round(cdf_min * 100))), v)
    if r.flow >= flow_min:
        return Signal(1, "toxic buying: VPIN pct %d, net flow %+.2f" % (pct, r.flow), v)
    if r.flow <= -flow_min:
        return Signal(-1, "toxic selling: VPIN pct %d, net flow %+.2f" % (pct, r.flow), v)
    return Signal(0, "VPIN pct %d but net flow %+.2f too weak" % (pct, r.flow), v)


def vpin_flow_against(r, direction, flow_min=0.15):
    """True when the recent net flow has turned at least `flow_min` against a position of `direction`."""
    if r is None or not r.ready or not math.isfinite(r.flow):
        return False
    return r.flow <= -flow_min if direction > 0 else r.flow >= flow_min


def s5_vwap_filter(sig, close, vwap):
    """S5 only with the session's trend: CE when the futures close above their VWAP, PE when below."""
    if sig.direction == 0:
        return sig
    c = float(close) if close is not None else float("nan")
    w = float(vwap) if vwap is not None else float("nan")
    v = dict(sig.values, vwap=w)
    if not (math.isfinite(c) and math.isfinite(w)):
        return Signal(0, sig.reason + ", but the futures VWAP is unknown", v)
    if sig.direction > 0 and c <= w:
        return Signal(0, sig.reason + ", but futures %.2f not above VWAP %.2f" % (c, w), v)
    if sig.direction < 0 and c >= w:
        return Signal(0, sig.reason + ", but futures %.2f not below VWAP %.2f" % (c, w), v)
    return Signal(sig.direction, sig.reason + ", futures %s VWAP %.2f" % ("above" if sig.direction > 0 else "below", w),
                  v)


def _vp_num(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return float("nan")
    return v if math.isfinite(v) else float("nan")


def cost_points(round_trip, lot, price, delta=0.5, slip_frac=0.00004):
    """Round-trip cost of one ATM lot in futures points: the charges (Rs) / (0.5 delta x lot) plus about one
    NIFTY point (0.004% of the futures price) of spread and delay."""
    return float(round_trip) / (float(delta) * float(lot)) + float(slip_frac) * float(price)


def s5_entry_filters(sig, close, vwap, atr, oi_now=None, oi_then=None, cost=0.0, max_vwap_atr=0.0, oi_confirm=False,
                     max_cost_atr=0.0):
    """Extra S5 entry checks, each off at 0 / False; the reason says which one blocked.

    max_cost_atr  skip when the round-trip cost (futures points, cost_points) is more than this many ATR: in a
                  quiet market a 1.5 ATR target hardly pays for the trade.
    max_vwap_atr  skip when the futures are already more than this many ATR beyond their VWAP in the signal's
                  direction: a late entry into a stretched move.
    oi_confirm    the futures OI must have risen over the last 15 minutes: new positions behind the flow, not
                  short covering (CE) or long liquidation (PE), which tend to fade sooner."""
    if sig.direction == 0 or not (max_cost_atr > 0 or max_vwap_atr > 0 or oi_confirm):
        return sig
    d = sig.direction
    a, c, w = _vp_num(atr), _vp_num(close), _vp_num(vwap)
    v = dict(sig.values, atr=a)
    reason = sig.reason
    if max_cost_atr > 0:
        if not a > 0:
            return Signal(0, reason + ", but the ATR is unknown (cost filter)", v)
        v["cost_atr"] = float(cost) / a
        if float(cost) > max_cost_atr * a:
            return Signal(0, reason + ", but costs %.1f pts = %.2f ATR > %.2f" % (cost, cost / a, max_cost_atr), v)
    if max_vwap_atr > 0:
        if not (a > 0 and math.isfinite(c) and math.isfinite(w)):
            return Signal(0, reason + ", but the VWAP or ATR is unknown (stretch filter)", v)
        s = d * (c - w) / a
        v["stretch"] = s
        if s > max_vwap_atr:
            return Signal(0, reason + ", but futures %.1f ATR %s VWAP > %.1f" % (s, "above" if d > 0 else "below",
                                                                              max_vwap_atr), v)
    if oi_confirm:
        n, t = _vp_num(oi_now), _vp_num(oi_then)
        if not (n > 0 and t > 0):
            return Signal(0, reason + ", but the futures OI is unknown", v)
        v["oi_change"] = n - t
        if n <= t:
            return Signal(0, reason + ", but futures OI %+.0f in 15 min (no new positions)" % (n - t), v)
        reason += ", OI %+.0f in 15 min" % (n - t)
    return Signal(d, reason, v)


# --------------------------------------------------------------------------- #
# replay over history (VPIN_REPLAY_DAYS): how S5 would have traded, in futures points
# --------------------------------------------------------------------------- #
@dataclass
class ReplayTrade:
    direction: int
    entry_ts: int
    entry: float
    exit_ts: int = 0
    exit: float = float("nan")
    reason: str = ""
    plan: object = None                # ScalpPlan with the scalp exits, None for S5's own exits only
    entry_bar: int = 0                 # start of the 1-minute bar whose close is the entry price
    exit_bar: int = 0                  # start of the 1-minute bar the exit price comes from ...
    exit_at: str = "close"             # ... its close, its open, or a "level" (target / stop) inside it

    @property
    def points(self):
        return self.direction * (self.exit - self.entry)


@dataclass
class ReplayState:
    ts: int                            # 5-minute boundary (epoch seconds)
    px: float                          # futures close of the day's last 1-minute bar that ended by ts
    r: VpinResult                      # VPIN exactly as compute_vpin(df, ts) gives it
    vwap: float                        # the day's futures VWAP (typical price x volume of its bars) up to ts
    atr: float                         # ATR of the 5-minute candles (made of the 1-minute bars) closed by ts
    oi: float = float("nan")           # futures OI at that bar (last known) ...
    oi_then: float = float("nan")      # ... and 15 minutes earlier
    bar: int = 0                       # start of that 1-minute bar


@dataclass
class ReplayData:
    starts: np.ndarray                 # the 1-minute bars (finite prices only), oldest first
    opens: np.ndarray
    highs: np.ndarray
    lows: np.ndarray
    closes: np.ndarray
    days: np.ndarray
    replay_days: list                  # the replayed IST day numbers
    states: dict                       # day -> [ReplayState] in time order


@dataclass
class ReplayRule:
    name: str = "your settings"
    cdf_min: float = 0.80              # S5 thresholds
    flow_min: float = 0.15
    vwap_filter: bool = False          # CE only above the futures VWAP, PE only below
    pause: tuple = ()                  # (("11:30", "13:15"), ...): no new entries in these windows
    target_atr: float = 0.0            # scalp exits on the futures price, in ATR (0 = not used)
    stop_atr: float = 0.0
    time_stop: int = 0                 # minutes (0 = none)
    breakeven_atr: float = 0.0
    flow_exit: bool = True             # exit when the net flow turns flow_min against the position
    max_vwap_atr: float = 0.0          # entry filters (s5_entry_filters), 0 / False = off
    oi_confirm: bool = False
    max_cost_atr: float = 0.0

    @property
    def scalp(self):
        return self.target_atr > 0 or self.stop_atr > 0 or self.time_stop > 0 or self.breakeven_atr > 0

    @property
    def needs_atr(self):
        return self.target_atr > 0 or self.stop_atr > 0 or self.breakeven_atr > 0

    @property
    def filtered(self):
        return self.max_vwap_atr > 0 or self.oi_confirm or self.max_cost_atr > 0

    def key(self):
        return (self.cdf_min, self.flow_min, self.vwap_filter, tuple(self.pause), self.target_atr, self.stop_atr,
                self.time_stop, self.breakeven_atr, self.flow_exit, self.max_vwap_atr, self.oi_confirm,
                self.max_cost_atr)


def vp_hhmm(ts):
    """IST HH:MM of an epoch."""
    t = (int(ts) + _VP_IST) % 86400
    return "%02d:%02d" % (t // 3600, t // 60 % 60)


def vpin_states(df, sessions, atr_period=14, buckets_per_day=50, window=25, adv_days=5, sigma_bars=375,
                cdf_buckets=500, flow_buckets=5, min_history=100, max_stale=600):
    """VPIN (exactly as compute_vpin gives it), VWAP and ATR at every 5-minute boundary of the last
    `sessions` sessions of 1-minute futures bars.

    One pass instead of a compute_vpin call per boundary: the buy/sell split and the buckets of earlier
    sessions are the same at every boundary of a day; only that day's buckets (sized by the recent
    average volume) are filled per replayed day."""
    def col(name, fallback=None):
        if name in df.columns:
            return df[name].to_numpy(dtype=float)
        return fallback

    if df is None or len(df) == 0:
        z = np.zeros(0)
        return ReplayData(np.zeros(0, dtype=np.int64), z, z, z, z, np.zeros(0, dtype=np.int64), [], {})
    starts = df.index.to_numpy(dtype=np.int64)
    opens, closes = col("open"), col("close")
    highs, lows = col("high", np.maximum(opens, closes)), col("low", np.minimum(opens, closes))
    vols = np.nan_to_num(col("volume"), nan=0.0)
    ois = col("oi", np.full(len(starts), np.nan))
    ok = np.isfinite(opens) & np.isfinite(closes)
    starts, opens, closes, highs, lows, vols = starts[ok], opens[ok], closes[ok], highs[ok], lows[ok], vols[ok]
    ois = pd.Series(np.where(np.isfinite(ois[ok]) & (ois[ok] > 0), ois[ok], np.nan)).ffill().to_numpy(dtype=float)
    highs = np.where(np.isfinite(highs), np.maximum(highs, np.maximum(opens, closes)), np.maximum(opens, closes))
    lows = np.where(np.isfinite(lows), np.minimum(lows, np.minimum(opens, closes)), np.minimum(opens, closes))
    days = vp_days(starts)
    rd = ReplayData(starts, opens, highs, lows, closes, days, [], {})
    if not len(starts):
        return rd
    ends = starts + _VP_BAR
    uniq = np.unique(days)
    rd.replay_days = [int(d) for d in uniq][-int(sessions):]
    dp = vp_price_changes(days, opens, closes)
    share = vp_buy_share(dp, vp_rolling_sigma(dp, sigma_bars))
    past_sizes, _ = vp_bucket_sizes(days, vols, int(uniq[-1]) + 1, buckets_per_day, adv_days)
    g = vp_fill_buckets(days, starts, vols, share, past_sizes)
    # 5-minute candles of the bars and their ATR
    cst = (starts // 300) * 300
    first = np.nonzero(np.concatenate([[True], cst[1:] != cst[:-1]]))[0]
    last = np.append(first[1:] - 1, len(cst) - 1)
    c_end = cst[first] + 300
    c_atr = candle_atr(cst[first], np.maximum.reduceat(highs, first), np.minimum.reduceat(lows, first),
                       closes[last], atr_period)
    tpv = (highs + lows + closes) / 3.0 * vols
    for d in rd.replay_days:
        idx = np.nonzero(days == d)[0]
        lo, hi = int(idx[0]), int(idx[-1]) + 1
        sizes_d, n_full = vp_bucket_sizes(days, vols, d, buckets_per_day, adv_days)
        size_d = sizes_d.get(d)
        if size_d:
            bd = vp_fill_buckets(days[lo:hi], starts[lo:hi], vols[lo:hi], share[lo:hi], {d: size_d})
            past = g["day"] < d
            n_past = int(past.sum())
            buy = np.concatenate([g["buy"][past], bd["buy"]])
            sell = np.concatenate([g["sell"][past], bd["sell"]])
            size = np.concatenate([g["size"][past], bd["size"]])
            vp = vp_series(buy, sell, size, window)
            today_ends = bd["end"] + _VP_BAR
        pv, vv = np.cumsum(tpv[lo:hi]), np.cumsum(vols[lo:hi])
        out = []
        b = (int(starts[lo]) // 300 + 1) * 300
        while b <= int(ends[hi - 1]):
            j = int(np.searchsorted(ends, b, side="right")) - 1      # last bar (any day) closed by b
            if j < lo:
                b += 300
                continue
            r = VpinResult(bars=j + 1, sessions=n_full)
            if not size_d:
                r.reason = "VPIN warm-up: no earlier session to size the buckets"
            else:
                r.bucket_size = size_d
                kt = int(np.searchsorted(today_ends, b, side="right"))
                k = n_past + kt
                r.buckets, r.buckets_today = k, kt
                if k < window:
                    r.reason = "VPIN warm-up: %d/%d buckets" % (k, window)
                else:
                    r.vpin = float(vp[k - 1])
                    v = vp[:k]
                    hist = v[np.isfinite(v)][:-1][-int(cdf_buckets):]
                    if len(hist) < min_history:
                        r.reason = "VPIN warm-up: %d/%d buckets of history" % (len(hist), min_history)
                    else:
                        r.cdf = float(((hist < r.vpin).sum() + 0.5 * (hist == r.vpin).sum()) / len(hist))
                        if b - int(ends[j]) > max_stale:
                            r.reason = "VPIN: no futures bars for %d min" % ((b - int(ends[j])) // 60)
                        elif kt < flow_buckets:
                            r.reason = "VPIN: %d/%d buckets completed today" % (kt, flow_buckets)
                        else:
                            r.flow = float((buy[k - flow_buckets:k] - sell[k - flow_buckets:k]).sum()
                                           / size[k - flow_buckets:k].sum())
                            r.ready, r.reason = True, "ok"
            vw = float(pv[j - lo] / vv[j - lo]) if vv[j - lo] > 0 else float("nan")
            ci = int(np.searchsorted(c_end, b, side="right")) - 1
            jt = int(np.searchsorted(ends, b - 900, side="right")) - 1          # 15 minutes earlier (OI filter)
            out.append(ReplayState(int(b), float(closes[j]), r, vw, float(c_atr[ci]) if ci >= 0 else float("nan"),
                                   float(ois[j]), float(ois[jt]) if jt >= 0 else float("nan"), int(starts[j])))
            b += 300
        rd.states[d] = out
    return rd


def _vp_signal(st, rule, cost=0.0):
    """S5 at a replay boundary, with the rule's thresholds, VWAP filter and entry filters (`cost`: round-trip
    cost in futures points, for the cost filter)."""
    s = s5_vpin(st.r, rule.cdf_min, rule.flow_min)
    if rule.vwap_filter:
        s = s5_vwap_filter(s, st.px, st.vwap)
    if rule.filtered:
        s = s5_entry_filters(s, st.px, st.vwap, st.atr, st.oi, st.oi_then, cost, rule.max_vwap_atr, rule.oi_confirm,
                             rule.max_cost_atr)
    return s


def _vp_minute_exit(rd, plan, i):
    """Run 1-minute bar i through a scalp plan: (exit price, exit time, reason, where) or None; `where` says
    which price of the bar it is: "open", "level" (a stop / target level or an extreme inside it) or "close".

    Inside a bar the price is taken to go open -> adverse extreme -> favourable extreme -> close, so a
    bar that touches both the stop and the target counts as a stop. A bar that opens beyond the stop
    exits at its open; a target fills at the target price; the time stop at the close of the bar that
    ends at the deadline."""
    st = int(rd.starts[i])
    o, h, lo, c = float(rd.opens[i]), float(rd.highs[i]), float(rd.lows[i]), float(rd.closes[i])
    worst, best = (lo, h) if plan.direction > 0 else (h, lo)
    for k, (px, t) in enumerate(((o, st), (worst, st + 20), (best, st + 40), (c, st + 59))):
        kind, level = scalp_exit(plan, px, t)
        where = ("open", "level", "level", "close")[k]
        if kind == "stop":
            return (px if k == 0 else level), t + 1, "breakeven stop" if plan.be_done else "stop", where
        if kind == "target":
            return level, t + 1, "target", where
        if kind == "time":                         # bars missing past the deadline: first price after it
            return px, t + 1, "time stop", where
    if plan.deadline and st + _VP_BAR >= plan.deadline:
        return c, st + _VP_BAR + 1, "time stop", "close"
    return None


def _vp_scan(rd, pos, i, hi, upto):
    """Feed the open position's 1-minute bars that ended by `upto` through its plan; next bar index."""
    while i < hi and int(rd.starts[i]) + _VP_BAR <= upto:
        hit = _vp_minute_exit(rd, pos.plan, i)
        i += 1
        if hit is not None:
            pos.exit, pos.exit_ts, pos.reason, pos.exit_at = hit
            pos.exit_bar = int(rd.starts[i - 1])
            break
    return i


def replay_rule(rd, rule, entry_start="09:30", entry_end="14:30", square_off="15:15", cooldown=1, max_entries=2,
                cost=0.0):
    """Trades of one rule over the replayed days, the way the strategy trades it: one position at a time,
    `max_entries` a day, `cooldown` full candles after an exit. An entry at a 5-minute boundary fills at
    that boundary's futures price. Scalp exits are checked on every 1-minute bar; the flow exit and the
    square-off at the 5-minute boundaries. Futures points only (the option's own stop is not simulated).
    `cost`: round-trip cost in futures points, used by the rule's cost filter."""
    trades = []
    for d in rd.replay_days:
        sts = rd.states.get(d) or []
        if not sts:
            continue
        hi = int(np.nonzero(rd.days == d)[0][-1]) + 1
        pos, entries, last_exit, i = None, 0, None, 0
        for st in sts:
            b, hhmm = st.ts, vp_hhmm(st.ts)
            if pos is not None and pos.plan is not None:
                i = _vp_scan(rd, pos, i, hi, b)
                if pos.exit_ts:
                    trades.append(pos)
                    pos, last_exit = None, pos.exit_ts
            if pos is not None:
                why = ""
                if hhmm >= square_off:
                    why = "square-off"
                elif rule.flow_exit and vpin_flow_against(st.r, pos.direction, rule.flow_min):
                    why = "flow exit %+.2f" % st.r.flow
                if why:
                    pos.exit_ts, pos.exit, pos.reason, pos.exit_bar, pos.exit_at = b, st.px, why, st.bar, "close"
                    trades.append(pos)
                    pos, last_exit = None, b + 1          # the live exit lands just after the boundary
            if pos is not None or not entry_start <= hhmm <= entry_end or entries >= int(max_entries):
                continue
            s = _vp_signal(st, rule, cost)
            if s.direction == 0 or any(a <= hhmm < z for a, z in rule.pause):
                continue
            if last_exit is not None:
                first_ok = (math.ceil(last_exit / 300.0 - 1e-9) + max(1, int(cooldown)) - 1) * 300
                if b - 300 < first_ok:
                    continue
            plan = None
            if rule.scalp:
                if rule.needs_atr and not st.atr > 0:
                    continue
                plan = scalp_plan(s.direction, st.px, st.atr, b, rule.target_atr, rule.stop_atr, rule.time_stop,
                                  rule.breakeven_atr)
            pos = ReplayTrade(s.direction, b, st.px, plan=plan, entry_bar=st.bar)
            entries += 1
            i = int(np.searchsorted(rd.starts, b, side="left"))
        if pos is not None:
            last_end = int(rd.starts[hi - 1]) + _VP_BAR
            if pos.plan is not None:
                _vp_scan(rd, pos, i, hi, last_end)
            if not pos.exit_ts:
                pos.exit_ts, pos.exit, pos.reason = last_end, float(rd.closes[hi - 1]), "end of data"
                pos.exit_bar, pos.exit_at = int(rd.starts[hi - 1]), "close"
            trades.append(pos)
    return trades


def replay_signals(rd, rule, entry_start="09:30", entry_end="14:30", horizons=(15, 30, 60), cost=0.0):
    """(ts, direction, cdf, flow, moves) for each S5 signal of the rule inside the entry window, whether or
    not it was traded; `moves` = {minutes: futures change over that many minutes in the signal's direction,
    NaN past the day's data}."""
    out = []
    for d in rd.replay_days:
        idx = np.nonzero(rd.days == d)[0]
        if not len(idx):
            continue
        lo = int(idx[0])
        ends_d = rd.starts[lo:int(idx[-1]) + 1] + _VP_BAR
        for st in rd.states.get(d) or []:
            if not entry_start <= vp_hhmm(st.ts) <= entry_end:
                continue
            s = _vp_signal(st, rule, cost)
            if s.direction == 0:
                continue
            moves = {}
            for h in horizons:
                t = st.ts + 60 * int(h)
                j = int(np.searchsorted(ends_d, t, side="right")) - 1 if t <= int(ends_d[-1]) else -1
                moves[int(h)] = s.direction * (float(rd.closes[lo + j]) - st.px) if j >= 0 else float("nan")
            out.append((st.ts, s.direction, st.r.cdf, st.r.flow, moves))
    return out


def pnl_stats(entry_times, net, replay_days):
    """n, win rate, average win / loss, payoff ratio (RR), expectancy and its standard error, total, and the
    totals of the first and second half of the replayed days, of trades entered at `entry_times` that made
    `net` each (points or rupees, after costs)."""
    net = np.asarray(net, dtype=float)
    nan = float("nan")
    out = {"n": len(net), "win": nan, "avg_win": nan, "avg_loss": nan, "rr": nan, "exp": nan, "se": nan,
           "total": 0.0, "half1": 0.0, "half2": 0.0}
    if not len(net):
        return out
    w, lo = net[net > 0], net[net <= 0]
    out["win"] = len(w) / float(len(net))
    out["avg_win"] = float(w.mean()) if len(w) else nan
    out["avg_loss"] = float(lo.mean()) if len(lo) else nan
    if len(w) and len(lo) and out["avg_loss"] < 0:
        out["rr"] = out["avg_win"] / -out["avg_loss"]
    out["exp"] = float(net.mean())
    out["se"] = float(net.std(ddof=1) / math.sqrt(len(net))) if len(net) > 1 else nan
    out["total"] = float(net.sum())
    split = replay_days[len(replay_days) // 2] if replay_days else None
    for ts, x in zip(entry_times, net):
        first_half = split is not None and int(vp_days([ts])[0]) < split
        out["half1" if first_half else "half2"] += float(x)
    return out


def replay_stats(trades, cost, replay_days):
    """pnl_stats of replayed trades in futures points, net of `cost` points a trade."""
    return pnl_stats([t.entry_ts for t in trades], [t.points - cost for t in trades], replay_days)


def replay_grid_rules(base):
    """`base` first, then variations that each change one setting of it (for the replay comparison)."""
    rules, seen = [base], {base.key()}

    def add(name, **kw):
        r = replace(base, name=name, **kw)
        if r.key() not in seen:
            seen.add(r.key())
            rules.append(r)

    for cdf, flow in ((0.80, 0.15), (0.90, 0.25)):
        add("VPIN pct>=%d flow>=%.2f" % (round(cdf * 100), flow), cdf_min=cdf, flow_min=flow)
    add("VWAP filter %s" % ("off" if base.vwap_filter else "on"), vwap_filter=not base.vwap_filter)
    if base.pause:
        add("no entry pause", pause=())
    else:
        add("entry pause 11:30-13:15", pause=(("11:30", "13:15"),))
    if base.target_atr > 0 or base.stop_atr > 0:
        for t in (1.0, 1.5, 2.0):
            add("target %.1f ATR" % t, target_atr=t)
        for s in (0.75, 1.0, 1.5):
            add("stop %s ATR" % ("%.2f" % s).rstrip("0").rstrip("."), stop_atr=s)
        for m in (0, 10, 20, 30):
            add("time stop %d min" % m if m else "no time stop", time_stop=m)
        add("no breakeven" if base.breakeven_atr > 0 else "breakeven at 1.0 ATR",
            breakeven_atr=0.0 if base.breakeven_atr > 0 else 1.0)
        add("S5 exits only (no target/stop/time)", target_atr=0.0, stop_atr=0.0, time_stop=0, breakeven_atr=0.0)
    else:
        add("scalp: target 1.0 / stop 1.0 ATR, 20 min", target_atr=1.0, stop_atr=1.0, time_stop=20)
        add("scalp: target 1.5 / stop 1.0 ATR, 20 min", target_atr=1.5, stop_atr=1.0, time_stop=20)
        add("scalp: target 2.0 / stop 1.0 ATR, 30 min", target_atr=2.0, stop_atr=1.0, time_stop=30)
    add("flow exit %s" % ("off" if base.flow_exit else "on"), flow_exit=not base.flow_exit)
    add("no OI filter" if base.oi_confirm else "OI must rise over 15 min", oi_confirm=not base.oi_confirm)
    if base.max_vwap_atr > 0:
        add("no stretch filter", max_vwap_atr=0.0)
    for x in (1.5, 3.0):
        add("at most %.1f ATR past VWAP" % x, max_vwap_atr=x)
    if base.max_cost_atr > 0:
        add("no cost filter", max_cost_atr=0.0)
    for x in (0.15, 0.25):
        add("costs at most %.2f ATR" % x, max_cost_atr=x)
    return rules


def vpin_replay(df, sessions, entry_start="09:30", entry_end="14:30", square_off="15:15", cooldown=1,
                max_entries=2, flow_exit=True, cdf_min=0.80, flow_min=0.15, horizons=(15, 30, 60), rule=None,
                atr_period=14, cost=0.0, **vpin_kw):
    """Replay S5 over the last `sessions` sessions of 1-minute futures bars (see replay_rule), with the
    given thresholds and flow exit, or with `rule`. Returns (trades, signals, replayed IST day numbers)."""
    rd = vpin_states(df, sessions, atr_period, **vpin_kw)
    if rule is None:
        rule = ReplayRule("S5", cdf_min, flow_min, flow_exit=flow_exit)
    return (replay_rule(rd, rule, entry_start, entry_end, square_off, cooldown, max_entries, cost),
            replay_signals(rd, rule, entry_start, entry_end, horizons, cost), rd.replay_days)


# --------------------------------------------------------------------------- #
# replayed trades on real option prices (VPIN_REPLAY_OPTIONS)
# --------------------------------------------------------------------------- #
@dataclass
class OptionFill:
    side: str                          # CE / PE
    expiry: object                     # date
    strike: float
    source: str                        # "expired" (expired-options data) or "listed" (intraday data by security id)
    entry: float                       # option prices, slippage included
    exit: float
    qty: int
    charges: float                     # Rs, round trip
    code: int = 1                      # rank of the expiry from the trade's day (1 = nearest)

    @property
    def gross(self):
        return (self.exit - self.entry) * self.qty

    @property
    def net(self):
        return self.gross - self.charges


def _op_bar(ser, m, exact=False, back=180):
    """Index of the bar of `ser` that starts at `m`, else (unless `exact`) of the last bar up to `back` seconds
    before it; -1 if there is none."""
    ts = ser["ts"]
    k = int(np.searchsorted(ts, int(m), side="right")) - 1
    if k < 0:
        return -1
    if int(ts[k]) == int(m):
        return k
    return -1 if exact or int(m) - int(ts[k]) > back else k


def implied_days(premium, spot, strike, iv_pct, call=True):
    """Days to expiry that make an option worth `premium` at this implied volatility (Bachelier, no rates). Used to
    check which expiry a series of the expired-options data really belongs to."""
    p, s0, k, iv = _vp_num(premium), _vp_num(spot), _vp_num(strike), _vp_num(iv_pct)
    sd_year = s0 * iv / 100.0
    x = (s0 - k) if call else (k - s0)
    if not (p > 0 and sd_year > 0 and math.isfinite(x)):
        return float("nan")
    if p <= max(x, 0.0):
        return 0.0

    def value(t):
        sd = sd_year * math.sqrt(t)
        d = x / sd
        return x * 0.5 * (1.0 + math.erf(d / _VP_SQRT2)) + sd * math.exp(-0.5 * d * d) / math.sqrt(2.0 * math.pi)

    lo, hi = 1e-8, 2.0
    if value(hi) < p:
        return float("nan")
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if value(mid) < p:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi) * 365.0


def expiry_code_verdict(checks, flag):
    """(median of implied minus assumed days to expiry, number of checks, ok) over OptionReplay.checks. ok is False
    when the premiums sit about an expiry away from the contracts assumed: Dhan's expiry codes are mapped wrongly."""
    gaps = []
    for c in checks:
        left = (epoch_from_ist(at(c[8], "15:30")) - c[3]) / 86400.0
        if math.isfinite(c[9]):
            gaps.append(c[9] - left)
    if not gaps:
        return float("nan"), 0, True
    med = float(np.median(gaps))
    return med, len(gaps), abs(med) <= (3.5 if flag == "WEEK" else 10.0)


class OptionReplay:
    """Prices replayed futures trades on the option the strategy would have bought, from Dhan's 1-minute option
    bars, so the replay shows rupees after time decay, the option's real delta, spread and charges.

    Contract: the nearest expiry at least `min_days` calendar days after the trade's day (1 = never the one that
    expires that day, as live), strike = ATM at the entry (closest to the index; ties: the lower strike) moved
    `offset` strikes in the money (CE lower, PE higher). An expired contract comes from the expired-options
    (rolling) data, whose series are relative to each minute's ATM ("ATM", "ATM+1", ...): the strike is followed
    across those labels, and which way "+1" points is learnt from the data. A contract still listed comes from
    the intraday data of its security id.

    Prices: entry = the option's close in the 1-minute bar whose futures close was the entry; exit = the option's
    close, open, or (for a target / stop level inside a bar) the same fraction of its range as the level was of
    the futures bar's range. `slip_pct` % of the premium per side (at least 2 ticks) is added against the trade;
    `charges(buy_value, sell_value)` gives the round-trip charges in rupees.

    Fetchers, each returning (series or None, short reason): rolling(day, flag, code, label, side),
    listed(expiry, strike, side) and index(); strikes(expiry, side) lists the listed strikes. A series is a dict
    of numpy arrays: ts (bar start, epoch seconds, ascending), open, high, low, close, strike."""

    def __init__(self, rd, expiries, flag, step, today, qty, rolling, listed, index, strikes, charges, slip_pct=0.2,
                 tick=0.05, max_calls=1500, progress=None):
        self.rd = rd
        self.expiries = sorted(expiries)
        self.flag = flag
        self.step = float(step)
        self.today = today
        self.qty = int(qty)
        self.fetch_rolling, self.fetch_listed, self.fetch_index = rolling, listed, index
        self.strikes = strikes
        self.charges = charges
        self.slip_pct = float(slip_pct)
        self.tick = float(tick)
        self.max_calls = int(max_calls)
        self.progress = progress
        self.calls = 0
        self.sign = {"CE": 0, "PE": 0}       # +1: "ATM+1" is the next higher strike, -1: the next lower, 0: not known
        self.checks = []                     # (day, code, side, bar, strike, premium, iv, spot, expiry, implied days)
        self._cache = {}

    # ------------------------------------------------------------ data
    def _fetch(self, key, fn, *args):
        if key in self._cache:
            return self._cache[key]
        if self.calls >= self.max_calls:
            return None, "option-data call limit reached"
        self.calls += 1
        try:
            ser, why = fn(*args)
        except Exception as e:  # a fetcher bug or a malformed answer must not end the replay
            ser, why = None, "error %s" % type(e).__name__
        if ser is not None and not len(ser.get("ts", ())):
            ser, why = None, "no bars"
        self._cache[key] = (ser, why if ser is None else "")
        if self.progress is not None and self.calls % 50 == 0:
            self.progress(self.calls)
        return self._cache[key]

    def _rolling(self, day, code, label, side):
        ser, why = self._fetch(("roll", day, code, label, side), self.fetch_rolling, day, self.flag, code, label, side)
        if ser is not None and label == "ATM" and ("chk", day, code, side) not in self._cache:
            self._cache[("chk", day, code, side)] = True
            self._check(ser, day, code, side)
        return ser, why

    def _check(self, ser, day, code, side):
        """Record, for a few series (expiry days first), the expiry their prices imply next to the one assumed."""
        exp_day = day in self.expiries
        if len(self.checks) >= 6 or (not exp_day and len(self.checks) >= 3):
            return
        upcoming = [e for e in self.expiries if e >= day]
        if len(upcoming) < code or "iv" not in ser or "spot" not in ser:
            return
        for k in range(len(ser["ts"])):
            if vp_hhmm(ser["ts"][k]) < "09:30":
                continue
            days = implied_days(ser["close"][k], ser["spot"][k], ser["strike"][k], ser["iv"][k], side == "CE")
            if math.isfinite(days):
                self.checks.append((day, code, side, int(ser["ts"][k]), float(ser["strike"][k]),
                                    float(ser["close"][k]), float(ser["iv"][k]), float(ser["spot"][k]),
                                    upcoming[code - 1], days))
                return

    def _rolling_bar(self, day, code, side, strike, m, exact):
        """(series, index, reason) of strike `strike` at minute `m` in the expired-options data."""
        atm, why = self._rolling(day, code, "ATM", side)
        if atm is None:
            return None, -1, why
        ka = _op_bar(atm, m)
        if ka < 0:
            return None, -1, "no option bar"
        ref = float(atm["strike"][ka])
        if abs(ref - strike) < 1e-6:
            k = _op_bar(atm, m, exact)
            return (atm, k, "") if k >= 0 else (None, -1, "no option bar")
        j = int(round((strike - ref) / self.step)) if self.step > 0 else 0
        if j == 0 or abs(j) > (10 if code == 1 else 3):
            return None, -1, "strike outside the data's ATM range"
        for s in ([self.sign[side]] if self.sign[side] else [1, -1]):
            ser, why = self._rolling(day, code, "ATM%+d" % (j * s), side)
            if ser is None:
                continue
            k = _op_bar(ser, m, exact)
            if k >= 0 and abs(float(ser["strike"][k]) - strike) < 1e-6:
                self.sign[side] = s
                return ser, k, ""
        return None, -1, why if ser is None else "strike not found in the data"

    def _listed_bar(self, expiry, side, strike, m, exact):
        ser, why = self._fetch(("list", expiry, strike, side), self.fetch_listed, expiry, strike, side)
        if ser is None:
            return None, -1, why
        k = _op_bar(ser, m, exact)
        return (ser, k, "") if k >= 0 else (None, -1, "no option bar")

    def spot(self, m):
        ser, _ = self._fetch(("index",), self.fetch_index)
        if ser is None:
            return float("nan")
        k = _op_bar(ser, m)
        return float(ser["close"][k]) if k >= 0 else float("nan")

    # ----------------------------------------------------------- pricing
    def contract(self, day, side, offset=0, min_days=1, m0=None):
        """(expiry, code, strike or None, source, reason) of the option bought on `day` (strike: listed ones only)."""
        exp, code = expiry_for(self.expiries, day, min_days)
        if exp is None:
            return None, 0, None, "", "no expiry far enough"
        if exp < self.today:
            return exp, code, None, "expired", "" if code <= 3 else "expiry beyond the data's far one"
        ks = self.strikes(exp, side) or []
        if not ks:
            return exp, code, None, "listed", "contract not in the instrument master"
        spot = self.spot(m0)
        if not spot > 0:
            return exp, code, None, "listed", "no index price"
        i = min(range(len(ks)), key=lambda n: (abs(ks[n] - spot), ks[n]))
        far = abs(ks[i] - spot) > max(self.step, 1e-9) + 1e-9         # the listed strikes do not reach the index
        i += -int(offset) if side == "CE" else int(offset)
        if far or not 0 <= i < len(ks):
            return exp, code, None, "listed", "strike outside the listed range"
        return exp, code, float(ks[i]), "listed", ""

    def price(self, trade, offset=0, min_days=1):
        """(OptionFill or None, reason) for one replayed trade."""
        side = "CE" if trade.direction > 0 else "PE"
        day = ist_from_epoch(trade.entry_ts).date()
        m0 = int(trade.entry_bar) if trade.entry_bar else int(trade.entry_ts) - _VP_BAR
        exp, code, strike, source, why = self.contract(day, side, offset, min_days, m0)
        if why:
            return None, why
        if source == "expired":
            atm, why = self._rolling(day, code, "ATM", side)
            if atm is None:
                return None, why
            k = _op_bar(atm, m0)
            if k < 0:
                return None, "no option bar"
            strike = float(atm["strike"][k]) + (-int(offset) if side == "CE" else int(offset)) * self.step

            def bar(m, exact):
                return self._rolling_bar(day, code, side, strike, m, exact)
        else:
            def bar(m, exact):
                return self._listed_bar(exp, side, strike, m, exact)
        ser, k, why = bar(m0, False)
        if ser is None:
            return None, why
        raw_in = float(ser["close"][k])
        raw_out, why = self._exit_price(trade, bar)
        if not (raw_in > 0 and raw_out > 0):
            return None, why or "no option price"
        entry = raw_in + max(2 * self.tick, raw_in * self.slip_pct / 100.0)
        out = max(self.tick, raw_out - max(2 * self.tick, raw_out * self.slip_pct / 100.0))
        return OptionFill(side, exp, strike, source, entry, out, self.qty,
                          float(self.charges(entry * self.qty, out * self.qty)), code), ""

    def _exit_price(self, trade, bar):
        m = int(trade.exit_bar) if trade.exit_bar else int(trade.exit_ts) - _VP_BAR
        if trade.exit_at in ("open", "level"):
            ser, k, _ = bar(m, True)
            if ser is not None:
                o, h, lo = float(ser["open"][k]), float(ser["high"][k]), float(ser["low"][k])
                if trade.exit_at == "open":
                    return o, ""
                i = int(np.searchsorted(self.rd.starts, m, side="left"))
                if i < len(self.rd.starts) and int(self.rd.starts[i]) == m:
                    fh, fl = float(self.rd.highs[i]), float(self.rd.lows[i])
                    f = 0.5 if fh <= fl else min(1.0, max(0.0, (float(trade.exit) - fl) / (fh - fl)))
                    return lo + (f if trade.direction > 0 else 1.0 - f) * (h - lo), ""
        ser, k, why = bar(m, False)
        if ser is None:
            return float("nan"), why
        return float(ser["close"][k]), ""

    def price_all(self, trades, offset=0, min_days=1):
        """[(OptionFill or None, reason)] for `trades`."""
        return [self.price(t, offset, min_days) for t in trades]


def option_stats(trades, fills, replay_days):
    """pnl_stats in rupees of the trades that could be priced on the option."""
    got = [(t, f) for t, (f, _) in zip(trades, fills) if f is not None]
    return pnl_stats([t.entry_ts for t, _ in got], [f.net for _, f in got], replay_days)


def option_reasons(fills):
    """{reason: count} of the trades that could not be priced."""
    out = {}
    for f, why in fills:
        if f is None:
            out[why or "unknown"] = out.get(why or "unknown", 0) + 1
    return out
