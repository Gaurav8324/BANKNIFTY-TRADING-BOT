"""
research/grid.py - run many setup / exit configurations of a backtest and print in-sample vs out-of-sample.

    python research/grid.py --data DIR --market index --candle 5 --grid momentum1
"""

import argparse
import itertools
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from ofcore import DEFAULT_SETUP  # noqa: E402
from common import stats  # noqa: E402


def line(s):
    if not s.get("trades"):
        return "%-40s" % "no trades"
    return "n=%4d win=%4.1f%% PF=%4.2f net=%+9.0f /tr=%+6.1f(SE %4.1f) DD=%7.0f" % (
        s["trades"], s["win%"], s["pf"], s["net"], s["per_trade"], s["se"], s["max_dd"])


def run_grid(sim, base_p, base_rules, grid, split, label_keys=None):
    keys = list(grid.keys())
    rows = []
    for combo in itertools.product(*[grid[k] for k in keys]):
        p = dict(base_p)
        rules = dict(base_rules)
        for k, v in zip(keys, combo):
            if k.startswith("rule."):
                rules[k[5:]] = v
            else:
                p[k] = v
        t0 = time.time()
        trades = sim(p, rules)
        ins = [t for t in trades if t["day"] < split]
        oos = [t for t in trades if t["day"] >= split]
        si, so = stats(ins), stats(oos)
        lab = " ".join("%s=%s" % (k.replace("rule.", ""), v) for k, v in zip(keys, combo))
        print("%-70s | IS %s | OOS %s | %.0fs" % (lab, line(si), line(so), time.time() - t0), flush=True)
        rows.append((lab, si, so, trades))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--market", default="index")
    ap.add_argument("--candle", type=int, default=5)
    ap.add_argument("--grid", required=True)
    ap.add_argument("--insts", default="NIFTY,BANKNIFTY")
    args = ap.parse_args()
    import grids
    base_p, base_rules, grid, split = grids.get(args.grid)
    if args.market == "index":
        import index_bt as M
        bars, spot, vix, cands, cal = M.load_all(args.data, args.candle)
        insts = args.insts.split(",")
        rules0 = dict(M.DEFAULT_RULES, candle=args.candle)
        rules0.update(base_rules)

        def sim(p, rules):
            return M.simulate(insts, cands, bars, spot, vix, cal, p, rules)
        run_grid(sim, dict(DEFAULT_SETUP, **base_p), rules0, grid, split)
    else:
        raise SystemExit("unknown market")


if __name__ == "__main__":
    main()
