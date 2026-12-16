"""
research/final_bt.py - backtest of the three Dhan Cloud strategies AS CONFIGURED: it reads each strategy file's
CONFIG and takes every decision with the rules.py functions the live code and its replay mode call (momentum
signal, cross-index confirmation, premium stop / target cut to the day's loss budget, 1-minute bar exits, the
stock score / top 5 / market filter / pick / trade). Not uploaded to Dhan Cloud.

Data (research/build_datasets.py): 1-minute bars of a public NSE / MCX archive in OF_DATA; the 5-minute candles
and the stock feature panel (research/stock_panel.py) cached in OF_CACHE.

Options: the archive has no option prices, so premiums are Black-Scholes on the future / spot every minute:
  NIFTY      IV = 0.86 x India VIX (calibrated on weekly ATM premiums), nights worth 125 trading minutes of
             variance, the nearest weekly expiry after today, slippage 0.15 % of premium (min Rs 0.05) a side
  CRUDEOILM  IV = 1.1 x 20-day realised vol, expiry the ~17th with >= 2 trading days left, the evening session
             worth 65 % of a day's variance, slippage 0.3 % (min Rs 0.30) a side
Charges: ofcore.CHARGE_RATES (Dhan brokerage + STT / CTT, exchange, SEBI, stamp, GST) on every order.

    OF_DATA=... OF_CACHE=... python research/final_bt.py [index] [crude] [stocks]
"""

import math
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [ROOT, HERE]

import crude_options as CR  # noqa: E402
import index_options as IX  # noqa: E402
import stock_selector as SS  # noqa: E402
import crude_bt as CB  # noqa: E402
import index_bt as IB  # noqa: E402
from data import int_day, to_minute, us_dst  # noqa: E402
from ofcore import CHARGE_RATES, Charges, bs_price  # noqa: E402
from rules import (candle_flow, confirm_ok, flow_signal, in_windows, market_side, momentum_setup,  # noqa: E402
                   option_right, parse_windows, premium_bar_exit, premium_plan, slip_price, stock_candidates, trade_budget,
                   stock_pick, stock_trade, summarize)
from stock_bt import Panel  # noqa: E402

DATA = os.environ.get("OF_DATA", "")
CACHE = os.environ.get("OF_CACHE", "")

CHG_OPT = Charges(CHARGE_RATES["NSE_OPT"])
CHG_MCX = Charges(CHARGE_RATES["MCX_OPT"])
CHG_EQ = Charges(CHARGE_RATES["NSE_EQ_INTRADAY"])

INDEX_IV_MULT = {"NIFTY": 0.86, "BANKNIFTY": 1.30}
INDEX_NIGHT_MINUTES = 125.0
INDEX_SPLIT, CRUDE_SPLIT, STOCK_SPLIT = 20220101, 20210101, 20220701


# ----------------------------------------------------------------------------- report
def row(label, trades):
    s = summarize(trades)
    if not s.get("trades"):
        return "| %s | 0 | | | | | | | |" % label
    payoff = s["avg_win"] / -s["avg_loss"] if s["avg_loss"] < 0 else float("inf")
    return ("| %s | %d | %.1f%% | %+.0f / %+.0f (%.2f) | %.2f | %+.0f | %+.1f (SE %.1f) | %.0f | %.0f%% |"
            % (label, s["trades"], s["win_pct"], s["avg_win"], s["avg_loss"], payoff, s["pf"], s["net"],
               s["per_trade"], s["se"], s["max_dd"], s["win_days_pct"]))


def table(title, parts):
    print("\n#### %s\n" % title)
    print("| sample | trades | win | avg win / avg loss (payoff) | PF | net Rs | Rs a trade | max DD Rs | days up |")
    print("|---|---|---|---|---|---|---|---|---|")
    for label, trades in parts:
        print(row(label, trades))


def split_parts(trades, split, extra=()):
    parts = [("all", trades), ("in-sample (< %s)" % split, [t for t in trades if t["day"] < split]),
             ("out-of-sample (>= %s)" % split, [t for t in trades if t["day"] >= split])]
    years = sorted({t["day"] // 10000 for t in trades})
    parts += [("%d" % y, [t for t in trades if t["day"] // 10000 == y]) for y in years]
    return parts + list(extra)


def exits(trades):
    out = {}
    for t in trades:
        out[t["reason"]] = out.get(t["reason"], 0) + 1
    return ", ".join("%s %d" % kv for kv in sorted(out.items(), key=lambda kv: -kv[1]))


# ----------------------------------------------------------------------------- index options
def index_flows(cands):
    """(day, end) -> candle_flow of the session up to that candle (what live confirmation reads)."""
    out, day, ses = {}, None, []
    for k in cands:
        if k.day != day:
            day, ses = k.day, []
        ses.append(k)
        out[(k.day, k.end)] = candle_flow(ses)
    return out


def index_trade(name, side, day, end, budget, mode, bars, spot, vix, cal):
    """One option trade priced minute by minute from the future (Black-Scholes, VIX-based IV)."""
    b, sp = bars[name], spot[name]
    r = b.row(day, end)
    s_in = sp.open_at(day, end)
    v_in = vix.price_at(day, end)
    if r is None or int(b.minute[r]) != end or s_in is None or not v_in:
        return None, "no data"
    basis = float(b.o[r]) - s_in
    step = IB.STEP[name]
    strike = round(s_in / step) * step
    right = option_right(side, mode)
    short = mode == "SELL"
    exp = cal.weekly_expiry(day) if name == "NIFTY" else cal.monthly_expiry(day)
    mult = INDEX_IV_MULT[name]

    def price(m, fut):
        v = vix.price_at(day, m) or v_in
        return bs_price(fut - basis, strike, IB.t_years(cal, day, m, exp, INDEX_NIGHT_MINUTES), v / 100.0 * mult,
                        right)
    p0 = price(end, float(b.o[r]))
    fill = slip_price(p0, IX.REPLAY_SLIPPAGE_PCT / 100.0, IX.REPLAY_SLIPPAGE_MIN, not short)
    qty = int(IX.LOTS) * IB.LOT[name]
    est = CHG_OPT.round_trip(fill * qty, fill * qty)
    stop, target, why = premium_plan(fill, short, IX.TARGET_PCT / 100.0, IX.STOP_PCT / 100.0,
                                     IX.MIN_STOP_PCT / 100.0, budget, qty, est, 0.05)
    if stop is None:
        return None, "budget too small for the stop"
    squareoff = to_minute(IX.SQUARE_OFF_TIME)
    deadline = end + int(IX.TIME_STOP_MINUTES)
    s_end = b.span[day][1]
    res = None
    for j in range(r, s_end):
        m = int(b.minute[j])
        o = price(m, float(b.o[j]))
        if m >= squareoff or m >= deadline:
            res = ("time stop" if m >= deadline and m < squareoff else "EOD square-off", o, m)
            break
        ext = (o, price(m + 1, float(b.h[j])), price(m + 1, float(b.l[j])), price(m + 1, float(b.c[j])))
        hit = premium_bar_exit(o, max(ext), min(ext), short, stop, target)
        if hit:
            res = (hit[0], hit[1], m + 1)
            break
    if res is None:
        m = int(b.minute[s_end - 1]) + 1
        res = ("end of data", price(m, float(b.c[s_end - 1])), m)
    reason, px, xm = res
    out = slip_price(px, IX.REPLAY_SLIPPAGE_PCT / 100.0, IX.REPLAY_SLIPPAGE_MIN, short)
    if short:
        gross, ch = (fill - out) * qty, CHG_OPT.round_trip(out * qty, fill * qty)
    else:
        gross, ch = (out - fill) * qty, CHG_OPT.round_trip(fill * qty, out * qty)
    return {"day": day, "inst": name, "side": side, "right": right, "entry_min": end, "exit_min": xm,
            "reason": reason, "entry": fill, "exit": out, "gross": gross, "charges": ch, "net": gross - ch}, ""


def index_run(data, names=None, mode=None, confirm=True):
    bars, spot, vix, cands, cal = data
    names = list(names or IX.TRADE_UNDERLYINGS)
    mode = (mode or IX.OPTION_MODE).upper()
    p = momentum_setup(IX.M_Z_MIN, IX.M_Z_MAX, IX.M_SLOPE_MIN, IX.M_CVD_MIN, IX.M_OR_BREAK, IX.M_DELTA_MIN,
                       IX.M_SLOPE_CANDLES)
    flows = {n: index_flows(cands[n]) for n in cands}
    e0, e1 = to_minute(IX.ENTRY_START), to_minute(IX.ENTRY_END)
    cap = float(IX.DAILY_LOSS_CAP)
    stream = sorted((k.day, k.end, n, i) for n in names for i, k in enumerate(cands[n]))
    trades, busy, nday, pday, skipped = [], (0, 0), {}, {}, {}
    for day, end, name, i in stream:
        if (day, end) < busy or not (e0 <= end <= e1):
            continue
        if nday.get(day, 0) >= int(IX.MAX_ENTRIES_PER_DAY) or pday.get(day, 0.0) <= -cap:
            continue
        sig, _ = flow_signal(cands[name][max(0, i - 159):i + 1], p)
        if sig is None:
            continue
        partner = (IX.CONFIRM_WITH or {}).get(name)
        if confirm and partner and not confirm_ok(sig.side, flows[partner].get((day, end)),
                                                  float(IX.CONFIRM_Z_MIN), float(IX.CONFIRM_CVD_MIN)):
            continue
        t, why = index_trade(name, sig.side, day, end, trade_budget(cap + pday.get(day, 0.0), IX.MAX_RISK_PER_TRADE),
                             mode, bars, spot, vix, cal)
        if t is None:
            skipped[why] = skipped.get(why, 0) + 1
            continue
        trades.append(t)
        nday[day] = nday.get(day, 0) + 1
        pday[day] = pday.get(day, 0.0) + t["net"]
        busy = (day, t["exit_min"] + int(IX.COOLDOWN_MINUTES))
    return trades, skipped


def index_report():
    t0 = time.time()
    data = IB.load_all(DATA, int(IX.CANDLE_MINUTES))
    print("\n### Index options (%s, %s, confirmed by %s) - data loaded in %.0f s" % (
        "+".join(IX.TRADE_UNDERLYINGS), IX.OPTION_MODE, IX.CONFIRM_WITH, time.time() - t0))
    base, skipped = index_run(data)
    table("As configured: %s %s ATM, target %g%% / stop %g%% of premium, time stop %g min"
          % ("+".join(IX.TRADE_UNDERLYINGS), IX.OPTION_MODE, IX.TARGET_PCT, IX.STOP_PCT, IX.TIME_STOP_MINUTES),
          split_parts(base, INDEX_SPLIT, [("LONG signals (PE sold)", [t for t in base if t["side"] == "LONG"]),
                                          ("SHORT signals (CE sold)", [t for t in base if t["side"] == "SHORT"])]))
    print("\nExits: %s. Not taken (stop budget): %s" % (exits(base), skipped or "none"))
    variants = [("NIFTY without the BANKNIFTY confirmation", index_run(data, confirm=False)[0]),
                ("NIFTY, options BOUGHT instead of sold", index_run(data, mode="BUY")[0]),
                ("BANKNIFTY traded too (confirmed by NIFTY)", index_run(data, names=["NIFTY", "BANKNIFTY"])[0])]
    for title, tr in variants:
        table("Variant: " + title, split_parts(tr, INDEX_SPLIT)[:3])
    bn = [t for t in variants[2][1] if t["inst"] == "BANKNIFTY"]
    table("Variant detail: the BANKNIFTY trades alone", split_parts(bn, INDEX_SPLIT)[:3])


# ----------------------------------------------------------------------------- crude options
def crude_trade(side, day, end, budget, mode, mins, cal, vol):
    d = int_day(day)
    fb = mins.get(end)
    if fb is None or not vol:
        return None, "no data"
    right = option_right(side, mode)
    short = mode == "SELL"
    f0 = fb[0]
    strike = round(f0 / 50.0) * 50.0
    exp = cal.option_expiry(day, int(CR.OPTION_MIN_TRADING_DAYS))
    iv = vol * float(CR.REPLAY_IV_MULT)
    close_min = 23 * 60 + 30 if us_dst(d) else 23 * 60 + 55
    s0 = to_minute(CR.SESSION_START)

    def price(m, f):
        left = max(0, close_min - m) / float(close_min - s0)
        return bs_price(f, strike, (cal.days_between(day, exp) + 0.65 * left) / 252.0, iv, right)
    p0 = price(end, f0)
    fill = slip_price(p0, CR.REPLAY_SLIPPAGE_PCT / 100.0, CR.REPLAY_SLIPPAGE_MIN, not short)
    units = int(CR.LOTS) * int(CR.UNITS_PER_LOT)
    est = CHG_MCX.round_trip(fill * units, fill * units)
    stop, target, _ = premium_plan(fill, short, CR.TARGET_PCT / 100.0, CR.STOP_PCT / 100.0, CR.MIN_STOP_PCT / 100.0,
                                   budget, units, est, 0.1)
    if stop is None:
        return None, "budget too small for the stop"
    squareoff = to_minute(CR.SQUARE_OFF_TIME)
    deadline = end + int(CR.TIME_STOP_MINUTES)
    res, last = None, None
    for m in sorted(x for x in mins if x >= end):
        o_, h_, l_, c_ = mins[m]
        o = price(m, o_)
        last = (m, price(m + 1, c_))
        if m >= squareoff or m >= deadline:
            res = ("time stop" if m < squareoff else "EOD square-off", o, m)
            break
        ext = (o, price(m + 1, h_), price(m + 1, l_), last[1])
        hit = premium_bar_exit(o, max(ext), min(ext), short, stop, target)
        if hit:
            res = (hit[0], hit[1], m + 1)
            break
    if res is None:
        res = ("end of data", last[1], last[0] + 1)
    reason, px, xm = res
    out = slip_price(px, CR.REPLAY_SLIPPAGE_PCT / 100.0, CR.REPLAY_SLIPPAGE_MIN, short)
    if short:
        gross, ch = (fill - out) * units, CHG_MCX.round_trip(out * units, fill * units)
    else:
        gross, ch = (out - fill) * units, CHG_MCX.round_trip(fill * units, out * units)
    return {"day": day, "side": side, "right": right, "entry_min": end, "exit_min": xm, "reason": reason,
            "entry": fill, "exit": out, "gross": gross, "charges": ch, "net": gross - ch}, ""


def crude_run(data, mode=None, eia=True):
    b, cands, cal, rv, full = data
    mode = (mode or CR.OPTION_MODE).upper()
    p = momentum_setup(CR.M_Z_MIN, CR.M_Z_MAX, CR.M_SLOPE_MIN, CR.M_CVD_MIN, CR.M_OR_BREAK, CR.M_DELTA_MIN,
                       CR.M_SLOPE_CANDLES, stop_mode="candle", stop_buf_atr=0.15, stop_min_atr=0.4, stop_max_atr=1.6)
    windows = parse_windows(CR.EIA_BLACKOUT)
    e0, e1 = to_minute(CR.ENTRY_START), to_minute(CR.ENTRY_END)
    cap = float(CR.DAILY_LOSS_CAP)
    mins_of = {}
    trades, busy, nday, pday, skipped = [], (0, 0), {}, {}, {}
    for i, k in enumerate(cands):
        day, end = k.day, k.end
        if day not in full or (day, end) < busy or not (e0 <= end <= e1):
            continue
        if eia and int_day(day).weekday() == int(CR.EIA_WEEKDAY) and in_windows(end, windows):
            continue
        if nday.get(day, 0) >= int(CR.MAX_ENTRIES_PER_DAY) or pday.get(day, 0.0) <= -cap:
            continue
        sig, _ = flow_signal(cands[max(0, i - 199):i + 1], p)
        if sig is None:
            continue
        if day not in mins_of:
            s0, s1 = b.span[day]
            mins_of[day] = {int(b.minute[j]): (float(b.o[j]), float(b.h[j]), float(b.l[j]), float(b.c[j]))
                            for j in range(s0, s1)}
        t, why = crude_trade(sig.side, day, end, cap + pday.get(day, 0.0), mode, mins_of[day], cal, rv.get(day))
        if t is None:
            skipped[why] = skipped.get(why, 0) + 1
            continue
        trades.append(t)
        nday[day] = nday.get(day, 0) + 1
        pday[day] = pday.get(day, 0.0) + t["net"]
        busy = (day, t["exit_min"] + int(CR.COOLDOWN_MINUTES))
    return trades, skipped


def crude_report():
    t0 = time.time()
    data = CB.load_all(DATA, int(CR.CANDLE_MINUTES))
    print("\n### Crude options (CRUDEOIL flow, CRUDEOILM %s) - data loaded in %.0f s" % (CR.OPTION_MODE,
                                                                                       time.time() - t0))
    base, skipped = crude_run(data)
    table("As configured: %s ATM CRUDEOILM, target %g%% / stop %g%%, time stop %g min, EIA blackout %s"
          % (CR.OPTION_MODE, CR.TARGET_PCT, CR.STOP_PCT, CR.TIME_STOP_MINUTES, CR.EIA_BLACKOUT),
          split_parts(base, CRUDE_SPLIT))
    print("\nExits: %s. Not taken: %s" % (exits(base), skipped or "none"))
    other = "SELL" if CR.OPTION_MODE.upper() == "BUY" else "BUY"
    table("Variant: options %s" % ("SOLD" if other == "SELL" else "BOUGHT"),
          split_parts(crude_run(data, mode=other)[0], CRUDE_SPLIT)[:3])


# ----------------------------------------------------------------------------- stocks
def stock_run(P, market=None, against=False, target_r=None):
    cp = to_minute(SS.CHECKPOINT_TIME)
    ci = P.cps.index(cp)
    sq = to_minute(SS.SQUARE_OFF_TIME)
    F, feats = P.F, P.feats
    mode = market or SS.MARKET_FILTER
    tr = float(SS.TARGET_R if target_r is None else target_r)
    trades = []
    for di in range(len(P.days)):
        X = P.X[:, di, ci, :]
        rows = [None if np.isnan(X[s, F["vwap_atr"]]) else {f: float(X[s, F[f]]) for f in feats}
                for s in range(X.shape[0])]
        if sum(1 for r in rows if r is not None) < 10:
            continue
        bull, bear, _ = stock_candidates(rows, SS.COMPONENTS, int(SS.TOP_N), float(SS.MIN_TURNOVER),
                                         bool(SS.ALIGN), max_vwap_atr=float(SS.MAX_VWAP_ATR))
        allowed, breadth = market_side(rows, mode)
        if against and allowed in ("LONG", "SHORT"):
            allowed = "SHORT" if allowed == "LONG" else "LONG"
        for side in SS.TRADE_SIDES:
            if allowed is not None and side != allowed:
                continue
            i = stock_pick(rows, bull if side == "LONG" else bear, SS.PICK_RULE)
            if i is None:
                continue
            po, ph, pl, pc = P.PO[i, di], P.PH[i, di], P.PL[i, di], P.PC[i, di]
            ok = ~np.isnan(po)
            m = (P.m0 + np.arange(len(po)))[ok]
            atr = rows[i]["atr_pct"] * rows[i]["close"]
            t = stock_trade(m, po[ok].astype(float), ph[ok].astype(float), pl[ok].astype(float), pc[ok].astype(float),
                            cp, side, atr, float(SS.STOP_ATR), float(SS.RISK_PER_TRADE),
                            float(SS.MAX_EXPOSURE_PER_STOCK), float(SS.REPLAY_SLIPPAGE_PCT) / 100.0, sq, CHG_EQ, tr)
            if t is None:
                continue
            t.update({"day": int(P.days[di]), "stock": P.names[i], "breadth": breadth})
            trades.append(t)
    return trades


def stock_report():
    t0 = time.time()
    P = Panel(os.path.join(CACHE, "stock_panel.npz"))
    print("\n### Stocks (%d F&O stocks, %d sessions %s..%s) - panel loaded in %.0f s" % (
        len(P.names), len(P.days), P.days[0], P.days[-1], time.time() - t0))
    base = stock_run(P)
    table("As configured: score top %d at %s, market filter %s, stop %.1f x ATR, risk Rs %.0f, at most Rs %.0f, "
          "square-off %s" % (SS.TOP_N, SS.CHECKPOINT_TIME, SS.MARKET_FILTER, SS.STOP_ATR, SS.RISK_PER_TRADE,
                             SS.MAX_EXPOSURE_PER_STOCK, SS.SQUARE_OFF_TIME),
          split_parts(base, STOCK_SPLIT, [("LONG (bullish pick)", [t for t in base if t["side"] == "LONG"]),
                                          ("SHORT (bearish pick)", [t for t in base if t["side"] == "SHORT"])]))
    print("\nExits: %s. Average R %+.2f, median hold to %s" % (
        exits(base), float(np.mean([t["r"] for t in base])) if base else 0.0,
        "%02d:%02d" % divmod(int(np.median([t["exit_min"] for t in base])), 60) if base else "-"))
    for title, tr in (("no market filter (both picks every day)", stock_run(P, market="off")),
                      ("control: trading AGAINST the market filter", stock_run(P, against=True)),
                      ("a 1R profit target (win rate up, profit down)", stock_run(P, target_r=1.0))):
        table("Variant: " + title, split_parts(tr, STOCK_SPLIT)[:3])


if __name__ == "__main__":
    if not (DATA and CACHE):
        sys.exit("set OF_DATA (research/build_datasets.py output) and OF_CACHE (candles / stock panel cache)")
    which = sys.argv[1:] or ["index", "crude", "stocks"]
    for w in which:
        {"index": index_report, "crude": crude_report, "stocks": stock_report}[w]()
