"""
tests/test_rules.py - the pure trading rules (rules.py) the live strategies, their replay mode and the offline
backtest share; and, when the research data is present (OF_DATA / OF_CACHE), a check that the live stock
features equal the features the stock backtest was run on.

    python -m pytest -q tests/test_rules.py
    OF_DATA=/path/to/data OF_CACHE=/path/to/cache python -m pytest -q tests/test_rules.py
"""

import math
import os
import sys
import types

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ofcore import CHARGE_RATES, Charges  # noqa: E402
from rules import (StockState, bvc_delta, candle_flow, confirm_ok, day_groups, in_windows,  # noqa: E402
                   market_side, momentum_setup, option_right, parse_windows, premium_bar_exit, premium_plan,
                   price_bar_exit, slip_price, stock_candidates, stock_features, stock_pick, stock_pick_order,
                   stock_size, stock_trade, summarize, summary_line, tick_round, zscores)


# ----------------------------------------------------------------------------- small helpers
def test_tick_round():
    assert tick_round(100.03, 0.05) == 100.05
    assert tick_round(100.03, 0.05, "down") == 100.0
    assert tick_round(100.01, 0.05, "up") == 100.05
    assert tick_round(100.05, 0.05, "up") == 100.05          # already on a tick: unchanged
    assert tick_round(100.05, 0.05, "down") == 100.05
    assert tick_round(5203.4, 1.0) == 5203.0
    assert tick_round(12.345, 0) == 12.35 or tick_round(12.345, 0) == 12.34


def test_option_right():
    assert option_right("LONG", "SELL") == "PE"
    assert option_right("SHORT", "SELL") == "CE"
    assert option_right("LONG", "BUY") == "CE"
    assert option_right("SHORT", "buy") == "PE"


def test_windows():
    assert parse_windows("19:45-21:30, 12:00-12:30") == [(1185, 1290), (720, 750)]
    assert parse_windows("") == [] and parse_windows(None) == []
    assert in_windows(1185, [(1185, 1290)]) and not in_windows(1290, [(1185, 1290)])
    for bad in ("21:00-19:00", "abc", "19:45", "25:00-26:00"):
        with pytest.raises(ValueError):
            parse_windows(bad)


def test_confirm_ok_and_candle_flow():
    assert confirm_ok("LONG", (0.5, 0.10))
    assert not confirm_ok("LONG", (-0.1, 0.10))
    assert not confirm_ok("LONG", (0.5, -0.01))
    assert confirm_ok("SHORT", (-0.5, -0.10))
    assert not confirm_ok("SHORT", (-0.5, -0.10), z_min=1.0)
    assert not confirm_ok("LONG", None)
    k = lambda day, c, vwap, sd, cvd, v: types.SimpleNamespace(day=day, c=c, vwap=vwap, sd=sd, cvd=cvd, v=v)
    hist = [k(1, 99, 99, 1, 0, 500), k(2, 100, 100, 2, 0, 1000), k(2, 104, 101, 2, 300, 1000)]
    z, cv = candle_flow(hist)
    assert z == pytest.approx(1.5) and cv == pytest.approx(300 / 2000)     # only today's volume counts
    assert candle_flow([]) is None
    assert candle_flow([k(1, 100, None, 0, 0, 1)]) is None


def test_momentum_setup_parameters():
    p = momentum_setup(1.0, 2.0, 0.3, 0.05, True, 0.0)
    assert p["momentum"] and not p["responsive"] and not p["initiative"]
    assert (p["m_z_min"], p["m_z_max"], p["m_slope_min"], p["m_cvd_min"], p["m_or_break"]) == (1.0, 2.0, 0.3, 0.05,
                                                                                                True)


# ----------------------------------------------------------------------------- option premium exits
def test_premium_plan_short_and_long():
    stop, target, note = premium_plan(100.0, True, 0.25, 0.25, 0.10, 2000.0, 65, 60.0, 0.05)
    assert (stop, target) == (125.0, 75.0) and "25% of premium" in note
    stop, target, _ = premium_plan(100.0, False, 0.25, 0.25, 0.10, 2000.0, 65, 60.0, 0.05)
    assert (stop, target) == (75.0, 125.0)
    stop, target, _ = premium_plan(100.0, True, 0.25, 0.25, 0.10, None, 65, 60.0, 0.05)
    assert stop == 125.0                                      # no budget: no clamp


def test_premium_plan_budget_clamp_and_floor():
    # (1000 - 60) / 65 = 14.46 points of room < 25 -> stop at 114.45 (rounded towards the fill)
    stop, target, note = premium_plan(100.0, True, 0.25, 0.25, 0.10, 1000.0, 65, 60.0, 0.05)
    assert stop == 114.45 and target == 75.0 and "daily budget Rs 1000" in note
    stop, _, _ = premium_plan(100.0, False, 0.25, 0.25, 0.10, 1000.0, 65, 60.0, 0.05)
    assert stop == 85.55
    # (600 - 60) / 65 = 8.3 points < the 10 % floor -> no trade
    stop, target, why = premium_plan(100.0, True, 0.25, 0.25, 0.10, 600.0, 65, 60.0, 0.05)
    assert stop is None and target is None and "tighter than 10%" in why
    stop, _, why = premium_plan(100.0, True, 0.25, 0.25, 0.10, 50.0, 65, 60.0, 0.05)
    assert stop is None                                       # budget below the charges


def test_premium_bar_exit():
    # sold option: stop above, target below
    assert premium_bar_exit(126, 127, 120, True, 125, 75) == ("stop", 126)       # gap through the stop
    assert premium_bar_exit(74, 80, 70, True, 125, 75) == ("target", 74)
    assert premium_bar_exit(100, 126, 74, True, 125, 75) == ("stop", 125)       # both touched: stop first
    assert premium_bar_exit(100, 110, 74, True, 125, 75) == ("target", 75)
    assert premium_bar_exit(100, 110, 80, True, 125, 75) is None
    # bought option: stop below, target above
    assert premium_bar_exit(74, 80, 70, False, 75, 125) == ("stop", 74)
    assert premium_bar_exit(126, 130, 120, False, 75, 125) == ("target", 126)
    assert premium_bar_exit(100, 126, 74, False, 75, 125) == ("stop", 75)
    assert premium_bar_exit(100, 126, 80, False, 75, 125) == ("target", 125)


def test_slip_price():
    assert slip_price(100.0, 0.001, 0.05, True) == pytest.approx(100.1)
    assert slip_price(100.0, 0.001, 0.05, False) == pytest.approx(99.9)
    assert slip_price(10.0, 0.001, 0.05, True) == pytest.approx(10.05)          # the floor
    assert slip_price(0.05, 0.01, 0.05, False) == 0.05                          # never below one tick


# ----------------------------------------------------------------------------- stocks: sizing and exits
def test_stock_size():
    assert stock_size(1000.0, "LONG", 20.0, 0.4, 750.0, 125000.0) == (93, 992.0)    # 750 / 8 = 93.75
    assert stock_size(1000.0, "SHORT", 20.0, 0.4, 750.0, 125000.0) == (93, 1008.0)
    assert stock_size(100.0, "LONG", 1.0, 0.4, 750.0, 125000.0)[0] == 1250          # exposure cap binds
    assert stock_size(100.0, "LONG", 0.0, 0.4, 750.0, 125000.0) == (0, None)
    assert stock_size(200000.0, "LONG", 2000.0, 0.4, 750.0, 125000.0)[0] == 0       # not one share fits


def test_price_bar_exit():
    assert price_bar_exit(985, 990, 980, "LONG", 990) == ("stop", 985)
    assert price_bar_exit(1000, 1005, 989, "LONG", 990) == ("stop", 990)
    assert price_bar_exit(1000, 1021, 995, "LONG", 990, 1020) == ("target", 1020)
    assert price_bar_exit(1025, 1030, 1022, "LONG", 990, 1020) == ("target", 1025)
    assert price_bar_exit(1000, 1021, 989, "LONG", 990, 1020) == ("stop", 990)    # stop first
    assert price_bar_exit(1000, 1005, 995, "LONG", 990) is None
    assert price_bar_exit(1015, 1020, 1010, "SHORT", 1010) == ("stop", 1015)
    assert price_bar_exit(1000, 1011, 995, "SHORT", 1010) == ("stop", 1010)
    assert price_bar_exit(1000, 1005, 979, "SHORT", 1010, 980) == ("target", 980)
    assert price_bar_exit(975, 978, 970, "SHORT", 1010, 980) == ("target", 975)


# ----------------------------------------------------------------------------- stocks: selection
def rows10():
    rows = []
    for i in range(10):
        x = i - 4.5
        rows.append({"vwap_atr": x, "cvd_share": x / 10, "ret_open": x / 100, "slope30": x / 10, "turnover": 5e8,
                     "rvol": 1.0 + i / 10, "close": 100.0})
    return rows


COMPS = ["vwap_atr", "cvd_share", "ret_open", "slope30"]


def test_zscores():
    z = zscores([1, 2, 3, 4, 5, 6, float("nan")])
    assert np.isnan(z[-1]) and z[:6].mean() == pytest.approx(0.0) and z[:6].std() == pytest.approx(1.0)
    assert np.isnan(zscores([1, 2, 3])).all()                  # too few values: no z-scores


def test_stock_candidates_top_lists():
    rows = rows10()
    bull, bear, comp = stock_candidates(rows, COMPS, top=5, min_turnover=2e8)
    assert [i for _, i in bull] == [9, 8, 7, 6, 5]
    assert [i for _, i in bear] == [0, 1, 2, 3, 4]
    assert all(s > 0 for s, _ in bull + bear)
    assert comp[9] > 0 > comp[0]


def test_stock_candidates_filters():
    rows = rows10()
    rows[9]["turnover"] = 1e7                                  # too little turnover
    bull, _, _ = stock_candidates(rows, COMPS, top=5, min_turnover=2e8)
    assert 9 not in [i for _, i in bull]
    rows = rows10()
    rows[8]["cvd_share"] = -0.01                               # price up but the delta is not
    bull, _, _ = stock_candidates(rows, COMPS, top=5, min_turnover=2e8, align=True)
    assert 8 not in [i for _, i in bull]
    bull, _, _ = stock_candidates(rows, COMPS, top=5, min_turnover=2e8, align=False)
    assert 8 in [i for _, i in bull]
    rows = rows10()
    bull, bear, _ = stock_candidates(rows, COMPS, top=5, min_turnover=2e8, max_vwap_atr=4.0)
    assert 9 not in [i for _, i in bull] and 0 not in [i for _, i in bear]   # stretched 4.5 ATR from VWAP
    rows = rows10()
    rows[3] = None
    bull, bear, comp = stock_candidates(rows, COMPS, top=5, min_turnover=2e8)
    assert 3 not in [i for _, i in bear] and np.isnan(comp[3])
    bull, _, _ = stock_candidates(rows10(), COMPS, top=2, min_turnover=2e8)
    assert [i for _, i in bull] == [9, 8]


def test_stock_pick_order_rules():
    rows = [{"cvd_share": 0.1, "rvol": 1.0, "vwap_atr": 2.0}, {"cvd_share": -0.3, "rvol": float("nan"), "vwap_atr": 0.5},
            {"cvd_share": 0.2, "rvol": 3.0, "vwap_atr": -1.0}]
    lst = [(2.0, 0), (1.5, 1), (1.0, 2)]
    assert stock_pick_order(rows, lst, "score") == [0, 1, 2]
    assert stock_pick_order(rows, lst, "cvd") == [1, 2, 0]
    assert stock_pick_order(rows, lst, "rvol") == [2, 0, 1]
    assert stock_pick_order(rows, lst, "least_extended") == [1, 2, 0]
    assert stock_pick(rows, lst, "cvd") == 1
    assert stock_pick(rows, [], "score") is None
    with pytest.raises(ValueError):
        stock_pick_order(rows, lst, "random")


def test_market_side():
    rows = [{"ret_open": 0.01}, {"ret_open": 0.02}, {"ret_open": -0.005}, None]
    assert market_side(rows) == ("LONG", 0.01)
    side, br = market_side([{"ret_open": -0.01}, {"ret_open": -0.02}, {"ret_open": 0.005}])
    assert side == "SHORT" and br == -0.01
    assert market_side(rows, "off") == (None, 0.01)
    assert market_side([{"ret_open": 0.0}])[0] == "NONE"
    side, br = market_side([])
    assert side == "NONE" and math.isnan(br)
    with pytest.raises(ValueError):
        market_side(rows, "nifty")


# ----------------------------------------------------------------------------- stocks: features and state
def session(base, n=375, start=555, wiggle=0.0, vol=1000.0):
    k = np.arange(n)
    m = start + k
    c = base + 0.01 * k + wiggle * (k % 2)
    o = np.concatenate([[base], c[:-1]])
    return m, o, np.maximum(o, c) + 0.5, np.minimum(o, c) - 0.5, c, np.full(n, vol)


def test_stock_state_history_rules():
    st = StockState(690)
    assert st.atr() is None and st.sigma() is None
    for d in range(4):
        st.add_day(*session(100.0 + d))
    assert st.atr() is None                                    # needs 5 full sessions
    st.add_day(*session(104.0))
    assert st.atr() == pytest.approx(4.74)                     # every true range: 104.24 + d - (99.5 + d)
    assert st.sigma() == pytest.approx(0.0)                    # constant 1-minute changes
    assert st.cum_hist[-1] == 135 * 1000.0                     # bars ending by 11:30: 09:15 .. 11:29
    assert st.prev_close == pytest.approx(104.0 + 3.74)
    st.add_day(*session(110.0, n=100))                         # a short (half) session: only the close counts
    assert st.sessions == 5 and len(st.trs) == 5 and st.prev_close == pytest.approx(110.99)


def test_stock_features_none_without_history():
    m, o, h, l, c, v = session(100.0)
    assert stock_features(m, o, h, l, c, v, 690, None, 4.0, 0.1) is None
    assert stock_features(m, o, h, l, c, v, 690, 99.0, None, 0.1) is None
    assert stock_features(m, o, h, l, c, v, 690, 99.0, 4.0, 0.0) is None
    assert stock_features(m, o, h, l, c, v, 555, 99.0, 4.0, 0.1) is None      # no bar has ended yet


def test_stock_features_values():
    m, o, h, l, c, v = session(100.0, wiggle=0.02)
    f = stock_features(m, o, h, l, c, v, 690, 99.0, 4.0, 0.05, cum_hist=[100000.0, 135000.0, 170000.0])
    idx = 134                                                  # the bar 11:29-11:30
    assert f["close"] == pytest.approx(c[idx])
    assert f["ret_pc"] == pytest.approx(c[idx] / 99.0 - 1)
    assert f["ret_open"] == pytest.approx(c[idx] / o[0] - 1)
    tp = (h + l + c) / 3
    vw = float(np.sum(tp[:idx + 1] * v[:idx + 1]) / np.sum(v[:idx + 1]))
    assert f["vwap"] == pytest.approx(vw) and f["vwap_atr"] == pytest.approx((c[idx] - vw) / 4.0)
    assert f["rvol"] == pytest.approx(135000.0 / 135000.0)
    assert f["or_pos"] == 1.0 and f["cvd_share"] > 0           # a steady climb: above the opening range, buyers
    assert f["turnover"] == pytest.approx(float(np.sum(tp[:idx + 1] * v[:idx + 1])))


def test_bvc_delta_signs():
    o = np.array([100.0, 100.0, 101.0])
    c = np.array([100.0, 101.0, 100.5])
    d = bvc_delta(o, c, np.array([10.0, 10.0, 10.0]), 0.5)
    assert d[0] == 0.0 and d[1] > 0 > d[2] and abs(d[1]) <= 10
    assert not bvc_delta(o, c, np.array([10.0, 10.0, 10.0]), 0.0).any()


def test_day_groups():
    bars = [(20261210, 554, 1, 1, 1, 1, 5), (20261210, 555, 1, 2, 0.5, 1.5, 10), (20261210, 556, 1.5, 2, 1, 2, 20),
            (20261211, 555, 2, 3, 2, 3, 30), (20261211, 930, 3, 3, 3, 3, 40)]
    g = day_groups(bars, 555, 930)
    assert [x[0] for x in g] == [20261210, 20261211]
    assert list(g[0][1]) == [555, 556] and list(g[0][6]) == [10, 20]
    assert list(g[1][1]) == [555]


def test_stock_trade_square_off_and_stop():
    ch = Charges(CHARGE_RATES["NSE_EQ_INTRADAY"])
    m, o, h, l, c, v = session(100.0)
    t = stock_trade(m, o, h, l, c, 690, "LONG", 10.0, 0.4, 750.0, 125000.0, 0.0, 915, ch)
    e, x = o[690 - 555], o[915 - 555]
    assert t["entry"] == pytest.approx(e) and t["qty"] == 187 and t["reason"] == "square-off"
    assert t["exit"] == pytest.approx(x) and t["gross"] == pytest.approx((x - e) * 187)
    assert t["net"] == pytest.approx(t["gross"] - ch.round_trip(e * 187, x * 187))
    # a slide after the entry: the stop 0.4 ATR below the entry ends the trade at the stop
    c2 = c.copy()
    c2[700 - 555:] = c2[700 - 555:] - 0.2 * np.arange(375 - 145)
    o2 = np.concatenate([[c2[0]], c2[:-1]])
    h2, l2 = np.maximum(o2, c2) + 0.05, np.minimum(o2, c2) - 0.05
    t = stock_trade(m, o2, h2, l2, c2, 690, "LONG", 10.0, 0.4, 750.0, 125000.0, 0.0, 915, ch)
    assert t["reason"] == "stop" and t["exit"] == pytest.approx(t["stop"]) and t["r"] == pytest.approx(-1.0, abs=0.02)
    t = stock_trade(m, o2, h2, l2, c2, 690, "SHORT", 10.0, 0.4, 750.0, 125000.0, 0.0, 915, ch)
    assert t["reason"] == "square-off" and t["gross"] > 0
    # no bar near the checkpoint: no trade
    assert stock_trade(m[:100], o[:100], h[:100], l[:100], c[:100], 690, "LONG", 10.0, 0.4, 750.0, 125000.0, 0.0,
                       915, ch) is None


def test_stock_trade_slippage_and_target():
    ch = Charges(CHARGE_RATES["NSE_EQ_INTRADAY"])
    m, o, h, l, c, v = session(100.0)
    t = stock_trade(m, o, h, l, c, 690, "LONG", 10.0, 0.4, 750.0, 125000.0, 0.0005, 915, ch)
    assert t["entry"] == pytest.approx(o[135] * 1.0005)
    t = stock_trade(m, o, h, l, c, 690, "LONG", 10.0, 0.4, 750.0, 125000.0, 0.0, 915, ch, target_r=0.25)
    assert t["reason"] == "target" and t["exit"] == pytest.approx(t["entry"] + 0.25 * abs(t["entry"] - t["stop"]),
                                                                    abs=0.011)


# ----------------------------------------------------------------------------- summaries
def test_summarize():
    s = summarize([{"net": 100.0, "day": 1}, {"net": -50.0, "day": 1}, {"net": 30.0, "day": 2}])
    assert s["trades"] == 3 and s["win_pct"] == pytest.approx(200 / 3)
    assert (s["avg_win"], s["avg_loss"], s["pf"], s["net"]) == (65.0, -50.0, 2.6, 80.0)
    assert s["max_dd"] == 50.0 and s["days"] == 2 and s["win_days_pct"] == 100.0
    assert "3 trades" in summary_line(s) and summary_line(summarize([])) == "no trades"


# ----------------------------------------------------------------------------- parity with the research panel
DATA = os.environ.get("OF_DATA", "")
CACHE = os.environ.get("OF_CACHE", "")
PANEL = os.path.join(CACHE, "stock_panel.npz") if CACHE else ""


@pytest.mark.skipif(not (DATA and PANEL and os.path.exists(PANEL)),
                    reason="research data not present (set OF_DATA and OF_CACHE)")
def test_live_stock_features_equal_the_backtest_panel():
    """StockState + stock_features (what the live strategy and its replay compute) give the same 11:30 features
    as research/stock_panel.py, on which the stock backtest was run."""
    z = np.load(PANEL)
    names = [str(x) for x in z["names"]]
    days = [int(x) for x in z["days"]]
    ci = [int(x) for x in z["checkpoints"]].index(690)
    feats = [str(x) for x in z["feats"]]
    X = z["X"]
    nifty_days = {d: i for i, d in enumerate(days)}
    keys = ["ret_pc", "ret_open", "z_vwap", "vwap_atr", "cvd_share", "cvd30", "rvol", "or_pos", "rng_pos", "slope30",
            "turnover", "atr_pct", "close"]
    checked, bad = 0, []
    for si, name in enumerate(names[:6]):
        raw = np.load(os.path.join(DATA, "stocks", name + ".npz"))
        day, minute = raw["day"], raw["minute"]
        st = StockState(690)
        for d in np.unique(day):
            sel = day == d
            m = minute[sel].astype(int)
            arr = [raw[k][sel].astype(float) for k in ("o", "h", "l", "c", "v")]
            if len(m) >= 300 and int(d) in nifty_days:
                ref = X[si, nifty_days[int(d)], ci]
                f = st.features(m, *arr)
                if f is None:
                    assert all(np.isnan(ref[feats.index(k)]) for k in ("vwap_atr", "cvd_share")), (name, d)
                else:
                    for k in keys:
                        a, b = f[k], float(ref[feats.index(k)])
                        if not ((math.isnan(a) and math.isnan(b)) or math.isclose(a, b, rel_tol=2e-4, abs_tol=2e-6)):
                            bad.append((name, int(d), k, a, b))
                    checked += 1
            if len(m) >= 300 and int(d) not in nifty_days:
                st.prev_close = float(arr[3][-1])              # the panel skips such days (no NIFTY session)
                continue
            st.add_day(m, *arr)
    assert checked > 1000
    assert not bad, bad[:10]


def test_trade_budget_caps_one_trade():
    from rules import trade_budget
    assert trade_budget(2000.0, 1300.0) == 1300.0          # a fresh day: one trade risks at most Rs 1,300
    assert trade_budget(700.0, 1300.0) == 700.0            # never more than what is left of the day
    assert trade_budget(2000.0, 0) == 2000.0               # 0 = off
    assert trade_budget(-50.0, 1300.0) == 0.0


def test_premium_plan_with_per_trade_cap_16_dec_trade():
    """16 Dec paper trade: SELL NIFTY 25750 CE @ 193.70, 65 qty, ~Rs 78 charges. With the whole Rs 2,000 day budget
    the stop sat at 223.25 (lost Rs 2,012); with a Rs 1,300 cap the stop would be 9.7% away, tighter than the 10%
    minimum, so the trade is skipped."""
    from rules import premium_plan
    stop, target, note = premium_plan(193.70, True, 0.25, 0.25, 0.10, 2000.0, 65, 78.0, 0.05)
    assert stop == 223.25
    stop, target, note = premium_plan(193.70, True, 0.25, 0.25, 0.10, 1300.0, 65, 78.0, 0.05, "per-trade cap")
    assert stop is None and "tighter than 10%" in note
    stop, target, note = premium_plan(150.0, True, 0.25, 0.25, 0.10, 1300.0, 65, 70.0, 0.05, "per-trade cap")
    assert stop == round(150 + (1300 - 70) / 65, 1) or abs(stop - (150 + (1300 - 70) / 65)) < 0.05
    assert "per-trade cap Rs 1300" in note
