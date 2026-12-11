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

    @property
    def scalp(self):
        return self.target_atr > 0 or self.stop_atr > 0 or self.time_stop > 0 or self.breakeven_atr > 0

    @property
    def needs_atr(self):
        return self.target_atr > 0 or self.stop_atr > 0 or self.breakeven_atr > 0

    def key(self):
        return (self.cdf_min, self.flow_min, self.vwap_filter, tuple(self.pause), self.target_atr, self.stop_atr,
                self.time_stop, self.breakeven_atr, self.flow_exit)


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
    ok = np.isfinite(opens) & np.isfinite(closes)
    starts, opens, closes, highs, lows, vols = starts[ok], opens[ok], closes[ok], highs[ok], lows[ok], vols[ok]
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
            out.append(ReplayState(int(b), float(closes[j]), r, vw, float(c_atr[ci]) if ci >= 0 else float("nan")))
            b += 300
        rd.states[d] = out
    return rd


def _vp_signal(st, rule):
    """S5 at a replay boundary, with the rule's thresholds and VWAP filter."""
    s = s5_vpin(st.r, rule.cdf_min, rule.flow_min)
    return s5_vwap_filter(s, st.px, st.vwap) if rule.vwap_filter else s


def _vp_minute_exit(rd, plan, i):
    """Run 1-minute bar i through a scalp plan: (exit price, exit time, reason) or None.

    Inside a bar the price is taken to go open -> adverse extreme -> favourable extreme -> close, so a
    bar that touches both the stop and the target counts as a stop. A bar that opens beyond the stop
    exits at its open; a target fills at the target price; the time stop at the close of the bar that
    ends at the deadline."""
    st = int(rd.starts[i])
    o, h, lo, c = float(rd.opens[i]), float(rd.highs[i]), float(rd.lows[i]), float(rd.closes[i])
    worst, best = (lo, h) if plan.direction > 0 else (h, lo)
    for k, (px, t) in enumerate(((o, st), (worst, st + 20), (best, st + 40), (c, st + 59))):
        kind, level = scalp_exit(plan, px, t)
        if kind == "stop":
            return (px if k == 0 else level), t + 1, "breakeven stop" if plan.be_done else "stop"
        if kind == "target":
            return level, t + 1, "target"
        if kind == "time":                         # bars missing past the deadline: first price after it
            return px, t + 1, "time stop"
    if plan.deadline and st + _VP_BAR >= plan.deadline:
        return c, st + _VP_BAR + 1, "time stop"
    return None


def _vp_scan(rd, pos, i, hi, upto):
    """Feed the open position's 1-minute bars that ended by `upto` through its plan; next bar index."""
    while i < hi and int(rd.starts[i]) + _VP_BAR <= upto:
        hit = _vp_minute_exit(rd, pos.plan, i)
        i += 1
        if hit is not None:
            pos.exit, pos.exit_ts, pos.reason = hit
            break
    return i


def replay_rule(rd, rule, entry_start="09:30", entry_end="14:30", square_off="15:15", cooldown=1, max_entries=2):
    """Trades of one rule over the replayed days, the way the strategy trades it: one position at a time,
    `max_entries` a day, `cooldown` full candles after an exit. An entry at a 5-minute boundary fills at
    that boundary's futures price. Scalp exits are checked on every 1-minute bar; the flow exit and the
    square-off at the 5-minute boundaries. Futures points only (the option's own stop is not simulated)."""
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
                    pos.exit_ts, pos.exit, pos.reason = b, st.px, why
                    trades.append(pos)
                    pos, last_exit = None, b + 1          # the live exit lands just after the boundary
            if pos is not None or not entry_start <= hhmm <= entry_end or entries >= int(max_entries):
                continue
            s = _vp_signal(st, rule)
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
            pos = ReplayTrade(s.direction, b, st.px, plan=plan)
            entries += 1
            i = int(np.searchsorted(rd.starts, b, side="left"))
        if pos is not None:
            last_end = int(rd.starts[hi - 1]) + _VP_BAR
            if pos.plan is not None:
                _vp_scan(rd, pos, i, hi, last_end)
            if not pos.exit_ts:
                pos.exit_ts, pos.exit, pos.reason = last_end, float(rd.closes[hi - 1]), "end of data"
            trades.append(pos)
    return trades


def replay_signals(rd, rule, entry_start="09:30", entry_end="14:30", horizons=(15, 30, 60)):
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
            s = _vp_signal(st, rule)
            if s.direction == 0:
                continue
            moves = {}
            for h in horizons:
                t = st.ts + 60 * int(h)
                j = int(np.searchsorted(ends_d, t, side="right")) - 1 if t <= int(ends_d[-1]) else -1
                moves[int(h)] = s.direction * (float(rd.closes[lo + j]) - st.px) if j >= 0 else float("nan")
            out.append((st.ts, s.direction, st.r.cdf, st.r.flow, moves))
    return out


def replay_stats(trades, cost, replay_days):
    """Net of `cost` points a trade: n, win rate, average win / loss, payoff ratio (RR), expectancy and its
    standard error, total, and the totals of the first and second half of the replayed days."""
    net = np.array([t.points - cost for t in trades], dtype=float)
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
    for t, x in zip(trades, net):
        first_half = split is not None and int(vp_days([t.entry_ts])[0]) < split
        out["half1" if first_half else "half2"] += float(x)
    return out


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
    return rules


def vpin_replay(df, sessions, entry_start="09:30", entry_end="14:30", square_off="15:15", cooldown=1,
                max_entries=2, flow_exit=True, cdf_min=0.80, flow_min=0.15, horizons=(15, 30, 60), rule=None,
                atr_period=14, **vpin_kw):
    """Replay S5 over the last `sessions` sessions of 1-minute futures bars (see replay_rule), with the
    given thresholds and flow exit, or with `rule`. Returns (trades, signals, replayed IST day numbers)."""
    rd = vpin_states(df, sessions, atr_period, **vpin_kw)
    if rule is None:
        rule = ReplayRule("S5", cdf_min, flow_min, flow_exit=flow_exit)
    return (replay_rule(rd, rule, entry_start, entry_end, square_off, cooldown, max_entries),
            replay_signals(rd, rule, entry_start, entry_end, horizons), rd.replay_days)
