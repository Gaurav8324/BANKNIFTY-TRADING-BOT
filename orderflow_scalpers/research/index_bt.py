"""
research/index_bt.py - offline backtest of the index options scalper (NIFTY / BANKNIFTY ATM options).

Signals: ofcore order-flow setups on the near-month index FUTURE's 1-minute bars (the same engine the live
strategy runs). Trades: 1 lot of the ATM CE (long) / PE (short) of
  NIFTY      the nearest weekly expiry that is not today's
  BANKNIFTY  the nearest monthly expiry that is not today's (BANKNIFTY has no weeklies any more)
priced with Black-Scholes on the spot index: implied volatility = India VIX (NIFTY) or 1.3 x VIX (BANKNIFTY),
time in trading minutes (252 x 375 a year), slippage max(0.10, 0.2 % of premium) a side, and Dhan's
charges (NSE options: Rs 20 an order, STT 0.15 % on the sell, txn 0.03503 %, stamp, SEBI, IPFT, GST).
Lot sizes as of Dec 2026: NIFTY 65, BANKNIFTY 30.
"""

import argparse
import datetime as dt
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from ofcore import DEFAULT_SETUP, ExitPlan, bs_price, find_setups, Charges, CHARGE_RATES, hhmm  # noqa: E402
from common import Bars, by_year, cached_candles, fmt_stats, load, run_engine, stats  # noqa: E402

NSE_START = 9 * 60 + 15
LOT = {"NIFTY": 65, "BANKNIFTY": 30}
STEP = {"NIFTY": 50, "BANKNIFTY": 100}
IV_MULT = {"NIFTY": 1.0, "BANKNIFTY": 1.3}
BIN = {"NIFTY": 5.0, "BANKNIFTY": 10.0}
CHG = Charges(CHARGE_RATES["NSE_OPT"])


# --------------------------------------------------------------------------- #
# expiries
# --------------------------------------------------------------------------- #
def to_date(d):
    return dt.date(d // 10000, (d // 100) % 100, d % 100)


def to_int(x):
    return x.year * 10000 + x.month * 100 + x.day


class Calendar:
    def __init__(self, trading_days):
        self.days = sorted(int(d) for d in trading_days)
        self.set = set(self.days)
        self.index = {d: i for i, d in enumerate(self.days)}
        self.last = self.days[-1]

    def is_trading(self, d):
        if d in self.set:
            return True
        if d > self.last:                       # beyond the data: weekdays
            return to_date(d).weekday() < 5
        return False

    def prev_trading_on_or_before(self, d):
        x = to_date(d)
        while not self.is_trading(to_int(x)):
            x -= dt.timedelta(days=1)
        return to_int(x)

    def trading_days_between(self, d0, d1):
        """Trading days strictly after d0 up to and including d1."""
        if d1 <= d0:
            return 0
        n = 0
        x = to_date(d0) + dt.timedelta(days=1)
        end = to_date(d1)
        while x <= end:
            if self.is_trading(to_int(x)):
                n += 1
            x += dt.timedelta(days=1)
        return n

    def weekly_expiry(self, d, weekday=3):
        """Nearest weekly expiry (weekday, moved back to the previous trading day on a holiday) that is
        strictly after day d (today's expiry is skipped)."""
        x = to_date(d)
        for k in range(0, 15):
            y = x + dt.timedelta(days=k)
            if y.weekday() != weekday:
                continue
            e = self.prev_trading_on_or_before(to_int(y))
            if e > d:
                return e
        raise ValueError(d)

    def monthly_expiry(self, d, weekday=3):
        x = to_date(d)
        for add in range(0, 3):
            yy, mm = x.year + (x.month - 1 + add) // 12, (x.month - 1 + add) % 12 + 1
            last = dt.date(yy + (mm // 12), mm % 12 + 1, 1) - dt.timedelta(days=1)
            while last.weekday() != weekday:
                last -= dt.timedelta(days=1)
            e = self.prev_trading_on_or_before(to_int(last))
            if e > d:
                return e
        raise ValueError(d)


def t_years(cal, day, minute, expiry, on_min=0.0):
    """Time to expiry (15:30 of the expiry day) in years of variance time: every trading minute counts 1 and
    every night before a trading day counts on_min minutes (on_min = 0: pure trading time, all variance in
    session hours, which overstates intraday decay; on_min = 125: a quarter of the daily variance overnight)."""
    mins_today = max(0, 15 * 60 + 30 - minute)
    return (cal.trading_days_between(day, expiry) * (375.0 + on_min) + mins_today) / (252.0 * (375.0 + on_min))


# --------------------------------------------------------------------------- #
# simulation
# --------------------------------------------------------------------------- #
def slip(premium, pct=0.002, floor=0.10):
    return max(floor, pct * premium)


def option_trade(inst, side, day, e_min, x_min, fut_in, fut_out, spot, vix, cal, itm=0, mode="buy",
                 slip_pct=0.002, on_min=0.0, wing=0):
    """Rupee result of the option trade that follows a futures trade. None if it cannot be priced.
    mode "buy": buy the CE (long) / PE (short).  "sell": sell the PE (long) / CE (short), and with wing > 0 also
    buy the option `wing` strikes further out of the money as a hedge (a credit spread).
    itm: strikes in the money of the traded option (0 = ATM, negative = out of the money)."""
    s_in = spot.open_at(day, e_min)
    v_in = vix.price_at(day, e_min)
    v_out = vix.price_at(day, x_min)
    if s_in is None or not v_in or not v_out:
        return None
    basis = fut_in - s_in
    s_out = fut_out - basis
    step = STEP[inst]
    atm = round(s_in / step) * step
    if mode == "buy":
        right = "CE" if side == "LONG" else "PE"
    else:
        right = "PE" if side == "LONG" else "CE"
    k = atm + (-itm if right == "CE" else itm) * step
    exp = cal.weekly_expiry(day) if inst == "NIFTY" else cal.monthly_expiry(day)
    iv_in = v_in / 100.0 * IV_MULT[inst]
    iv_out = v_out / 100.0 * IV_MULT[inst]
    t_in = t_years(cal, day, e_min, exp, on_min)
    t_out = t_years(cal, day, x_min, exp, on_min)
    lot = LOT[inst]

    def leg(strike, long_leg):
        a = bs_price(s_in, strike, t_in, iv_in, right)
        b = bs_price(s_out, strike, t_out, iv_out, right)
        if long_leg:
            buy, sell = a + slip(a, slip_pct), max(0.05, b - slip(b, slip_pct))
        else:
            sell, buy = max(0.05, a - slip(a, slip_pct)), b + slip(b, slip_pct)
        ch = CHG.round_trip(buy * lot, sell * lot)
        return (sell - buy) * lot, ch, a

    if mode == "buy":
        gross, charges, prem = leg(k, True)
    else:
        gross, charges, prem = leg(k, False)
        if wing:
            kw = k + (-wing if right == "PE" else wing) * step
            g2, c2, _ = leg(kw, True)
            gross += g2
            charges += c2
    return {"premium_in": prem, "premium_out": None, "strike": k, "expiry": exp, "charges": charges,
            "net": gross - charges, "gross": gross}


def simulate(insts, cands, bars, spot, vix, cal, p, rules):
    """Walk the candles of all instruments in time order; one position at a time across them.
    rules: entry_start / entry_end (candle close minute), squareoff, time_stop, be_at_r, max_trades,
    loss_cap (Rs), cooldown (candles), fut_slip_pts, day_from / day_to."""
    # merge candle streams by (day, end)
    stream = []
    for inst in insts:
        cl = cands[inst]
        for i, k in enumerate(cl):
            stream.append((k.day, k.end, inst, i))
    stream.sort()
    trades = []
    busy = (0, 0)
    day_state = {}
    hist_win = 160
    i = 0
    while i < len(stream):
        day, end = stream[i][0], stream[i][1]
        group = []
        while i < len(stream) and stream[i][0] == day and stream[i][1] == end:
            group.append(stream[i])
            i += 1
        if rules.get("day_from") and day < rules["day_from"]:
            continue
        if rules.get("day_to") and day > rules["day_to"]:
            continue
        if (day, end) < busy:
            continue
        if not (rules["entry_start"] <= end <= rules["entry_end"]):
            continue
        st = day_state.setdefault(day, {"n": 0, "pnl": 0.0})
        if st["n"] >= rules["max_trades"] or st["pnl"] <= -rules["loss_cap"]:
            continue
        if rules.get("pause_from") and rules["pause_from"] <= end < rules["pause_to"]:
            continue
        sigs = []
        for _, _, inst, idx in group:
            cl = cands[inst]
            h = cl[max(0, idx - hist_win + 1): idx + 1]
            for s in find_setups(h, p):
                sigs.append((s.score, inst, s))
        if not sigs:
            continue
        sigs.sort(key=lambda x: (-x[0], insts.index(x[1])))
        _, inst, s = sigs[0]
        b = bars[inst]
        r = b.row(day, end)
        if r is None or int(b.minute[r]) != end:
            continue
        fut_in = float(b.o[r]) + (rules["fut_slip_pts"][inst] if s.side == "LONG" else -rules["fut_slip_pts"][inst])
        if (s.side == "LONG" and (fut_in <= s.stop or fut_in >= s.target)) or \
           (s.side == "SHORT" and (fut_in >= s.stop or fut_in <= s.target)):
            continue
        deadline = end + rules["time_stop"] if rules["time_stop"] else None
        plan = ExitPlan(s.side, fut_in, s.stop, s.target, deadline, rules.get("be_at_r", 0.0))
        s_end = b.span[day][1]
        res = None
        j = r
        while j < s_end:
            mm = int(b.minute[j])
            if mm >= rules["squareoff"]:
                res = ("squareoff", float(b.o[j]), mm)
                break
            hit = plan.check_bar(mm, float(b.o[j]), float(b.h[j]), float(b.l[j]), float(b.c[j]))
            if hit:
                res = (hit[0], hit[1], mm + (0 if hit[0] == "stop" and float(b.o[j]) == hit[1] else 1))
                break
            j += 1
        if res is None:
            res = ("eod", float(b.c[s_end - 1]), int(b.minute[s_end - 1]) + 1)
        reason, fut_out, x_min = res
        fut_out_eff = fut_out - (rules["fut_slip_pts"][inst] if s.side == "LONG" else -rules["fut_slip_pts"][inst])
        sgn = 1.0 if s.side == "LONG" else -1.0
        pts = sgn * (fut_out_eff - fut_in)
        opt = option_trade(inst, s.side, day, end, x_min, fut_in, fut_out, spot[inst], vix, cal, rules.get("itm", 0),
                           rules.get("mode", "buy"), rules.get("slip_pct", 0.002), rules.get("on_min", 0.0),
                           rules.get("wing", 0))
        if opt is None:
            continue
        t = {"day": day, "inst": inst, "side": s.side, "kind": s.kind, "level": s.level, "entry_min": end,
             "exit_min": x_min, "reason": reason, "fut_in": fut_in, "fut_out": fut_out, "pts": pts,
             "risk_pts": plan.risk, "rr": s.rr, "net": opt["net"], "gross": opt["gross"],
             "premium_in": opt["premium_in"], "premium_out": opt["premium_out"], "charges": opt["charges"]}
        trades.append(t)
        st["n"] += 1
        st["pnl"] += opt["net"]
        busy = (day, x_min + rules["cooldown"] * rules["candle"])
    return trades


def load_all(data_dir, candle):
    bars = {i: Bars(load(os.path.join(data_dir, i + "_F1.npz")), i) for i in ("NIFTY", "BANKNIFTY")}
    spot = {i: Bars(load(os.path.join(data_dir, i + ".npz")), i) for i in ("NIFTY", "BANKNIFTY")}
    vix = Bars(load(os.path.join(data_dir, "INDIAVIX.npz")), "VIX")
    cands = {i: cached_candles("idx_%s_%d" % (i, candle),
                               lambda i=i: run_engine(bars[i], candle, NSE_START, bin_size=BIN[i]))
             for i in ("NIFTY", "BANKNIFTY")}
    cal = Calendar(bars["NIFTY"].days)
    return bars, spot, vix, cands, cal


DEFAULT_RULES = {"entry_start": 9 * 60 + 30, "entry_end": 14 * 60 + 45, "squareoff": 15 * 60 + 15,
                 "time_stop": 30, "be_at_r": 0.0, "max_trades": 4, "loss_cap": 2000.0, "cooldown": 1,
                 "fut_slip_pts": {"NIFTY": 0.5, "BANKNIFTY": 1.5}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--candle", type=int, default=5)
    ap.add_argument("--set", action="append", default=[], help="setup param key=json")
    ap.add_argument("--rule", action="append", default=[], help="rule key=json")
    ap.add_argument("--insts", default="NIFTY,BANKNIFTY")
    args = ap.parse_args()
    t0 = time.time()
    bars, spot, vix, cands, cal = load_all(args.data, args.candle)
    print("loaded in %.1fs: candles %s" % (time.time() - t0, {k: len(v) for k, v in cands.items()}))
    p = dict(DEFAULT_SETUP)
    for kv in args.set:
        k, v = kv.split("=", 1)
        p[k] = json.loads(v)
    rules = dict(DEFAULT_RULES, candle=args.candle)
    for kv in args.rule:
        k, v = kv.split("=", 1)
        rules[k] = json.loads(v)
    insts = args.insts.split(",")
    trades = simulate(insts, cands, bars, spot, vix, cal, p, rules)
    print("ALL   ", fmt_stats(stats(trades)))
    print("PTS   ", fmt_stats(stats(trades, "pts"), "pts"))
    for y, s in by_year(trades).items():
        print("  %d" % y, fmt_stats(s))
    for inst in insts:
        print(inst, fmt_stats(stats([t for t in trades if t["inst"] == inst])))
    for kind in ("responsive", "initiative"):
        print(kind, fmt_stats(stats([t for t in trades if t["kind"] == kind])))


if __name__ == "__main__":
    main()
