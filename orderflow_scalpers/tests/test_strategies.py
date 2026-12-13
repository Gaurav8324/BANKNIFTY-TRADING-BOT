"""
tests/test_strategies.py - each strategy through whole simulated sessions against the offline Dhan of
tests/fakedhan.py: paper and live order flow, exchange stops, restart recovery, kill switch, loss cap,
rejections, feed outages, replay mode, and the merged single files.

    python -m pytest -q tests
"""

import ast
import importlib.util
import logging
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (ROOT, HERE):
    if p not in sys.path:
        sys.path.insert(0, p)

import fakedhan as F  # noqa: E402
import runtime  # noqa: E402
import crude_options  # noqa: E402
import index_options  # noqa: E402
import stock_selector  # noqa: E402

STOCKS = {"UNIVERSE": "LIST", "UNIVERSE_SYMBOLS": ["STK%02d" % k for k in range(30)], "MIN_TURNOVER": 1e7}


def index_day(over=None, **kw):
    return F.Day(runtime, index_options.IndexOptions, index_options._CONFIG, over, **kw)


def crude_day(over=None, **kw):
    kw.setdefault("start", "17:45")
    return F.Day(runtime, crude_options.CrudeOptions, crude_options._CONFIG, over, **kw)


def stock_day(over=None, **kw):
    o = dict(STOCKS)
    o.update(over or {})
    kw.setdefault("start", "09:00")
    return F.Day(runtime, stock_selector.StockSelector, stock_selector._CONFIG, o, **kw)


def trades(day):
    return day.strat.risk.trades


def assert_clean(day):
    assert day.errors() == [], day.errors()
    assert not day.cap.find("Loop error"), day.cap.find("Loop error")
    assert not day.cap.find("Fatal error")


def flat(day):
    pos = day.sdk.get_positions()["data"]
    return all(p["netQty"] == 0 for p in pos)


def live_orders(day):
    return [o for o in day.sdk.orders.values() if o["orderStatus"] in ("PENDING", "TRIGGERED", "TRANSIT")]


# ----------------------------------------------------------------------------- index options
def test_index_paper_day():
    day = index_day({"DRY_RUN": True})
    day.run()
    assert_clean(day)
    t = trades(day)
    assert len(t) == 1 and t[0].side == "SELL" and "PE" in t[0].symbol
    assert t[0].reason.startswith("target")
    assert day.sdk.calls.get("place", 0) == 0                  # paper: no order ever reaches the broker
    assert day.cap.find("EOD SUMMARY")
    # flat after the entry window (last candle 14:15): stops early instead of running to 15:20
    assert day.cap.find("Nothing more to do today (entry window over at 14:15")
    assert "14:20" <= day.clock.now().strftime("%H:%M") <= "14:25", day.clock.now()


def test_index_live_day_target():
    day = index_day({"DRY_RUN": False})
    day.run()
    assert_clean(day)
    t = trades(day)
    assert len(t) == 1 and t[0].reason.startswith("target")
    kinds = sorted(o["correlationId"].split("-")[1][0] for o in day.sdk.orders.values())
    assert kinds == ["E", "S"]                                  # entry, then the stop converted into the exit
    assert flat(day) and not live_orders(day)
    assert abs(t[0].gross - day.sdk.get_positions()["data"][0]["realizedProfit"]) < 1e-6


def test_index_quotes_rate_limited():
    """Every Market Quote refused with a rate-limit error (other strategies on the account using up the 1 / s
    Quote API): the position is still managed on the feed's prices, and the optional position quote is not
    retried, so the loop never sleeps on it (before the fix: up to 3 retries of 1-4 s every 3 s)."""
    day = index_day({"DRY_RUN": True})
    day.sdk.quote_error = True
    day.run()
    assert_clean(day)
    t = trades(day)
    assert len(t) == 1 and t[0].reason.startswith("target")
    assert day.sdk.calls.get("quote", 0) > 10                  # the feed went quiet between ticks: quotes tried
    assert len(day.cap.find("API retry")) <= 3 * 3             # retried only for the entry / stop / exit prices


def reversal_shape(m):
    """The usual 10:00 rally (so the 10:10 signal is the same), then from 10:12 a 1 % slide over 30 minutes."""
    if m < 600:
        return 0.0
    up = 0.009 * min(1.0, (m - 600) / 90.0)
    if m <= 612:
        return up
    return 0.009 * 12 / 90.0 - 0.01 * min(1.0, (m - 612) / 30.0)


def reversal_market():
    specs, master = F.build_universe()
    for s in specs:
        if s.sid in ("13", "25"):
            s.shape = reversal_shape
    return F.Market(specs, F.TEST_DAY), master


def test_index_live_stop_loss():
    market, master = reversal_market()
    day = index_day({"DRY_RUN": False, "MAX_ENTRIES_PER_DAY": 1}, market=market, master=master)
    day.run()
    assert_clean(day)
    t = trades(day)
    assert len(t) == 1 and t[0].reason == "stop-loss hit", [x.reason for x in t]
    assert t[0].net < 0 and t[0].entry_time.startswith("10:10")
    stop = [o for o in day.sdk.orders.values() if "-S" in o["correlationId"]][0]
    assert stop["orderType"] == "STOP_LOSS" and stop["orderStatus"] == "TRADED"
    assert flat(day) and not live_orders(day)


def test_index_buy_mode_and_no_confirmation():
    day = index_day({"DRY_RUN": True, "OPTION_MODE": "BUY", "CONFIRM_WITH": {}})
    day.run()
    assert_clean(day)
    t = trades(day)
    assert t and t[0].side == "BUY" and "CE" in t[0].symbol


def test_index_restart_adopts_open_position():
    first = index_day({"DRY_RUN": False})
    first.run(until="10:12", keep_open=True)
    assert len(first.strat.positions) == 1
    stop_ids = [o["orderId"] for o in live_orders(first)]
    assert len(stop_ids) == 1
    second = F.Day(runtime, index_options.IndexOptions, index_options._CONFIG, {"DRY_RUN": False},
                   market=first.market, sdk=first.sdk, master=first.master, clock=first.clock)
    second.run()
    assert_clean(second)
    assert second.cap.find("ADOPTED") and second.cap.find("with its live stop")
    assert second.cap.find("RESTART CHECK: entries today=1")
    t = trades(second)
    assert len(t) == 1 and t[0].reason.startswith("target")
    assert flat(second) and not live_orders(second)


def test_index_restart_without_stop_places_one():
    first = index_day({"DRY_RUN": False})
    first.run(until="10:12", keep_open=True)
    for o in live_orders(first):
        first.sdk.cancel_order(o["orderId"])
    second = F.Day(runtime, index_options.IndexOptions, index_options._CONFIG, {"DRY_RUN": False},
                   market=first.market, sdk=first.sdk, master=first.master, clock=first.clock)
    second.run()
    assert second.cap.find("without a live stop -> placed stop")
    assert flat(second) and not live_orders(second)


def test_index_kill_switch_blocks_entries():
    day = index_day({"DRY_RUN": False, "TRADING_ENABLED_VAR": "false"})
    day.run()
    assert_clean(day)
    assert not trades(day) and day.sdk.calls.get("place", 0) == 0
    assert day.cap.find("Kill switch (TRADING_ENABLED=false): no new entries")


def test_index_dhan_kill_switch_closes_position():
    day = index_day({"DRY_RUN": False})
    day.run(until="10:12", keep_open=True)
    assert day.strat.positions
    day.sdk.kill_switch = "ACTIVATE"
    again = F.Day(runtime, index_options.IndexOptions, index_options._CONFIG, {"DRY_RUN": False},
                  market=day.market, sdk=day.sdk, master=day.master, clock=day.clock)
    again.run()
    assert again.cap.find("Dhan account kill switch is ACTIVE")
    assert any("kill switch" in t.reason for t in trades(again))
    assert flat(again) and not live_orders(again)


def test_index_rejected_entry():
    day = index_day({"DRY_RUN": False})
    day.sdk.reject_next = 50
    day.run()
    assert not trades(day)
    assert day.cap.find("ENTRY #1 not done")
    assert flat(day)


def test_index_daily_loss_cap_halts():
    market, master = reversal_market()
    day = index_day({"DRY_RUN": False, "MIN_STOP_PCT": 1.0, "DAILY_LOSS_CAP": 150.0, "COOLDOWN_MINUTES": 0,
                     "MAX_ENTRIES_PER_DAY": 5}, market=market, master=master)
    day.run()
    assert_clean(day)
    assert day.strat.risk.halted, day.cap.find("ENTRY")
    t = trades(day)
    assert len(t) == 1                                          # nothing after the halt
    assert day.cap.find("stop") and day.cap.find("daily budget Rs 150")   # the stop was cut to the budget
    assert flat(day) and not live_orders(day)
    assert day.cap.find("Nothing more to do today (trading halted")      # halted and flat: stops early


def test_index_feed_outage_uses_history_api():
    day = index_day({"DRY_RUN": True})
    state = {"down": False}
    real_push = F.FakeFeed.push

    def push(self, market, ts):
        t = F.ist_from_epoch(ts)
        m = t.hour * 60 + t.minute
        if 600 <= m < 606:                                    # 10:00-10:06: the feed is down
            if not state["down"]:
                state["down"] = True
                self.live.on_connected(False)
            return
        if state["down"]:
            state["down"] = False
            self.live.on_connected(True)
        real_push(self, market, ts)
    F.FakeFeed.push = push
    try:
        day.run()
    finally:
        F.FakeFeed.push = real_push
    assert_clean(day)
    u = day.strat.u["NIFTY"]
    assert u.bars.counts["api"] >= 6 and u.bars.counts["skipped"] == 0, u.bars.counts
    assert trades(day)


def test_index_replay():
    day = index_day({"REPLAY_DAYS": 8})
    day.run(replay=True)
    assert_clean(day)
    assert day.cap.find("REPLAY RESULT [as configured]")
    assert day.cap.find("REPLAY RESULT [no confirmation]")
    assert day.sdk.calls.get("rolling", 0) > 0              # expired weeklies came from the expired-options API
    assert day.sdk.calls.get("place", 0) == 0


# ----------------------------------------------------------------------------- crude options
def test_crude_paper_day():
    day = crude_day({"DRY_RUN": True})
    day.run()
    assert_clean(day)
    t = trades(day)
    assert len(t) == 1 and t[0].side == "BUY" and "CE" in t[0].symbol
    assert t[0].units == 10                                      # 1 lot = 10 barrels for the P&L
    assert day.cap.find("EOD SUMMARY")
    assert day.cap.find("Nothing more to do today (entries used up (1 of 1)")   # 1 entry a day, then stop
    assert day.clock.now().strftime("%H:%M") < "22:30"


def test_crude_live_day_lots_quantity():
    day = crude_day({"DRY_RUN": False})
    day.run()
    assert_clean(day)
    entry = [o for o in day.sdk.orders.values() if "-E" in o["correlationId"]][0]
    assert entry["quantity"] == 1                                # MCX_ORDER_QTY_MODE "lots"
    assert flat(day) and not live_orders(day)


def test_crude_eia_blackout_on_wednesday():
    specs, master = F.build_universe()
    wed = F.TEST_DAY - F.timedelta(days=5)                       # 2026-12-09 (the test option expires 12-16)
    market = F.Market(specs, wed)
    day = crude_day({"DRY_RUN": True, "EIA_BLACKOUT": "19:45-22:30"}, market=market, master=master, day=wed)
    day.run()
    assert_clean(day)
    assert day.strat.counts["eia"] >= 1
    assert all(not ("19:45" <= t.entry_time[:5] < "22:30") for t in trades(day))


def test_crude_replay():
    day = crude_day({"REPLAY_DAYS": 6})
    day.run(replay=True)
    assert_clean(day)
    assert day.cap.find("REPLAY RESULT")


# ----------------------------------------------------------------------------- stocks
def test_stock_paper_day():
    day = stock_day({"DRY_RUN": True})
    day.run()
    assert_clean(day)
    assert day.cap.find("BULLISH TOP 5") and day.cap.find("BEARISH TOP 5")
    t = trades(day)
    assert len(t) == 1 and t[0].side == "BUY" and t[0].reason.startswith("EOD square-off")
    assert t[0].key in ["STK%02d" % k for k in range(5)]        # one of the rallying stocks
    assert day.cap.find("not traded: market filter")
    assert day.cap.find("stopping early to save credits")


def test_stock_both_sides_without_market_filter():
    day = stock_day({"DRY_RUN": False, "MARKET_FILTER": "off"})
    day.run()
    assert_clean(day)
    sides = sorted(t.side for t in trades(day))
    assert sides == ["BUY", "SELL"], sides
    shorts = [t for t in trades(day) if t.side == "SELL"]
    assert shorts[0].key in ["STK%02d" % k for k in range(5, 10)]
    assert flat(day) and not live_orders(day)


def test_stock_fallback_pick_after_rejection():
    day = stock_day({"DRY_RUN": False})
    day.sdk.reject_next = 1
    day.run()
    assert_clean(day)
    assert day.cap.find("trying the next of the top 5")
    assert len(trades(day)) == 1


def test_stock_late_start_reads_today_from_history():
    day = stock_day({"DRY_RUN": True}, start="10:40")
    day.run()
    assert_clean(day)
    assert day.cap.find("SELECTION at 11:30")
    assert len(trades(day)) == 1


def test_stock_too_late_no_selection():
    day = stock_day({"DRY_RUN": True}, start="11:50")
    day.run()
    assert_clean(day)
    assert not trades(day)
    assert day.cap.find("No selection today")


def test_stock_feed_outage_refetches_candidates():
    day = stock_day({"DRY_RUN": True})
    real_push = F.FakeFeed.push
    state = {"down": False}

    def push(self, market, ts):
        t = F.ist_from_epoch(ts)
        m = t.hour * 60 + t.minute
        if 640 <= m < 650:
            if not state["down"]:
                state["down"] = True
                self.live.on_connected(False)
            return
        if state["down"]:
            state["down"] = False
            self.live.on_connected(True)
        real_push(self, market, ts)
    F.FakeFeed.push = push
    try:
        day.run()
    finally:
        F.FakeFeed.push = real_push
    assert_clean(day)
    assert day.cap.find("Re-reading today's bars")
    assert day.strat.counts["refetched"] >= 1
    assert len(trades(day)) == 1


def test_stock_replay():
    day = stock_day({"REPLAY_DAYS": 6})
    day.run(replay=True)
    assert_clean(day)
    assert day.cap.find("REPLAY RESULT [as configured]")
    assert day.cap.find("REPLAY DAY")


def test_stock_nifty500_list_download(monkeypatch):
    class R:
        status_code = 200
        text = "﻿Company Name,Industry,Symbol,Series,ISIN Code\n" + "\n".join(
            "Co %d,X,SYM%d,EQ,INE%06d" % (i, i, i) for i in range(500))
    monkeypatch.setattr(stock_selector.requests, "get", lambda *a, **k: R())
    syms, src = stock_selector.StockSelector.download_list(["https://example.invalid/ind_nifty500list.csv"])
    assert len(syms) == 500 and syms[0] == "SYM0" and "example.invalid" in src


# ----------------------------------------------------------------------------- merged single files
def load_dist(name):
    import build_single_file as B
    B.build()
    path = os.path.join(ROOT, "dist", name)
    spec = importlib.util.spec_from_file_location(B.TEST_MODULE_NAME, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def tools_path():
    p = os.path.join(ROOT, "tools")
    sys.path.insert(0, p)
    yield
    sys.path.remove(p)


def test_single_file_index_live(tools_path):
    mod = load_dist("of_index_options.py")
    day = F.Day(mod, mod.IndexOptions, mod._CONFIG, {"DRY_RUN": False})
    day.run()
    assert_clean(day)
    t = day.strat.risk.trades
    assert len(t) == 1 and t[0].reason.startswith("target")
    assert flat(day)


def test_single_file_crude_paper(tools_path):
    mod = load_dist("of_crude_options.py")
    day = F.Day(mod, mod.CrudeOptions, mod._CONFIG, {"DRY_RUN": True}, start="17:45")
    day.run()
    assert_clean(day)
    assert len(day.strat.risk.trades) == 1


def test_single_file_stocks_live(tools_path):
    mod = load_dist("of_stock_selector.py")
    o = dict(STOCKS)
    o["DRY_RUN"] = False
    day = F.Day(mod, mod.StockSelector, mod._CONFIG, o, start="09:00")
    day.run()
    assert_clean(day)
    assert len(day.strat.risk.trades) == 1
    assert flat(day)


@pytest.mark.parametrize("mod", [index_options, crude_options, stock_selector])
def test_config_dict_lists_every_setting(mod):
    """_CONFIG (what the strategy actually reads) names every assignment of the CONFIG block, with its value."""
    src = open(mod.__file__, encoding="utf-8").read()
    lines = src.splitlines()
    a = next(i for i, x in enumerate(lines) if "CONFIG (edit here)" in x)
    b = next(i for i, x in enumerate(lines) if "END OF CONFIG" in x)
    names = {t.id for node in ast.parse(src).body if isinstance(node, ast.Assign) and a < node.lineno - 1 < b
             for t in node.targets if isinstance(t, ast.Name)}
    assert names == set(mod._CONFIG), sorted(names ^ set(mod._CONFIG))
    assert all(mod._CONFIG[k] == mod.__dict__[k] for k in names)
    assert mod.DRY_RUN is True                                  # shipped in paper mode
    with pytest.raises(KeyError):
        runtime.build_config(mod._CONFIG, {"NOT_A_SETTING": 1})


@pytest.mark.parametrize("name", ["of_index_options.py", "of_crude_options.py", "of_stock_selector.py"])
def test_dist_files_are_uploadable(tools_path, name):
    import build_single_file as B
    B.build()
    text = open(os.path.join(ROOT, "dist", name), encoding="utf-8").read()
    assert "{{CLIENT_ID}}" in text and "{{ACCESS_TOKEN}}" in text and "{{TRADING_ENABLED}}" in text
    assert "\nDRY_RUN = True" in text
    assert not [x for x in text.splitlines() if any(p.search(x) for p in B.BLOCKED)]
    assert not [x for x in text.splitlines() if B.OWN_ANYWHERE.match(x)]
    compile(text, name, "exec")


def test_dry_run_variable_forces_paper():
    day = index_day({"DRY_RUN": False, "DRY_RUN_VAR": "true"})
    day.run(until="10:30")
    assert day.strat.dry
    assert day.sdk.calls.get("place", 0) == 0


def test_missing_credentials_stop_cleanly():
    day = index_day({"CLIENT_ID": "{{CLIENT_ID}}", "ACCESS_TOKEN": "{{ACCESS_TOKEN}}"})
    day.run()
    assert day.cap.find("CLIENT_ID / ACCESS_TOKEN not available")
    assert not day.strat.positions


def test_token_never_logged():
    day = index_day({"DRY_RUN": False, "ACCESS_TOKEN": "SECRET-TOKEN-123"})
    day.run(until="10:15")
    assert not any("SECRET-TOKEN-123" in r.getMessage() for r in day.cap.records)


def test_holiday_does_nothing():
    day = index_day({"HOLIDAYS": [F.TEST_DAY.isoformat()]})
    day.run()
    assert day.cap.find("Market closed today")
    assert day.sdk.calls.get("intraday", 0) == 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    sys.exit(pytest.main([__file__, "-q"]))
