"""
tests/test_overnight.py - the Overnight Breakout strategy: its pure rules, whole simulated sessions against the
offline Dhan of tests/fakedhan.py (paper and live, two days in a row for the overnight carry), restart recovery,
rejected buy-stops, kill switch, replay mode and the merged single file.

    python -m pytest -q tests/test_overnight.py

The fake market (fakedhan.Market) rallies NIFTY 0.9 % from 10:00 to 11:30 on TEST_DAY (Monday 14 Dec 2026): the
CE picked at 09:20 breaks out, the PE does not. Tuesday 15 Dec is a NIFTY expiry day.
"""

import importlib.util
import logging
import os
import sys
from datetime import timedelta

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (ROOT, HERE):
    if p not in sys.path:
        sys.path.insert(0, p)

import fakedhan as F  # noqa: E402
import overnight_breakout as OB  # noqa: E402
import runtime  # noqa: E402

NEXT_DAY = F.TEST_DAY + timedelta(days=1)


def ob_day(over=None, ns=runtime, mod=OB, **kw):
    return F.Day(ns, mod.OvernightBreakout, mod._CONFIG, over, **kw)


def assert_clean(day):
    assert day.errors() == [], day.errors()
    assert not day.cap.find("Loop error"), day.cap.find("Loop error")
    assert not day.cap.find("Fatal error")


def ours(day, kind=None):
    return [o for o in day.sdk.orders.values() if kind is None or o["correlationId"].split("-")[1][0] == kind]


def end_minute(day):
    return day.clock.now().strftime("%H:%M")


# ----------------------------------------------------------------------------- rules
def test_closest_in_band_and_ties():
    prices = {26000: 120.0, 26050: 80.0, 26100: 63.0, 26150: 62.0, 26200: 49.0}
    assert OB.closest_in_band(prices, 62.5, 50, 75) == (26150, 62.0)      # 0.5 away either way: the cheaper
    assert OB.closest_in_band({1: 76.0, 2: 49.9}, 62.5, 50, 75) is None    # nothing inside Rs 50-75
    assert OB.closest_in_band({1: 75.0, 2: None}, 62.5, 50, 75) == (1, 75.0)


def test_walk_strikes_goes_out_of_the_money_until_below_the_band():
    # CE premiums fall 20 a strike from 150 at the 26000 ATM
    price = {26000 + 50 * j: 150.0 - 20 * j for j in range(-10, 10)}
    seen = OB.walk_strikes(lambda k: price.get(k), 26000, 50, "CE", 50, 75)
    assert max(seen) == 26300 and seen[26300] == 30.0 and 26250 in seen   # stops at the first one below 50
    assert min(seen) == 26000                                             # ATM above 75: no ITM walk
    assert OB.closest_in_band(seen, 62.5, 50, 75) == (26200, 70.0)
    # PE: out of the money is down
    pe = {26000 - 50 * j: 70.0 - 15 * j for j in range(-10, 10)}
    seen = OB.walk_strikes(lambda k: pe.get(k), 26000, 50, "PE", 50, 75)
    assert 25950 in seen and 26050 in seen and 26100 not in seen          # ATM 70 <= 75: ITM side walked to > 75
    assert OB.closest_in_band(seen, 62.5, 50, 75) == (25950, 55.0)


def test_breakout_and_stop_levels():
    assert OB.breakout_levels(60.0, 50, 3, 0.05) == (90.0, 92.7)           # the video's example: 60 -> buy at 90
    assert OB.stop_level(90.0, 50, 0.05) == 45.0                           # bought at 90 -> stop 45
    assert OB.breakout_levels(62.45, 50, 3, 0.05)[0] == 93.7               # rounded up to the tick
    assert OB.stop_level(93.7, 50, 0.05) == 46.85


def bars(rows, start=560):
    return {start + i: r for i, r in enumerate(rows)}


def test_simulate_leg_paths():
    # 09:20 onwards; trigger 90, limit 92.7, stop 50 %
    up = bars([(60, 61, 59, 60), (60, 91, 60, 88), (88, 120, 87, 118), (118, 130, 110, 125)])
    r = OB.simulate_leg(up, 560, 925, 930, 90.0, 92.7, 50, 0.05)
    assert r["status"] == "open" and r["fill"] == 90.0 and r["fill_min"] == 561 and r["stop"] == 45.0
    assert r["close"] == 125 and r["close_min"] == 563
    gap = bars([(60, 61, 59, 60), (95, 96, 93, 94), (94, 94, 91, 92)])      # opens above the limit, comes back
    r = OB.simulate_leg(gap, 560, 925, 930, 90.0, 92.7, 50, 0.05)
    assert r["fill"] == 92.7 and r["fill_min"] == 562
    away = bars([(60, 61, 59, 60), (95, 99, 94, 98)])                       # never back at the limit
    assert OB.simulate_leg(away, 560, 925, 930, 90.0, 92.7, 50, 0.05)["status"] == "no fill"
    stop = bars([(60, 61, 59, 60), (60, 91, 60, 88), (88, 89, 40, 41)])
    r = OB.simulate_leg(stop, 560, 925, 930, 90.0, 92.7, 50, 0.05)
    assert r["status"] == "stopped" and r["exit"] == 45.0 and r["exit_min"] == 562
    late = bars([(60, 61, 59, 60), (60, 91, 60, 88)], start=924)            # breakout only from 15:25: too late
    assert OB.simulate_leg(late, 560, 925, 930, 90.0, 92.7, 50, 0.05)["status"] == "no trigger"


def test_settle_next_day():
    day2 = {555: (80, 82, 70, 75), 560: (75, 76, 74, 75), 565: (78, 79, 77, 78)}
    assert OB.settle_next_day(day2, 45.0, 565) == (78, 565, "next-day exit 09:25")
    assert OB.settle_next_day({555: (30, 35, 28, 33)}, 45.0, 565)[0] == 30            # gap below the stop
    assert OB.settle_next_day({555: (50, 52, 44, 47)}, 45.0, 565)[0] == 45.0          # stop hit before 09:25
    assert OB.settle_next_day({}, 45.0, 565) is None


# ----------------------------------------------------------------------------- paper
def test_paper_day_buys_the_breakout_and_holds_it_overnight():
    day = ob_day({"DRY_RUN": True})
    day.run()
    assert_clean(day)
    assert day.sdk.calls.get("place", 0) == 0                           # paper: no order ever reaches the broker
    s = day.strat
    ce, pe = s.legs["CE"], s.legs["PE"]
    assert ce.status == "filled" and 50 <= ce.ref <= 75
    assert ce.trigger == OB.breakout_levels(ce.ref, 50, 3, 0.05)[0]
    assert pe.status == "missed"
    pos = s.positions["CE"]
    assert pos.entry_price == ce.trigger and pos.sl_trigger == OB.stop_level(pos.entry_price, 50, 0.05)
    assert s.expiry == F.TEST_DAY + timedelta(days=1)                      # Tuesday's weekly: 1 day away
    assert day.cap.find("OVERNIGHT HOLD NIFTY 15 Dec")
    assert day.cap.find("CHAIN CHECK CE")
    # Friday's paper position (rebuilt from history) was sold at Monday's open
    assert [t for t in s.risk.trades if t.key.endswith("11Dec")]
    # a paper position does not keep the run alive: it stops once the PE buy-stop expires at 15:25
    assert day.cap.find("Nothing more to do today (both sides done)")
    assert end_minute(day) == "15:25"
    assert day.sdk.calls.get("quote", 0) < 50


def test_paper_next_day_settles_the_carried_position():
    d1 = ob_day({"DRY_RUN": True})
    d1.run()
    fill = d1.strat.positions["CE"].entry_price
    label = d1.strat.positions["CE"].contract.label()
    d2 = ob_day({"DRY_RUN": True}, market=d1.market, master=d1.master, day=NEXT_DAY)
    d2.run()
    assert_clean(d2)
    carried = [t for t in d2.strat.risk.trades if t.symbol == label]
    assert len(carried) == 1
    t = carried[0]
    assert t.entry_price == fill                                         # rebuilt exactly as Monday's run bought it
    assert t.reason == "next-day exit 09:25" and t.exit_time.startswith("09:25")
    assert t.net > 0                                                     # the rally's call, sold Tuesday morning
    assert d2.cap.find("PAPER CARRY 2026-12-14 CE %s" % label)
    assert d2.strat.expiry == F.TEST_DAY + timedelta(days=8)             # expiry day: next week's options


def test_paper_restart_rebuilds_today():
    day = ob_day({"DRY_RUN": True}, start="10:40")
    day.run(until="11:00")
    assert_clean(day)
    s = day.strat
    assert s.selected and s.legs["CE"].status == "filled" and "CE" in s.positions
    assert s.legs["PE"].status == "armed"
    assert day.cap.find("RESUMED (paper, rebuilt from history")


# ----------------------------------------------------------------------------- live
def test_live_day_exchange_buy_stops():
    day = ob_day({"DRY_RUN": False})
    day.run()
    assert_clean(day)
    e = ours(day, "E")
    assert len(e) == 2 and all(o["orderType"] == "STOP_LOSS" and o["transactionType"] == "BUY" for o in e)
    assert all(o["productType"] == "MARGIN" for o in day.sdk.orders.values())
    ce = [o for o in e if o["orderStatus"] == "TRADED"]
    pe = [o for o in e if o["orderStatus"] == "CANCELLED"]
    assert len(ce) == 1 and len(pe) == 1                                 # the PE buy-stop cancelled at 15:25
    stops = [o for o in ours(day, "S") if o["orderStatus"] == "PENDING"]
    assert len(stops) == 1 and stops[0]["transactionType"] == "SELL"
    pos = day.strat.positions["CE"]
    assert abs(stops[0]["triggerPrice"] - OB.stop_level(pos.entry_price, 50, 0.05)) < 1e-6
    net = {p["securityId"]: p["netQty"] for p in day.sdk.get_positions()["data"]}
    assert net[pos.contract.security_id] == 65                           # held overnight
    assert end_minute(day) == "15:30"                                    # live with a position: to the close
    assert day.cap.find("Holding NIFTY 15 Dec")


def test_live_next_day_sells_the_carry_at_0925():
    d1 = ob_day({"DRY_RUN": False})
    d1.run()
    pos = d1.strat.positions["CE"]
    sdk2 = None
    d2 = ob_day({"DRY_RUN": False}, market=d1.market, master=d1.master, day=NEXT_DAY)
    sdk2 = d2.sdk
    sdk2.carry = [{"securityId": pos.contract.security_id, "netQty": 65, "costPrice": pos.entry_price}]
    d2.run(until="09:40")
    assert_clean(d2)
    assert d2.cap.find("CARRIED IN %s qty=65 cost %.2f" % (pos.contract.label(), pos.entry_price))
    t = [x for x in d2.strat.risk.trades if x.symbol == pos.contract.label()]
    assert len(t) == 1 and t[0].reason == "next-day exit 09:25"
    net = {p["securityId"]: p["netQty"] for p in sdk2.get_positions()["data"]}
    assert net[pos.contract.security_id] == 0
    stop = [o for o in sdk2.orders.values() if o["correlationId"].split("-")[1] == "S8"]
    assert stop and stop[0]["productType"] == "MARGIN"                   # its stop was live 09:15-09:25


def test_live_rejected_buy_stop_falls_back_to_watching():
    day = ob_day({"DRY_RUN": False})
    day.sdk.reject_next = 1                                              # the CE buy-stop is refused
    day.run(until="12:00")
    assert_clean(day)
    assert day.cap.find("not accepted")
    ce = day.strat.legs["CE"]
    assert ce.watch and ce.status == "filled"
    entry = [o for o in ours(day, "E") if o["orderType"] == "LIMIT"]
    assert len(entry) == 1 and entry[0]["orderStatus"] == "TRADED"
    assert entry[0]["averageTradedPrice"] <= ce.limit


def test_live_restart_resumes_resting_buy_stop():
    d1 = ob_day({"DRY_RUN": False})
    d1.run(until="09:40", keep_open=True)
    assert [o for o in ours(d1, "E") if o["orderStatus"] == "PENDING"]
    d2 = ob_day({"DRY_RUN": False}, market=d1.market, master=d1.master, sdk=d1.sdk, clock=d1.clock)
    d2.run(until="12:00")
    assert_clean(d2)
    assert d2.cap.find("RESUMED CE: buy-stop")
    assert len(ours(d2, "E")) == 2                                       # no second buy-stop placed
    assert d2.strat.legs["CE"].status == "filled" and "CE" in d2.strat.positions


def test_kill_switch_blocks_buy_stops():
    day = ob_day({"DRY_RUN": False, "TRADING_ENABLED_VAR": "false"})
    day.run(until="10:30")
    assert day.sdk.calls.get("place", 0) == 0
    assert day.cap.find("NO BUY-STOP CE")


def test_token_expiring_midday_cancels_buy_stops():
    import base64
    import json
    exp = F.epoch_of(F.TEST_DAY, 9 * 60 + 50)
    tok = "x." + base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode()).decode().rstrip("=") + ".y"
    day = ob_day({"DRY_RUN": True, "ACCESS_TOKEN": tok})
    day.run()
    assert day.cap.find("ACCESS TOKEN expires at 09:50, before the market closes")
    assert day.strat.legs["CE"].status == "cancelled"                    # the 10:04 breakout comes too late


# ----------------------------------------------------------------------------- replay & single file
def test_replay_runs_on_expired_and_listed_options():
    day = ob_day({"REPLAY_DAYS": 10}, start="16:00")
    day.run(replay=True)
    assert_clean(day)
    assert day.cap.find("REPLAY RESULT [as configured")
    assert day.cap.find("REPLAY RESULT [same rules, sold at 15:20")
    assert day.cap.find("REPLAY INDEX NIFTY over 10 sessions")
    assert day.cap.find("REPLAY TRADE")
    assert day.sdk.calls.get("rolling", 0) > 0 and day.sdk.calls.get("place", 0) == 0
    assert day.cap.find("premiums consistent with the expiries assumed")


def load_dist(name):
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    try:
        import build_single_file as B
        B.build(["overnight_breakout"])
    finally:
        sys.path.remove(os.path.join(ROOT, "tools"))
    path = os.path.join(ROOT, "dist", name)
    spec = importlib.util.spec_from_file_location(B.TEST_MODULE_NAME, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_single_file_paper_two_days():
    mod = load_dist("ob_overnight_breakout.py")
    d1 = ob_day({"DRY_RUN": True}, ns=mod, mod=mod)
    d1.run()
    assert_clean(d1)
    assert "CE" in d1.strat.positions
    d2 = ob_day({"DRY_RUN": True}, ns=mod, mod=mod, market=d1.market, master=d1.master, day=NEXT_DAY)
    d2.run()
    assert_clean(d2)
    assert [t for t in d2.strat.risk.trades if t.reason == "next-day exit 09:25"]


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    sys.exit(pytest.main([__file__, "-q"]))
