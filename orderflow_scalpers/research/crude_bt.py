"""
research/crude_bt.py - offline backtest of the crude oil scalper: order flow of the MCX CRUDEOIL near-month
future (same price as CRUDEOILM, 10x the volume), trades CRUDEOILM ATM options (10 barrels a lot) between
18:00 and 23:00 IST.

Options priced with Black-Scholes on the future: implied vol = 20-day realised vol of daily closes x IV_MULT,
expiry = the 17th (or the business day before it), time in business days (the MCX evening is 65 % of a day's
variance, the rest happens overnight while MCX is shut), slippage max(0.30, 0.3 % premium) a side, MCX option
charges (Rs 20 an order, CTT 0.05 % on the sell, txn 0.0418 %, stamp 0.003 %, SEBI, GST).
"""

import datetime as dt
import json
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from ofcore import DEFAULT_SETUP, CHARGE_RATES, Charges, bs_price, find_setups  # noqa: E402
from common import Bars, by_year, cached_candles, fmt_stats, load, run_engine, stats  # noqa: E402

MCX_START = 9 * 60
LOT = 10
STEP = 50
CHG = Charges(CHARGE_RATES["MCX_OPT"])


def to_date(d):
    return dt.date(d // 10000, (d // 100) % 100, d % 100)


def to_int(x):
    return x.year * 10000 + x.month * 100 + x.day


class Cal:
    def __init__(self, days):
        self.days = sorted(int(d) for d in days)
        self.set = set(self.days)

    def is_trading(self, d):
        if d in self.set:
            return True
        return d > self.days[-1] and to_date(d).weekday() < 5

    def prev_on_or_before(self, d):
        x = to_date(d)
        while not self.is_trading(to_int(x)):
            x -= dt.timedelta(days=1)
        return to_int(x)

    def option_expiry(self, d, min_days=2):
        """CRUDEOILM options: two business days before the futures (19th) -> about the 17th. Skip a contract
        with fewer than min_days trading days left."""
        x = to_date(d)
        for add in range(0, 3):
            yy, mm = x.year + (x.month - 1 + add) // 12, (x.month - 1 + add) % 12 + 1
            e = self.prev_on_or_before(to_int(dt.date(yy, mm, 17)))
            if e > d and self.days_between(d, e) >= min_days:
                return e
        raise ValueError(d)

    def days_between(self, d0, d1):
        n, x, end = 0, to_date(d0) + dt.timedelta(days=1), to_date(d1)
        while x <= end:
            if self.is_trading(to_int(x)):
                n += 1
            x += dt.timedelta(days=1)
        return n


def t_years(cal, day, minute, expiry, close_min=23 * 60 + 30, session_share=0.65):
    left = max(0, close_min - minute) / float(close_min - MCX_START)
    return (cal.days_between(day, expiry) + session_share * left) / 252.0


def realised_vol(bars, lookback=20):
    """day -> annualised close-to-close vol of the previous `lookback` sessions (known before the day opens)."""
    closes = [(d, float(bars.c[bars.span[d][1] - 1])) for d in sorted(bars.span)]
    out = {}
    rets = []
    for i in range(1, len(closes)):
        out[closes[i][0]] = (np.std(rets[-lookback:]) * math.sqrt(252)) if len(rets) >= 10 else None
        rets.append(math.log(closes[i][1] / closes[i - 1][1]))
    return out


def load_all(data_dir, candle=5):
    b = Bars(load(os.path.join(data_dir, "CRUDEOIL_F1.npz")), "CRUDEOIL")
    cands = cached_candles("crude_%d" % candle, lambda: run_engine(b, candle, MCX_START, bin_size=2.0, tick=1.0))
    full = set()
    for d, (s0, s1) in b.span.items():
        m = b.minute[s0:s1]
        if ((m >= 18 * 60) & (m < 23 * 60)).sum() >= 280:
            full.add(d)
    return b, cands, Cal(b.days), realised_vol(b), full


DEFAULT_RULES = {"entry_start": 18 * 60, "entry_end": 22 * 60 + 30, "squareoff": 23 * 60, "max_trades": 3,
                 "loss_cap": 2000.0, "mode": "buy", "tgt": 0.25, "stp": 0.25, "time_stop": 60, "cooldown": 10,
                 "iv_mult": 1.1, "slip_pct": 0.003, "slip_min": 0.30, "fut_slip": 1.0, "eia_block": True,
                 "level_exits": False}


def simulate(b, cands, cal, rv, full, p, rules):
    trades, busy, nday, pday = [], (0, 0), {}, {}
    cl = cands
    for i, k in enumerate(cl):
        day, end = k.day, k.end
        if day not in full or (day, end) < busy:
            continue
        if not (rules["entry_start"] <= end <= rules["entry_end"]):
            continue
        if rules.get("day_from") and day < rules["day_from"]:
            continue
        if rules.get("day_to") and day > rules["day_to"]:
            continue
        if rules["eia_block"] and to_date(day).weekday() == 2 and 19 * 60 + 45 <= end < 21 * 60 + 30:
            continue
        if nday.get(day, 0) >= rules["max_trades"] or pday.get(day, 0) <= -rules["loss_cap"]:
            continue
        sigs = find_setups(cl[max(0, i - 199): i + 1], p)
        if not sigs:
            continue
        s = max(sigs, key=lambda x: x.score)
        vol = rv.get(day)
        r = b.row(day, end)
        if vol is None or r is None:
            continue
        side = s.side
        sg = 1 if side == "LONG" else -1
        f0 = float(b.o[r]) + sg * rules["fut_slip"]
        if rules["mode"] == "buy":
            right = "CE" if side == "LONG" else "PE"
        else:
            right = "PE" if side == "LONG" else "CE"
        kx = round(f0 / STEP) * STEP
        exp = cal.option_expiry(day)
        iv = vol * rules["iv_mult"]

        def price(m, f):
            return bs_price(f, kx, t_years(cal, day, m, exp), iv, right)
        p0 = price(end, f0)
        s_end = b.span[day][1]
        res = None
        j = r
        while j < s_end:
            mm = int(b.minute[j])
            if mm >= rules["squareoff"] or (rules["time_stop"] and mm >= end + rules["time_stop"]):
                res = ("time", price(mm, float(b.o[j])), mm, float(b.o[j]))
                break
            hi_f, lo_f = float(b.h[j]), float(b.l[j])
            if rules["level_exits"]:
                if (side == "LONG" and lo_f <= s.stop) or (side == "SHORT" and hi_f >= s.stop):
                    res = ("stop", price(mm + 1, s.stop), mm + 1, s.stop)
                    break
                if (side == "LONG" and hi_f >= s.target) or (side == "SHORT" and lo_f <= s.target):
                    res = ("target", price(mm + 1, s.target), mm + 1, s.target)
                    break
            else:
                up, dn = price(mm + 1, hi_f), price(mm + 1, lo_f)
                worst = (min(up, dn) if rules["mode"] == "buy" else max(up, dn))
                best = (max(up, dn) if rules["mode"] == "buy" else min(up, dn))
                if rules["mode"] == "buy":
                    if worst <= p0 * (1 - rules["stp"]):
                        res = ("stop", p0 * (1 - rules["stp"]), mm + 1, None)
                        break
                    if best >= p0 * (1 + rules["tgt"]):
                        res = ("target", p0 * (1 + rules["tgt"]), mm + 1, None)
                        break
                else:
                    if worst >= p0 * (1 + rules["stp"]):
                        res = ("stop", p0 * (1 + rules["stp"]), mm + 1, None)
                        break
                    if best <= p0 * (1 - rules["tgt"]):
                        res = ("target", p0 * (1 - rules["tgt"]), mm + 1, None)
                        break
            j += 1
        if res is None:
            mm = int(b.minute[s_end - 1]) + 1
            res = ("eod", price(mm, float(b.c[s_end - 1])), mm, float(b.c[s_end - 1]))
        reason, p1, xm, fx = res
        sl0 = max(rules["slip_min"], rules["slip_pct"] * p0)
        sl1 = max(rules["slip_min"], rules["slip_pct"] * p1)
        if rules["mode"] == "buy":
            bought, sold = p0 + sl0, max(0.05, p1 - sl1)
        else:
            sold, bought = p0 - sl0, p1 + sl1
        ch = CHG.round_trip(bought * LOT, sold * LOT)
        net = (sold - bought) * LOT - ch
        t = {"day": day, "side": side, "kind": s.kind, "entry_min": end, "exit_min": xm, "reason": reason,
             "premium": p0, "net": net, "charges": ch, "fut_in": f0}
        trades.append(t)
        nday[day] = nday.get(day, 0) + 1
        pday[day] = pday.get(day, 0) + net
        busy = (day, xm + rules["cooldown"])
    return trades


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--set", action="append", default=[])
    ap.add_argument("--rule", action="append", default=[])
    ap.add_argument("--split", type=int, default=20210101)
    args = ap.parse_args()
    b, cands, cal, rv, full = load_all(args.data)
    p = dict(DEFAULT_SETUP)
    for kv in args.set:
        k, v = kv.split("=", 1)
        p[k] = json.loads(v)
    rules = dict(DEFAULT_RULES)
    for kv in args.rule:
        k, v = kv.split("=", 1)
        rules[k] = json.loads(v)
    t = simulate(b, cands, cal, rv, full, p, rules)
    print("ALL ", fmt_stats(stats(t)))
    print("IS  ", fmt_stats(stats([x for x in t if x["day"] < args.split])))
    print("OOS ", fmt_stats(stats([x for x in t if x["day"] >= args.split])))
    for y, s in by_year(t).items():
        print("   ", y, fmt_stats(s))
    for kind in ("responsive", "initiative", "momentum"):
        a = [x for x in t if x["kind"] == kind]
        if a:
            print(" ", kind, fmt_stats(stats(a)))


if __name__ == "__main__":
    main()
