"""
research/states.py - forward returns of combined order-flow states (trend / pullback / delta), IS vs OOS.
"""

import argparse
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from common import Bars, cached_candles, load, run_engine  # noqa: E402
from features import candle_frame  # noqa: E402


def show(name, df, split, targets):
    ins, oos = df[df.day < split], df[df.day >= split]
    parts = []
    for tg in targets:
        for lab, d in (("IS", ins), ("OOS", oos)):
            x = d[tg].dropna()
            if len(x) > 1:
                parts.append("%s %s n=%5d mean=%+.3f t=%+.1f hit=%.0f%%" % (lab, tg, len(x), x.mean(),
                             x.mean() / (x.std() / np.sqrt(len(x))), 100 * (x > 0).mean()))
    print("%-58s %s" % (name, " | ".join(parts)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--inst", default="NIFTY_F1")
    ap.add_argument("--candle", type=int, default=5)
    ap.add_argument("--start", type=int, default=555)
    ap.add_argument("--bin", type=float, default=5.0)
    ap.add_argument("--split", type=int, default=20220101)
    ap.add_argument("--squareoff", type=int, default=915)
    ap.add_argument("--from_min", type=int, default=570)
    ap.add_argument("--to_min", type=int, default=885)
    args = ap.parse_args()
    bars = Bars(load(os.path.join(args.data, args.inst + ".npz")), args.inst)
    cands = cached_candles("feat_%s_%d" % (args.inst, args.candle),
                           lambda: run_engine(bars, args.candle, args.start, bin_size=args.bin))
    df = candle_frame(cands, bars, squareoff=args.squareoff)
    df = df[(df.end >= args.from_min) & (df.end <= args.to_min)].copy()
    T = ["fw30", "fw60"]
    print("%s %d-min, entries %d..%d" % (args.inst, args.candle, args.from_min, args.to_min))
    show("all", df, args.split, T)
    for sgn, lab in ((1, "LONG"), (-1, "SHORT")):
        d = df.copy()
        for c in ("fw15", "fw30", "fw60"):
            d[c] = sgn * d[c]
        z, sl, orl, cv = sgn * d.z_vwap, sgn * d.vwap_slope6, sgn * d.or_loc, sgn * d.sess_cvd
        dp, r3 = sgn * d.dpct, sgn * d.ret3
        trend = (z > 0.5) & (sl > 0.1) & (orl == 1)
        show(lab + " z>0.5", d[z > 0.5], args.split, T)
        show(lab + " z>1", d[z > 1], args.split, T)
        show(lab + " trend (z>.5, slope>.1, OR break)", d[trend], args.split, T)
        show(lab + " trend & cvd>0", d[trend & (cv > 0)], args.split, T)
        show(lab + " trend & pullback(ret3<0)", d[trend & (r3 < 0)], args.split, T)
        show(lab + " trend & pullback & delta>0.1", d[trend & (r3 < 0) & (dp > 0.1)], args.split, T)
        show(lab + " trend & delta>0.25", d[trend & (dp > 0.25)], args.split, T)
        show(lab + " trend & z in (0.5,1.5)", d[trend & (z < 1.5)], args.split, T)
        show(lab + " trend & z>1.5", d[trend & (z >= 1.5)], args.split, T)
        show(lab + " z>1 & slope>0.3", d[(z > 1) & (sl > 0.3)], args.split, T)
        show(lab + " z>1 & slope>0.3 & cvd>0.05", d[(z > 1) & (sl > 0.3) & (cv > 0.05)], args.split, T)
        show(lab + " retopen>3", d[sgn * d.ret_open > 3], args.split, T)
        show(lab + " retopen>3 & z>1", d[(sgn * d.ret_open > 3) & (z > 1)], args.split, T)


if __name__ == "__main__":
    main()
