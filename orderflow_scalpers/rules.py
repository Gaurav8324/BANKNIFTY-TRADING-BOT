"""
rules.py - the trading decisions of the three strategies as pure functions (no network, no orders, no clock).

The live strategies, their replay mode (REPLAY_DAYS) and the offline backtest (research/final_bt.py) all call
these functions, so all three take the same decisions from the same numbers.

  index options   momentum on 5-minute order-flow candles of the index FUTURE, confirmed by the other index;
                  the option is SOLD (default) or BOUGHT, exits on the option premium.
  crude options   the same momentum setup on CRUDEOIL futures candles, CRUDEOILM option bought (or sold).
  stocks          a cross-sectional order-flow score of every stock at a checkpoint; bullish / bearish top 5;
                  one stock a side; stop in daily ATR; held to the square-off.
"""

import math

import numpy as np

from ofcore import DEFAULT_SETUP, best_signal, find_setups


def tick_round(price, tick, mode="nearest"):
    if tick <= 0:
        return round(price, 2)
    q = price / tick
    if mode == "up":
        n = math.ceil(q - 1e-9)
    elif mode == "down":
        n = math.floor(q + 1e-9)
    else:
        n = round(q)
    return round(n * tick, 2)


# --------------------------------------------------------------------------- #
# momentum setup (index futures and crude futures)
# --------------------------------------------------------------------------- #
def momentum_setup(z_min, z_max, slope_min, cvd_min, or_break, delta_min, slope_candles=6, stop_mode="vwap",
                   stop_buf_atr=0.1, stop_min_atr=0.8, stop_max_atr=2.5, rr=1.0):
    """ofcore.find_setups parameters of the momentum setup alone: the session trends away from its VWAP (close
    z_min..z_max sd beyond it, the VWAP itself moved slope_min ATR in slope_candles candles, the opening range is
    broken) and the order flow is behind it (session CVD at least cvd_min of the session volume, the candle's own
    delta at least delta_min of its volume)."""
    p = dict(DEFAULT_SETUP)
    p.update({"responsive": False, "initiative": False, "momentum": True, "m_z_min": float(z_min),
              "m_z_max": float(z_max), "m_slope_candles": int(slope_candles), "m_slope_min": float(slope_min),
              "m_cvd_min": float(cvd_min), "m_or_break": bool(or_break), "m_delta_min": float(delta_min),
              "m_pullback": "none", "m_stop": stop_mode, "m_rr": float(rr), "stop_buf_atr": float(stop_buf_atr),
              "stop_min_atr": float(stop_min_atr), "stop_max_atr": float(stop_max_atr)})
    return p


def candle_flow(hist):
    """(z, cvd share) of the last candle of `hist`: its close in VWAP standard deviations and the session's
    cumulative delta as a share of the session's volume. None without a usable candle."""
    if not hist:
        return None
    k = hist[-1]
    if k.vwap is None:
        return None
    sv = sum(x.v for x in hist if x.day == k.day)
    z = (k.c - k.vwap) / k.sd if k.sd else 0.0
    return z, (k.cvd / sv if sv > 0 else 0.0)


def flow_signal(hist, p):
    """(Signal or None, reason) of the momentum setup on the last candle of `hist`."""
    sigs = find_setups(hist, p)
    if not sigs:
        return None, "no setup"
    return best_signal(sigs), ""


def confirm_ok(side, other, z_min=0.0, cvd_min=0.0):
    """The other index agrees: its close is on the same side of its VWAP and its session delta points the same
    way (at least z_min sd / cvd_min of its volume)."""
    if other is None:
        return False
    z, cv = other
    sg = 1.0 if side == "LONG" else -1.0
    return sg * z >= z_min and sg * cv >= cvd_min


def option_right(side, mode):
    """Option traded for a LONG / SHORT view: buying CE / PE, or selling PE / CE."""
    if str(mode).upper() == "SELL":
        return "PE" if side == "LONG" else "CE"
    return "CE" if side == "LONG" else "PE"


def in_windows(minute, windows):
    return any(a <= minute < b for a, b in windows)


def parse_windows(text):
    """'19:45-21:30, 12:00-12:30' -> [(1185, 1290), (720, 750)] (minutes of the day). ValueError on bad text."""
    out = []
    for part in str(text or "").replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        a, sep, b = part.partition("-")
        try:
            ha, ma = a.strip().split(":")
            hb, mb = b.strip().split(":")
            x, y = int(ha) * 60 + int(ma), int(hb) * 60 + int(mb)
        except ValueError:
            raise ValueError("bad time window %r (want HH:MM-HH:MM)" % part)
        if not sep or not (0 <= x < y <= 24 * 60):
            raise ValueError("bad time window %r (want HH:MM-HH:MM, start before end)" % part)
        out.append((x, y))
    return out


# --------------------------------------------------------------------------- #
# option premium exits
# --------------------------------------------------------------------------- #
def trade_budget(day_budget, per_trade):
    """Loss budget of one trade: the day's remaining budget, capped at per_trade rupees when that is > 0."""
    day_budget = max(0.0, float(day_budget))
    per_trade = float(per_trade or 0)
    return min(day_budget, per_trade) if per_trade > 0 else day_budget


def premium_plan(fill, short, target_pct, stop_pct, min_stop_pct, budget, units, est_charges, tick,
                 budget_label="daily budget"):
    """(stop, target, note) of an option position entered at `fill`, or (None, None, reason) when the remaining
    daily loss budget only allows a stop tighter than min_stop_pct of the premium.

    Long (bought) option: stop below the fill, target above. Short (sold) option: stop above, target below.
    The stop distance is stop_pct of the premium, cut to what the budget allows:
    (budget - estimated round-trip charges) / units."""
    dist = fill * stop_pct
    note = "%.0f%% of premium" % (100.0 * stop_pct)
    if budget is not None and units > 0:
        room = (float(budget) - float(est_charges)) / float(units)
        if room < dist:
            dist, note = room, "%s Rs %.0f" % (budget_label, budget)
    if dist <= 0 or dist < fill * min_stop_pct - 1e-9:
        return None, None, ("stop %.2f (%.1f%% of premium) would be tighter than %.0f%% (budget Rs %.0f)"
                            % (max(dist, 0.0), 100.0 * max(dist, 0.0) / fill if fill else 0.0,
                               100.0 * min_stop_pct, budget or 0.0))
    if short:
        stop = tick_round(fill + dist, tick, "down")
        target = tick_round(fill * (1.0 - target_pct), tick, "nearest")
    else:
        stop = tick_round(fill - dist, tick, "up")
        target = tick_round(fill * (1.0 + target_pct), tick, "nearest")
    if stop <= tick or (not short and stop >= fill) or (short and stop <= fill):
        return None, None, "stop price invalid (%.2f)" % stop
    return stop, max(tick, target), "stop %.2f (%s), target %.2f" % (stop, note, target)


def premium_bar_exit(o, h, l, short, stop, target):
    """('stop' | 'target', price) when a 1-minute option bar ends the trade, else None. A gap through a level at
    the open fills at the open; inside the bar the stop is checked before the target (conservative)."""
    if short:
        if o >= stop:
            return "stop", o
        if o <= target:
            return "target", o
        if h >= stop:
            return "stop", stop
        if l <= target:
            return "target", target
    else:
        if o <= stop:
            return "stop", o
        if o >= target:
            return "target", o
        if l <= stop:
            return "stop", stop
        if h >= target:
            return "target", target
    return None


def slip_price(price, pct, floor, against_buy):
    """Price after slippage: higher for a buy, lower for a sell."""
    s = max(float(floor), float(price) * float(pct))
    return price + s if against_buy else max(0.05, price - s)


# --------------------------------------------------------------------------- #
# stocks: cross-sectional order-flow score
# --------------------------------------------------------------------------- #
STOCK_FEATS = ["ret_pc", "rs_pc", "ret_open", "z_vwap", "vwap_atr", "cvd_share", "cvd30", "rvol", "or_pos",
               "rng_pos", "slope30", "turnover", "atr_pct", "close"]


def bvc_delta(o, c, v, sigma):
    """Bulk-volume-classified delta of 1-minute bars (numpy arrays of one session): buy share N(dP / sigma)."""
    dc = np.diff(np.concatenate([[o[0]], c]))
    if sigma and sigma > 0:
        erf = np.vectorize(math.erf)
        return v * (2.0 * (0.5 * (1.0 + erf(dc / (sigma * math.sqrt(2.0))))) - 1.0)
    return np.zeros_like(v)


def stock_features(minute, o, h, l, c, v, cp, prev_close, atr, sigma, nifty_ret=float("nan"), cum_hist=None,
                   session_start=555, or_minutes=15):
    """The features of one stock at checkpoint `cp` (minute of the day the checkpoint bar ENDS, e.g. 690 = 11:30:
    bars up to the one ending at 11:30) from its session's 1-minute bars (numpy arrays, minute = bar start).
    None when the data is not sufficient. cum_hist: cumulative volumes at this checkpoint on earlier days."""
    if prev_close is None or atr is None or not sigma or len(c) == 0:
        return None
    ends = minute + 1
    idx = int(np.searchsorted(ends, cp, side="right")) - 1
    if idx < 0:
        return None
    delta = bvc_delta(o, c, v, sigma)
    tp = (h + l + c) / 3.0
    cv = np.cumsum(v)
    cpv = np.cumsum(tp * v)
    cp2v = np.cumsum(tp * tp * v)
    vw = cpv[idx] / cv[idx] if cv[idx] > 0 else tp[idx]
    var = max(0.0, cp2v[idx] / cv[idx] - vw * vw) if cv[idx] > 0 else 0.0
    sd = math.sqrt(var)
    cdel = np.cumsum(delta)
    orm = ends <= session_start + or_minutes
    orh, orl = (h[orm].max(), l[orm].min()) if orm.any() else (h[0], l[0])
    j30 = int(np.searchsorted(ends, cp - 30, side="right")) - 1
    vw30 = (cpv[j30] / cv[j30] if cv[j30] > 0 else tp[j30]) if j30 >= 0 else (tp[0])
    cl = float(c[idx])
    hist = [x for x in (cum_hist or [])[-10:] if x]
    rvol = float(cv[idx] / np.mean(hist)) if len(hist) >= 3 else float("nan")
    vol30 = cv[idx] - (cv[j30] if j30 >= 0 else 0.0)
    hh, ll = float(h[:idx + 1].max()), float(l[:idx + 1].min())
    ret_pc = cl / prev_close - 1.0
    return {"ret_pc": ret_pc, "rs_pc": ret_pc - nifty_ret if math.isfinite(nifty_ret) else float("nan"),
            "ret_open": cl / float(o[0]) - 1.0, "z_vwap": (cl - vw) / sd if sd > 0 else 0.0,
            "vwap_atr": (cl - vw) / atr, "cvd_share": float(cdel[idx] / cv[idx]) if cv[idx] > 0 else 0.0,
            "cvd30": float((cdel[idx] - (cdel[j30] if j30 >= 0 else 0.0)) / vol30) if vol30 > 0 else 0.0,
            "rvol": rvol, "or_pos": 1.0 if cl > orh else (-1.0 if cl < orl else 0.0),
            "rng_pos": (cl - ll) / (hh - ll) if hh > ll else 0.5, "slope30": (vw - vw30) / atr,
            "turnover": float(cpv[idx]), "atr_pct": atr / cl, "close": cl, "vwap": vw,
            "cum_vol": float(cv[idx])}


def zscores(values):
    a = np.asarray(values, dtype=float)
    ok = ~np.isnan(a)
    out = np.full(a.shape, np.nan)
    if ok.sum() > 5:
        m, s = a[ok].mean(), a[ok].std()
        out[ok] = (a[ok] - m) / s if s > 0 else 0.0
    return out


def stock_candidates(rows, components, top=5, min_turnover=2e8, align=True, min_vwap_atr=0.0, max_vwap_atr=9.0,
                     min_rvol=0.0):
    """rows: list of feature dicts (None = no data). Returns (bull, bear, score): lists of (score, row index),
    best first, at most `top` each, and the composite score of every row (the average cross-sectional z-score of
    `components`). Bullish: score > 0, and with `align` price above VWAP, CVD > 0 and up since the open."""
    n = len(rows)
    nan = float("nan")
    zs = [zscores([r[c] if r is not None else nan for r in rows]) for c in components]
    with np.errstate(all="ignore"):
        stack = np.vstack(zs)
        cnt = (~np.isnan(stack)).sum(axis=0)
        comp = np.where(cnt > 0, np.nansum(stack, axis=0) / np.maximum(cnt, 1), np.nan)
    bull, bear = [], []
    for i in range(n):
        r = rows[i]
        if r is None or np.isnan(comp[i]) or r["turnover"] < min_turnover:
            continue
        if min_rvol and not (r["rvol"] >= min_rvol):
            continue
        va, cv, ro = r["vwap_atr"], r["cvd_share"], r["ret_open"]
        if comp[i] > 0 and (not align or (va > 0 and cv > 0 and ro > 0)) and min_vwap_atr <= va <= max_vwap_atr:
            bull.append((float(comp[i]), i))
        if comp[i] < 0 and (not align or (va < 0 and cv < 0 and ro < 0)) and min_vwap_atr <= -va <= max_vwap_atr:
            bear.append((float(-comp[i]), i))
    bull.sort(reverse=True)
    bear.sort(reverse=True)
    return bull[:top], bear[:top], comp


def stock_pick_order(rows, lst, rule="score"):
    """Row indices of a top-5 list in the order they are tried: best score first (default), strongest session
    delta (cvd), highest relative volume (rvol) or least stretched from VWAP (least_extended)."""
    if rule == "score":
        return [i for _, i in lst]
    if rule == "cvd":
        return [i for _, i in sorted(lst, key=lambda x: -abs(rows[x[1]]["cvd_share"]))]
    if rule == "rvol":
        return [i for _, i in sorted(lst, key=lambda x: -float(np.nan_to_num(rows[x[1]]["rvol"])))]
    if rule == "least_extended":
        return [i for _, i in sorted(lst, key=lambda x: abs(rows[x[1]]["vwap_atr"]))]
    raise ValueError("PICK_RULE must be score, cvd, rvol or least_extended (got %r)" % rule)


def stock_pick(rows, lst, rule="score"):
    """Row index of the one stock traded from a top-5 list (see stock_pick_order), None for an empty list."""
    order = stock_pick_order(rows, lst, rule)
    return order[0] if order else None


def market_side(rows, mode="breadth"):
    """(side the market allows, breadth): with mode "breadth" the median move since the open of every stock with
    data decides - up: only LONG, down: only SHORT; "off" allows both (None)."""
    vals = [r["ret_open"] for r in rows if r is not None and math.isfinite(r["ret_open"])]
    br = float(np.median(vals)) if vals else float("nan")
    if mode == "off":
        return None, br
    if mode != "breadth":
        raise ValueError("MARKET_FILTER must be breadth or off (got %r)" % mode)
    if not math.isfinite(br) or br == 0:
        return "NONE", br
    return ("LONG" if br > 0 else "SHORT"), br


def stock_size(entry, side, atr, stop_atr, risk, cap, tick=0.05):
    """(qty, stop) of a stock trade: the stop stop_atr x daily ATR from the entry, quantity = risk / stop
    distance capped by the exposure cap. qty 0 when not even one share fits."""
    stop_d = stop_atr * atr
    if not (stop_d > 0 and entry > 0):
        return 0, None
    qty = int(min(risk / stop_d, cap / entry))
    if side == "LONG":
        stop = tick_round(entry - stop_d, tick, "up")
    else:
        stop = tick_round(entry + stop_d, tick, "down")
    return max(0, qty), stop


def price_bar_exit(o, h, l, side, stop, target=None):
    """('stop' | 'target', price) when a 1-minute bar of the traded stock ends the trade, else None."""
    if side == "LONG":
        if o <= stop:
            return "stop", o
        if l <= stop:
            return "stop", stop
        if target is not None and h >= target:
            return "target", max(o, target)
    else:
        if o >= stop:
            return "stop", o
        if h >= stop:
            return "stop", stop
        if target is not None and l <= target:
            return "target", min(o, target)
    return None


class StockState:
    """What a stock's features need from earlier sessions, built session by session exactly like the backtest
    panel: previous close, daily ATR(14) of the TRUE ranges of full sessions (>= min_bars 1-minute bars, at least
    5 of them), sigma of the 1-minute close changes of the last 375 minutes of earlier full sessions (at least
    100) and the cumulative volume at the checkpoint of earlier full sessions (relative volume)."""

    def __init__(self, cp, min_bars=300):
        self.cp = int(cp)
        self.min_bars = int(min_bars)
        self.prev_close = None
        self.trs = []
        self.diffs = []
        self.cum_hist = []
        self.sessions = 0

    def atr(self):
        return float(np.mean(self.trs[-14:])) if len(self.trs) >= 5 else None

    def sigma(self):
        return float(np.std(self.diffs[-375:])) if len(self.diffs) >= 100 else None

    def add_day(self, minute, o, h, l, c, v):
        """A finished session (numpy arrays of its 1-minute bars, minute = bar start)."""
        if len(c) == 0:
            return
        if len(c) < self.min_bars:
            self.prev_close = float(c[-1])
            return
        idx = int(np.searchsorted(minute + 1, self.cp, side="right")) - 1
        cv = np.cumsum(v)
        self.cum_hist.append(float(cv[idx]) if idx >= 0 else None)
        hi, lo, pc = float(h.max()), float(l.min()), self.prev_close
        self.trs.append(max(hi, pc if pc is not None else hi) - min(lo, pc if pc is not None else lo))
        self.diffs.extend(np.diff(c).tolist())
        self.diffs = self.diffs[-400:]
        self.prev_close = float(c[-1])
        self.sessions += 1

    def features(self, minute, o, h, l, c, v, nifty_ret=float("nan"), session_start=555, or_minutes=15):
        """Features at the checkpoint from the current session's bars (only bars that end by the checkpoint are
        used)."""
        return stock_features(minute, o, h, l, c, v, self.cp, self.prev_close, self.atr(), self.sigma(), nifty_ret,
                              self.cum_hist, session_start, or_minutes)


def day_groups(bars, s0, s1):
    """fetch_bars output -> [(day, minute, o, h, l, c, v)] per session (numpy arrays, bars s0 <= minute < s1)."""
    out = []
    cur, rows = None, []

    def flush():
        if rows:
            a = np.array(rows, dtype=float)
            out.append((cur, a[:, 0].astype(int), a[:, 1], a[:, 2], a[:, 3], a[:, 4], a[:, 5]))
    for b in bars:
        if b[1] < s0 or b[1] >= s1:
            continue
        if b[0] != cur:
            flush()
            cur, rows = b[0], []
        rows.append((b[1], b[2], b[3], b[4], b[5], b[6]))
    flush()
    return out


def stock_trade(minute, o, h, l, c, cp, side, atr, stop_atr, risk, cap, slip, squareoff, charges, target_r=0.0,
                tick=0.05):
    """Backtest of one stock trade on its session's 1-minute bars: entry at the open of the first bar starting at
    or after the checkpoint (+ slippage), exchange stop stop_atr x ATR away, optional target in R, exit at the
    open of the square-off bar (or the last close). dict or None."""
    j0 = int(np.searchsorted(minute, cp, side="left"))
    if j0 >= len(minute) or minute[j0] > cp + 2:
        return None
    sg = 1 if side == "LONG" else -1
    e = float(o[j0]) * (1 + sg * slip)
    qty, stop = stock_size(e, side, atr, stop_atr, risk, cap, tick)
    if qty < 1:
        return None
    stop_d = abs(e - stop)
    target = e + sg * target_r * stop_d if target_r else None
    reason, x, xm = None, None, None
    for j in range(j0, len(minute)):
        if minute[j] >= squareoff:
            reason, x, xm = "square-off", float(o[j]), int(minute[j])
            break
        hit = price_bar_exit(float(o[j]), float(h[j]), float(l[j]), side, stop, target)
        if hit is not None:
            reason, x, xm = hit[0], float(hit[1]), int(minute[j])
            break
    if reason is None:
        reason, x, xm = "last close", float(c[-1]), int(minute[-1])
    x = x * (1 - sg * slip)
    buy_v, sell_v = (e * qty, x * qty) if side == "LONG" else (x * qty, e * qty)
    ch = charges.round_trip(buy_v, sell_v)
    gross = sg * (x - e) * qty
    return {"side": side, "entry_min": int(minute[j0]), "entry": e, "qty": qty, "stop": stop, "exit_min": xm,
            "exit": x, "reason": reason, "gross": gross, "charges": ch, "net": gross - ch,
            "r": sg * (x - e) / stop_d if stop_d > 0 else 0.0}


# --------------------------------------------------------------------------- #
# summaries (replay logs)
# --------------------------------------------------------------------------- #
def summarize(trades):
    """dict of trade statistics of a list of dicts with 'net' (Rs) and 'day'."""
    n = len(trades)
    if not n:
        return {"trades": 0}
    x = np.array([t["net"] for t in trades], dtype=float)
    w, lo = x[x > 0], x[x <= 0]
    by_day = {}
    for t in trades:
        by_day[t["day"]] = by_day.get(t["day"], 0.0) + t["net"]
    eq = np.cumsum(x)
    peak = np.maximum.accumulate(np.concatenate([[0.0], eq]))[1:]
    return {"trades": n, "win_pct": 100.0 * len(w) / n, "avg_win": float(w.mean()) if len(w) else 0.0,
            "avg_loss": float(lo.mean()) if len(lo) else 0.0,
            "pf": float(w.sum() / -lo.sum()) if lo.sum() < 0 else float("inf"), "net": float(x.sum()),
            "per_trade": float(x.mean()), "se": float(x.std(ddof=1) / math.sqrt(n)) if n > 1 else float("nan"),
            "max_dd": float(np.max(peak - eq)), "days": len(by_day),
            "win_days_pct": 100.0 * sum(1 for v in by_day.values() if v > 0) / len(by_day)}


def summary_line(s):
    if not s.get("trades"):
        return "no trades"
    return ("%d trades | win %.1f%% | avg win %+.0f / avg loss %+.0f | PF %.2f | net Rs %+.0f (%+.1f a trade, "
            "SE %.1f) | max drawdown Rs %.0f | %d days, %.0f%% of them up"
            % (s["trades"], s["win_pct"], s["avg_win"], s["avg_loss"], s["pf"], s["net"], s["per_trade"],
               s["se"], s["max_dd"], s["days"], s["win_days_pct"]))
