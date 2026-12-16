"""
research/stock_panel.py - build an intraday feature panel for the F&O stock universe (1-minute cash bars):
for every stock, day and checkpoint minute, the order-flow / relative-strength features the live stock strategy
computes, plus forward prices for the backtest. Saved as one npz (cache).

Features at a checkpoint (bars up to and including the bar that ends at the checkpoint):
  ret_pc    close / previous close - 1                 rs_pc     ret_pc - NIFTY ret_pc
  ret_open  close / day open - 1                       z_vwap    (close - vwap) / volume-weighted sd
  vwap_atr  (close - vwap) / daily ATR(14)             cvd_share BVC cumulative delta / volume (session)
  cvd30     BVC delta of the last 30 min / volume      rvol      cumulative volume / avg of 10 prior days to time
  or_pos    +1 above the 15-min opening range high, -1 below its low, 0 inside
  rng_pos   (close - day low) / (day high - day low)   slope30   vwap change over 30 min / daily ATR
  turnover  rupee volume of the session so far          atr_pct   daily ATR(14) / close
"""

import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from common import Bars, load  # noqa: E402

NSE_START = 555
CHECKPOINTS = list(range(9 * 60 + 45, 14 * 60 + 46, 15))      # 9:45 .. 14:45 (end minutes)
FEATS = ["ret_pc", "rs_pc", "ret_open", "z_vwap", "vwap_atr", "cvd_share", "cvd30", "rvol", "or_pos", "rng_pos",
         "slope30", "turnover", "atr_pct", "close"]


def erf_cdf(x):
    return 0.5 * (1.0 + np.vectorize(math.erf)(x / math.sqrt(2.0)))


def day_arrays(b, d):
    s0, s1 = b.span[d]
    return (b.minute[s0:s1].astype(int), b.o[s0:s1].astype(float), b.h[s0:s1].astype(float),
            b.l[s0:s1].astype(float), b.c[s0:s1].astype(float), b.v[s0:s1].astype(float))


def build(stock_dir, nifty_path, out_path, names=None):
    nifty = Bars(load(nifty_path), "NIFTY")
    files = sorted(f for f in os.listdir(stock_dir) if f.endswith(".npz"))
    names = names or [f[:-4] for f in files if not f.startswith("MCX")]
    all_days = sorted(set(int(d) for d in nifty.days))
    day_idx = {d: i for i, d in enumerate(all_days)}
    S, D, C = len(names), len(all_days), len(CHECKPOINTS)
    X = np.full((S, D, C, len(FEATS)), np.nan, dtype=np.float32)
    # forward closes at every minute from 9:15 to 15:29 for exits: store 1-min o/h/l/c after the first checkpoint
    M0 = CHECKPOINTS[0]
    NM = 15 * 60 + 30 - M0
    PO = np.full((S, D, NM), np.nan, dtype=np.float32)
    PH = np.full((S, D, NM), np.nan, dtype=np.float32)
    PL = np.full((S, D, NM), np.nan, dtype=np.float32)
    PC = np.full((S, D, NM), np.nan, dtype=np.float32)
    # NIFTY previous close / current
    n_prev = {}
    prev = None
    for d in all_days:
        n_prev[d] = prev
        if d in nifty.span:
            prev = float(nifty.c[nifty.span[d][1] - 1])
    for si, name in enumerate(names):
        b = Bars(load(os.path.join(stock_dir, name + ".npz")), name)
        days = sorted(b.span)
        prev_close = None
        trs = []
        cumvol_hist = []          # per prior day: cumulative volume at each checkpoint
        diffs = []
        for d in days:
            m, o, h, l, c, v = day_arrays(b, d)
            if len(m) < 300 or d not in day_idx:
                prev_close = float(c[-1]) if len(c) else prev_close
                continue
            di = day_idx[d]
            # sigma of 1-min changes from the previous sessions (last 375)
            sig = np.std(diffs[-375:]) if len(diffs) >= 100 else None
            dc = np.diff(np.concatenate([[o[0]], c]))
            if sig and sig > 0:
                delta = v * (2 * erf_cdf(dc / sig) - 1)
            else:
                delta = np.zeros_like(v)
            tp = (h + l + c) / 3.0
            cv = np.cumsum(v)
            cpv = np.cumsum(tp * v)
            cp2v = np.cumsum(tp * tp * v)
            vwap = np.where(cv > 0, cpv / np.maximum(cv, 1e-9), tp)
            var = np.maximum(0.0, np.where(cv > 0, cp2v / np.maximum(cv, 1e-9) - vwap ** 2, 0.0))
            sd = np.sqrt(var)
            cdel = np.cumsum(delta)
            hh = np.maximum.accumulate(h)
            ll = np.minimum.accumulate(l)
            ends = m + 1
            orm = ends <= NSE_START + 15
            orh, orl = (h[orm].max(), l[orm].min()) if orm.any() else (h[0], l[0])
            atr = np.mean(trs[-14:]) if len(trs) >= 5 else None
            cum_at = {}
            for ci, cp in enumerate(CHECKPOINTS):
                idx = np.searchsorted(ends, cp, side="right") - 1
                if idx < 0:
                    continue
                cum_at[cp] = cv[idx]
                if prev_close is None or atr is None or sig is None:
                    continue
                cl = c[idx]
                hist = [hd.get(cp) for hd in cumvol_hist[-10:] if hd.get(cp)]
                rvol = cv[idx] / np.mean(hist) if len(hist) >= 3 else np.nan
                j30 = np.searchsorted(ends, cp - 30, side="right") - 1
                np_ = nifty.price_at(d, cp - 1)
                nret = (np_ / n_prev[d] - 1) if (np_ and n_prev.get(d)) else np.nan
                vol30 = cv[idx] - (cv[j30] if j30 >= 0 else 0)
                X[si, di, ci] = [cl / prev_close - 1, cl / prev_close - 1 - nret, cl / o[0] - 1,
                                 (cl - vwap[idx]) / sd[idx] if sd[idx] > 0 else 0.0,
                                 (cl - vwap[idx]) / atr, cdel[idx] / cv[idx] if cv[idx] > 0 else 0.0,
                                 (cdel[idx] - (cdel[j30] if j30 >= 0 else 0)) / vol30 if vol30 > 0 else 0.0,
                                 rvol, 1.0 if cl > orh else (-1.0 if cl < orl else 0.0),
                                 (cl - ll[idx]) / (hh[idx] - ll[idx]) if hh[idx] > ll[idx] else 0.5,
                                 (vwap[idx] - (vwap[j30] if j30 >= 0 else vwap[0])) / atr,
                                 cpv[idx], atr / cl, cl]
            cumvol_hist.append(cum_at)
            # forward 1-min bars
            sel = (m >= M0) & (m < M0 + NM)
            PO[si, di, m[sel] - M0] = o[sel]
            PH[si, di, m[sel] - M0] = h[sel]
            PL[si, di, m[sel] - M0] = l[sel]
            PC[si, di, m[sel] - M0] = c[sel]
            trs.append(max(h.max(), prev_close or h.max()) - min(l.min(), prev_close or l.min()))
            diffs.extend(dc[1:].tolist())
            diffs = diffs[-400:]
            prev_close = float(c[-1])
        print("  %-12s done" % name, flush=True)
    np.savez_compressed(out_path, X=X, PO=PO, PH=PH, PL=PL, PC=PC, names=np.array(names), days=np.array(all_days),
                        checkpoints=np.array(CHECKPOINTS), feats=np.array(FEATS), m0=M0)


if __name__ == "__main__":
    data = sys.argv[1]
    build(os.path.join(data, "stocks"), os.path.join(data, "NIFTY.npz"), sys.argv[2])
