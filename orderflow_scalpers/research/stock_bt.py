"""
research/stock_bt.py - backtest of the stock selector on the feature panel (research/stock_panel.py).

At a checkpoint, every stock gets a composite order-flow score: the cross-sectional z-score average of
  vwap_atr (distance above/below VWAP in daily ATRs), cvd_share (session cumulative delta / volume),
  ret_open (move since the open) and slope30 (VWAP drift in the last 30 minutes, ATRs).
Bullish top 5 = highest scores with price above VWAP, CVD > 0, up on the day; bearish top 5 = the mirror.
One stock per side: the best of the five (highest |score|, or another rule). Entry at the open of the next
minute; stop k x daily ATR from the entry; optional target; exit at square-off. Position size = risk / stop
distance, capped by exposure. Charges: NSE equity intraday (Rs 20 or 0.03 %, STT 0.025 % sell, txn, stamp,
SEBI, IPFT, GST) + slippage a side.
"""

import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from ofcore import CHARGE_RATES, Charges  # noqa: E402
from common import by_year, fmt_stats, stats  # noqa: E402

CHG = Charges(CHARGE_RATES["NSE_EQ_INTRADAY"])

DEFAULT = {"checkpoints": [11 * 60 + 30], "components": ["vwap_atr", "cvd_share", "ret_open", "slope30"],
           "top": 5, "pick": "score", "stop_atr": 0.4, "target_r": 0.0, "squareoff": 15 * 60 + 15,
           "risk": 750.0, "cap": 250000.0, "slip": 0.0002, "min_turnover": 2e8, "max_vwap_atr": 9.0,
           "min_vwap_atr": 0.0, "sides": ["LONG", "SHORT"], "align": True, "be_at_r": 0.0, "trail_vwap": False,
           "min_rvol": 0.0, "persist_min": 0.0, "persist_from": 10 * 60, "n_pick": 1}


class Panel:
    def __init__(self, path):
        P = np.load(path)
        self.X, self.PO, self.PH, self.PL, self.PC = P["X"], P["PO"], P["PH"], P["PL"], P["PC"]
        self.names, self.days = list(P["names"]), P["days"]
        self.cps, self.feats, self.m0 = list(P["checkpoints"]), list(P["feats"]), int(P["m0"])
        self.F = {f: i for i, f in enumerate(self.feats)}


def zs(a):
    ok = ~np.isnan(a)
    out = np.full(a.shape, np.nan)
    if ok.sum() > 5:
        m, s = a[ok].mean(), a[ok].std()
        out[ok] = (a[ok] - m) / s if s > 0 else 0.0
    return out


def candidates(P, di, ci, cfg):
    """(bull list, bear list) of (score, stock index) after the filters, best first."""
    X = P.X[:, di, ci, :]
    F = P.F
    comp = np.nanmean(np.vstack([zs(X[:, F[c]]) for c in cfg["components"]]), axis=0)
    ok = ~np.isnan(comp) & (X[:, F["turnover"]] >= cfg["min_turnover"])
    if cfg["min_rvol"]:
        ok &= X[:, F["rvol"]] >= cfg["min_rvol"]
    if cfg["persist_min"]:
        c0 = P.cps.index(cfg["persist_from"])
        hist = P.X[:, di, c0:ci + 1, F["vwap_atr"]]
        up = np.nanmean(hist > 0, axis=1)
        dn = np.nanmean(hist < 0, axis=1)
    bull, bear = [], []
    for s in np.where(ok)[0]:
        if cfg["persist_min"]:
            if comp[s] > 0 and up[s] < cfg["persist_min"]:
                continue
            if comp[s] < 0 and dn[s] < cfg["persist_min"]:
                continue
        va, cv, ro = X[s, F["vwap_atr"]], X[s, F["cvd_share"]], X[s, F["ret_open"]]
        if comp[s] > 0 and (not cfg["align"] or (va > 0 and cv > 0 and ro > 0)):
            if cfg["min_vwap_atr"] <= va <= cfg["max_vwap_atr"]:
                bull.append((comp[s], s))
        if comp[s] < 0 and (not cfg["align"] or (va < 0 and cv < 0 and ro < 0)):
            if cfg["min_vwap_atr"] <= -va <= cfg["max_vwap_atr"]:
                bear.append((-comp[s], s))
    bull.sort(reverse=True)
    bear.sort(reverse=True)
    return bull[:cfg["top"]], bear[:cfg["top"]]


def pick(P, di, ci, lst, cfg):
    if not lst:
        return None
    if cfg["pick"] == "score":
        return lst[0][1]
    X = P.X[:, di, ci, :]
    F = P.F
    if cfg["pick"] == "cvd":
        return max(lst, key=lambda x: abs(X[x[1], F["cvd_share"]]))[1]
    if cfg["pick"] == "rvol":
        return max(lst, key=lambda x: np.nan_to_num(X[x[1], F["rvol"]]))[1]
    if cfg["pick"] == "least_extended":
        return min(lst, key=lambda x: abs(X[x[1], F["vwap_atr"]]))[1]
    raise ValueError(cfg["pick"])


def trade(P, s, di, cp, side, cfg):
    m0 = P.m0
    e_idx = cp - m0
    po, ph, pl, pc = P.PO[s, di], P.PH[s, di], P.PL[s, di], P.PC[s, di]
    if e_idx >= len(po) or np.isnan(po[e_idx]):
        return None
    sg = 1 if side == "LONG" else -1
    e = float(po[e_idx]) * (1 + sg * cfg["slip"])
    atr = P.X[s, di, P.cps.index(cp), P.F["atr_pct"]] * e
    stop_d = cfg["stop_atr"] * atr
    if stop_d <= 0:
        return None
    qty = int(min(cfg["risk"] / stop_d, cfg["cap"] / e))
    if qty < 1:
        return None
    stop = e - sg * stop_d
    tgt = e + sg * cfg["target_r"] * stop_d if cfg["target_r"] else None
    be_done = False
    reason, x = None, None
    xm = None
    for j in range(e_idx, len(po)):
        m = m0 + j
        if np.isnan(po[j]):
            continue
        if m >= cfg["squareoff"]:
            reason, x, xm = "squareoff", float(po[j]), m
            break
        o, h, l, c = float(po[j]), float(ph[j]), float(pl[j]), float(pc[j])
        if sg * (o - stop) <= 0:
            reason, x, xm = "stop", o, m
            break
        if (side == "LONG" and l <= stop) or (side == "SHORT" and h >= stop):
            reason, x, xm = "stop", stop, m
            break
        if tgt is not None and ((side == "LONG" and h >= tgt) or (side == "SHORT" and l <= tgt)):
            reason, x, xm = "target", tgt, m
            break
        if cfg["be_at_r"] and not be_done and sg * (c - e) >= cfg["be_at_r"] * stop_d:
            stop = e
            be_done = True
    if reason is None:
        last = np.where(~np.isnan(pc))[0]
        if not len(last):
            return None
        reason, x, xm = "eod", float(pc[last[-1]]), m0 + int(last[-1])
    x = x * (1 - sg * cfg["slip"])
    buy_v, sell_v = (e * qty, x * qty) if side == "LONG" else (x * qty, e * qty)
    ch = CHG.round_trip(buy_v, sell_v)
    gross = sg * (x - e) * qty
    return {"day": int(P.days[di]), "stock": P.names[s], "side": side, "entry_min": cp, "exit_min": xm,
            "reason": reason, "qty": qty, "entry": e, "exit": x, "gross": gross, "charges": ch, "net": gross - ch,
            "ret": sg * (x - e) / e, "r": sg * (x - e) / stop_d}


def run(P, cfg):
    trades = []
    for di in range(len(P.days)):
        taken = set()
        for side in cfg["sides"]:
            for cp in cfg["checkpoints"]:
                if side in taken:
                    break
                ci = P.cps.index(cp)
                bull, bear = candidates(P, di, ci, cfg)
                lst = bull if side == "LONG" else bear
                if cfg["n_pick"] > 1:
                    picks = [x[1] for x in lst[:cfg["n_pick"]]]
                else:
                    s = pick(P, di, ci, lst, cfg)
                    picks = [] if s is None else [s]
                for s in picks:
                    t = trade(P, s, di, cp, side, cfg)
                    if t:
                        trades.append(t)
                        taken.add(side)
    return trades


def report(trades, split=20220701):
    ins = [t for t in trades if t["day"] < split]
    oos = [t for t in trades if t["day"] >= split]
    print("ALL ", fmt_stats(stats(trades)))
    print("IS  ", fmt_stats(stats(ins)))
    print("OOS ", fmt_stats(stats(oos)))
    for side in ("LONG", "SHORT"):
        a = [t for t in trades if t["side"] == side]
        if a:
            print("  %-5s" % side, fmt_stats(stats(a)), " avg ret %+.3f%%" % (100 * np.mean([t["ret"] for t in a])))
    for y, s in by_year(trades).items():
        print("   ", y, fmt_stats(s))


if __name__ == "__main__":
    P = Panel(sys.argv[1])
    cfg = dict(DEFAULT)
    if len(sys.argv) > 2:
        cfg.update(json.loads(sys.argv[2]))
    t = run(P, cfg)
    report(t)
