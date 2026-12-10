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
from dataclasses import dataclass

import numpy as np
import pandas as pd

from signals import Signal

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

    @property
    def points(self):
        return self.direction * (self.exit - self.entry)


def vp_hhmm(ts):
    """IST HH:MM of an epoch."""
    t = (int(ts) + _VP_IST) % 86400
    return "%02d:%02d" % (t // 3600, t // 60 % 60)


def vpin_replay(df, sessions, entry_start="09:30", entry_end="14:30", square_off="15:15", cooldown=1,
                max_entries=2, flow_exit=True, cdf_min=0.80, flow_min=0.15, horizons=(15, 30, 60), **vpin_kw):
    """Replay S5 over the last `sessions` sessions of 1-minute futures bars, the way the strategy trades it.

    At each 5-minute boundary VPIN is computed from the bars closed by then (no look-ahead). With no
    position, a signal inside the entry window enters at that boundary's futures price (one position at
    a time, `max_entries` a day, `cooldown` full candles after an exit). A position exits when the net
    flow turns against it (`flow_exit`), at `square_off`, or at the end of the day's data. Futures points
    only: the option's stop, breakeven and trailing are not simulated.

    Returns (trades, signals, days): ReplayTrade list; one (ts, direction, cdf, flow, moves) per S5 signal
    inside the entry window, `moves` = {minutes: futures change over that many minutes in the signal's
    direction, NaN past the day's data}; and the replayed IST day numbers."""
    trades, signals = [], []
    if df is None or len(df) == 0:
        return trades, signals, []
    starts = df.index.to_numpy(dtype=np.int64)
    closes = df["close"].to_numpy(dtype=float)
    ends = starts + _VP_BAR
    days = vp_days(starts)
    replay_days = [int(d) for d in np.unique(days)][-int(sessions):]

    def price_at(t, day):
        """Close of the day's last bar that ended by t (None if none)."""
        i = int(np.searchsorted(ends, t, side="right")) - 1
        if i < 0 or int(days[i]) != day:
            return None
        return float(closes[i])

    for day in replay_days:
        idx = np.nonzero(days == day)[0]
        first, last_end = int(starts[idx[0]]), int(ends[idx[-1]])
        b = (first // 300 + 1) * 300
        pos, entries, last_exit = None, 0, None
        while b <= last_end:
            px = price_at(b, day)
            hhmm = vp_hhmm(b)
            if px is None:
                b += 300
                continue
            r = compute_vpin(df, b, **vpin_kw)
            if pos is not None:
                if hhmm >= square_off:
                    why = "square-off"
                elif flow_exit and vpin_flow_against(r, pos.direction, flow_min):
                    why = "flow exit %+.2f" % r.flow
                else:
                    why = ""
                if why:
                    pos.exit_ts, pos.exit, pos.reason = b, px, why
                    trades.append(pos)
                    pos, last_exit = None, b + 1          # the live exit lands just after the boundary
            s = s5_vpin(r, cdf_min, flow_min)
            if s.direction != 0 and entry_start <= hhmm <= entry_end:
                moves = {}
                for h in horizons:
                    t = b + 60 * int(h)
                    p = price_at(t, day) if t <= last_end else None
                    moves[int(h)] = s.direction * (p - px) if p is not None else float("nan")
                signals.append((b, s.direction, r.cdf, r.flow, moves))
                if pos is None and entries < int(max_entries):
                    ok = True
                    if last_exit is not None:
                        first_ok = (math.ceil(last_exit / 300.0 - 1e-9) + max(1, int(cooldown)) - 1) * 300
                        ok = b - 300 >= first_ok
                    if ok:
                        pos = ReplayTrade(s.direction, b, px)
                        entries += 1
            b += 300
        if pos is not None:
            pos.exit_ts, pos.exit, pos.reason = last_end, float(closes[idx[-1]]), "end of data"
            trades.append(pos)
    return trades, signals, replay_days
