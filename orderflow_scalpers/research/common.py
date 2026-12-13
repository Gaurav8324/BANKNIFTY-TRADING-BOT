"""
research/common.py - shared pieces of the offline backtests (not uploaded to Dhan Cloud).

Data: 1-minute bars as .npz files (arrays day YYYYMMDD, minute = start minute of the day, o, h, l, c, v, oi),
built by research/build_datasets.py from a public archive of NSE / MCX 1-minute data. Each backtest runs the
strategy's own order-flow engine (ofcore.FlowEngine / find_setups / ExitPlan) over those bars, so the
backtest and the live strategy share every rule.

Fills: a signal on a candle that closes at T enters at the open of the 1-minute bar starting at T (the next
price after the decision), plus slippage. Exits walk the following 1-minute bars with ExitPlan (stop before
target when one bar touches both).
"""

import math
import os
import pickle
import sys
from collections import defaultdict

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from ofcore import FlowEngine  # noqa: E402

DATA = os.environ.get("OF_DATA", "")
CACHE = os.environ.get("OF_CACHE", "")


def load(path):
    z = np.load(path)
    return {k: z[k] for k in z.files}


class Bars:
    """1-minute bars of one instrument with fast (day, minute) -> row lookup."""

    def __init__(self, d, name=""):
        self.name = name
        self.day = d["day"]
        self.minute = d["minute"]
        self.o, self.h, self.l, self.c, self.v, self.oi = d["o"], d["h"], d["l"], d["c"], d["v"], d["oi"]
        self.days = np.unique(self.day)
        starts = np.searchsorted(self.day, self.days, side="left")
        ends = np.searchsorted(self.day, self.days, side="right")
        self.span = {int(dd): (int(s), int(e)) for dd, s, e in zip(self.days, starts, ends)}

    def __len__(self):
        return len(self.day)

    def row(self, day, minute):
        s, e = self.span.get(int(day), (0, 0))
        if s == e:
            return None
        i = s + int(np.searchsorted(self.minute[s:e], minute, side="left"))
        return i if i < e else None

    def row_at_or_before(self, day, minute):
        s, e = self.span.get(int(day), (0, 0))
        if s == e:
            return None
        i = s + int(np.searchsorted(self.minute[s:e], minute, side="right")) - 1
        return i if i >= s else None

    def price_at(self, day, minute):
        """Close of the last bar starting at or before `minute` (None if none that day)."""
        i = self.row_at_or_before(day, minute)
        return None if i is None else float(self.c[i])

    def open_at(self, day, minute):
        """Open of the first bar starting at or after `minute`."""
        i = self.row(day, minute)
        return None if i is None else float(self.o[i])


def run_engine(bars, candle_minutes, session_start, bin_size=None, tick=0.05, day_from=None, day_to=None,
               minute_from=None, minute_to=None):
    """All candles of `bars` (list of ofcore.Candle), in time order."""
    eng = FlowEngine(candle_minutes=candle_minutes, session_start=session_start, bin_size=bin_size, tick=tick)
    out = []
    d, m = bars.day, bars.minute
    o, h, l, c, v, oi = bars.o, bars.h, bars.l, bars.c, bars.v, bars.oi
    for i in range(len(d)):
        dd = int(d[i])
        if day_from and dd < day_from:
            continue
        if day_to and dd > day_to:
            break
        mm = int(m[i])
        if minute_from is not None and mm < minute_from:
            continue
        if minute_to is not None and mm >= minute_to:
            continue
        for k in eng.add_bar(dd, mm, float(o[i]), float(h[i]), float(l[i]), float(c[i]), float(v[i]), float(oi[i])):
            out.append(k)
    return out


def cached_candles(key, fn):
    if CACHE:
        path = os.path.join(CACHE, key + ".pkl")
        if os.path.exists(path):
            with open(path, "rb") as f:
                return pickle.load(f)
    res = fn()
    if CACHE:
        os.makedirs(CACHE, exist_ok=True)
        with open(os.path.join(CACHE, key + ".pkl"), "wb") as f:
            pickle.dump(res, f, protocol=pickle.HIGHEST_PROTOCOL)
    return res


# --------------------------------------------------------------------------- #
# metrics
# --------------------------------------------------------------------------- #
def stats(trades, key="net"):
    """Summary of a list of trade dicts with a rupee (or point) field `key` and a 'day' field."""
    n = len(trades)
    if n == 0:
        return {"trades": 0}
    x = np.array([t[key] for t in trades], dtype=float)
    wins = x[x > 0]
    losses = x[x <= 0]
    by_day = defaultdict(float)
    for t in trades:
        by_day[t["day"]] += t[key]
    daily = np.array(list(by_day.values()))
    eq = np.cumsum(x)
    peak = np.maximum.accumulate(np.concatenate([[0.0], eq]))[1:]
    dd = float(np.max(peak - eq)) if n else 0.0
    pf = float(wins.sum() / -losses.sum()) if losses.sum() < 0 else float("inf")
    return {
        "trades": n,
        "win%": 100.0 * len(wins) / n,
        "avg_win": float(wins.mean()) if len(wins) else 0.0,
        "avg_loss": float(losses.mean()) if len(losses) else 0.0,
        "payoff": (float(wins.mean()) / -float(losses.mean())) if len(wins) and len(losses) and losses.mean() < 0 else float("nan"),
        "pf": pf,
        "net": float(x.sum()),
        "per_trade": float(x.mean()),
        "se": float(x.std(ddof=1) / math.sqrt(n)) if n > 1 else float("nan"),
        "max_dd": dd,
        "days_traded": len(daily),
        "win_days%": 100.0 * float((daily > 0).mean()) if len(daily) else 0.0,
        "sharpe_d": float(daily.mean() / daily.std(ddof=1) * math.sqrt(252)) if len(daily) > 1 and daily.std(ddof=1) > 0 else float("nan"),
    }


def fmt_stats(s, unit="Rs"):
    if not s.get("trades"):
        return "no trades"
    return ("%4d trades | win %5.1f%% | avg win %+8.1f avg loss %+8.1f payoff %.2f | PF %.2f | net %s %+10.0f "
            "(%+.1f/trade, SE %.1f) | max DD %.0f | win days %.0f%% | Sharpe(d) %.2f"
            % (s["trades"], s["win%"], s["avg_win"], s["avg_loss"], s["payoff"], s["pf"], unit, s["net"],
               s["per_trade"], s["se"], s["max_dd"], s["win_days%"], s["sharpe_d"]))


def by_year(trades, key="net"):
    out = defaultdict(list)
    for t in trades:
        out[t["day"] // 10000].append(t)
    return {y: stats(v, key) for y, v in sorted(out.items())}
