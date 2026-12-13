"""
research/features.py - which order-flow features predict the next 15 / 30 minutes? (alpha research)

For every closed candle of a futures series it builds one row of features (all known at the candle's close)
and the forward return from the next bar's open to the close h minutes later, in ATR units. Then it prints
the mean forward return (and t-stat) by feature bucket, in-sample and out-of-sample separately.
"""

import argparse
import math
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from common import Bars, cached_candles, load, run_engine  # noqa: E402


def candle_frame(cands, bars, horizons=(15, 30, 60), squareoff=None):
    rows = []
    hist = []
    day = None
    for k in cands:
        if k.day != day:
            day = k.day
            hist = []
            open_loc = None
        hist.append(k)
        if k.atr is None or k.atr <= 0:
            continue
        r = bars.row(k.day, k.end)
        if r is None or int(bars.minute[r]) != k.end:
            continue
        s, e = bars.span[k.day]
        entry = float(bars.o[r])
        fw = {}
        for hz in horizons:
            tgt_min = k.end + hz
            if squareoff and tgt_min > squareoff:
                fw[hz] = np.nan
                continue
            j = bars.row_at_or_before(k.day, tgt_min - 1)
            fw[hz] = (float(bars.c[j]) - entry) / k.atr if j is not None and j >= r else np.nan
        n = len(hist)
        back6 = hist[-7] if n >= 7 else hist[0]
        back3 = hist[-4] if n >= 4 else hist[0]
        if open_loc is None and k.pvah is not None:
            o = hist[0].o
            open_loc = 1 if o > k.pvah else (-1 if o < k.pval else 0)
        sd = k.sd if k.sd and k.sd > 0 else np.nan
        rows.append({
            "day": k.day, "end": k.end, "atr": k.atr,
            "dpct": k.dpct, "clv": k.clv, "poc_pos": k.poc_pos,
            "rvol": k.rvol if k.rvol is not None else np.nan,
            "z_vwap": (k.c - k.vwap) / sd,
            "vwap_slope6": (k.vwap - back6.vwap) / k.atr,
            "cvd_slope6": (k.cvd - back6.cvd) / max(1.0, sum(x.v for x in hist[-6:])),
            "cvd_slope3": (k.cvd - back3.cvd) / max(1.0, sum(x.v for x in hist[-3:])),
            "ret3": (k.c - back3.c) / k.atr,
            "ret6": (k.c - back6.c) / k.atr,
            "ret_open": (k.c - hist[0].o) / k.atr,
            "va_loc": 1 if k.c > k.svah else (-1 if k.c < k.sval else 0),
            "pva_loc": (1 if k.c > k.pvah else (-1 if k.c < k.pval else 0)) if k.pvah is not None else np.nan,
            "open_loc": open_loc if open_loc is not None else np.nan,
            "doi": k.doi / max(1.0, k.v) if k.doi is not None else np.nan,
            "sess_cvd": k.cvd / max(1.0, sum(x.v for x in hist)),
            "or_loc": (1 if k.c > k.orh else (-1 if k.c < k.orl else 0)) if k.orh is not None and n > 3 else np.nan,
            **{"fw%d" % h: v for h, v in fw.items()},
        })
    return pd.DataFrame(rows)


def bucket_table(df, feat, target, q=5, split=None):
    x = df[[feat, target]].dropna().copy()
    if x.empty:
        return None
    if x[feat].nunique() <= 5:
        x["b"] = x[feat]
        x["lo"] = x[feat]
    else:
        x["b"] = pd.qcut(x[feat], q, labels=False, duplicates="drop")
        x["lo"] = x[feat]
    g = x.groupby("b", observed=True)
    t = pd.DataFrame({"from": g["lo"].min(), "to": g["lo"].max(), "n": g.size(), "mean": g[target].mean(),
                      "t": g[target].mean() / (g[target].std() / np.sqrt(g.size()))})
    return t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--inst", default="NIFTY_F1")
    ap.add_argument("--candle", type=int, default=5)
    ap.add_argument("--start", type=int, default=555)
    ap.add_argument("--bin", type=float, default=5.0)
    ap.add_argument("--split", type=int, default=20220101)
    ap.add_argument("--squareoff", type=int, default=915)
    ap.add_argument("--feats", default="dpct,clv,poc_pos,rvol,z_vwap,vwap_slope6,cvd_slope6,cvd_slope3,ret3,ret6,ret_open,va_loc,pva_loc,open_loc,doi,sess_cvd,or_loc")
    ap.add_argument("--target", default="fw30")
    ap.add_argument("--minute_from", type=int, default=0)
    ap.add_argument("--minute_to", type=int, default=24 * 60)
    args = ap.parse_args()
    bars = Bars(load(os.path.join(args.data, args.inst + ".npz")), args.inst)
    cands = cached_candles("feat_%s_%d" % (args.inst, args.candle),
                           lambda: run_engine(bars, args.candle, args.start, bin_size=args.bin))
    df = candle_frame(cands, bars, squareoff=args.squareoff)
    df = df[(df.end >= args.minute_from) & (df.end <= args.minute_to)]
    ins, oos = df[df.day < args.split], df[df.day >= args.split]
    print("%s %d-min candles: %d in-sample, %d out-of-sample rows; target %s (ATR units)"
          % (args.inst, args.candle, len(ins), len(oos), args.target))
    print("unconditional mean: IS %.4f  OOS %.4f" % (ins[args.target].mean(), oos[args.target].mean()))
    for f in args.feats.split(","):
        a = bucket_table(ins, f, args.target)
        b = bucket_table(oos, f, args.target)
        if a is None:
            continue
        print("\n== %s" % f)
        print(pd.concat({"IS": a, "OOS": b}, axis=1).round(3).to_string())


if __name__ == "__main__":
    main()
