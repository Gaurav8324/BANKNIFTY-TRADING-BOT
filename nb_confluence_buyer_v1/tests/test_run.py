"""
Smoke tests of main.run(): start-up, the main loop, end-of-day summary and
shutdown, with the network pieces (instrument master download, Dhan SDK,
WebSockets, Kronos weights) replaced by local fakes and a fast clock.
"""

import sys
import types
from datetime import datetime

import pandas as pd
import pytest

import data as D
import kronos_gate as KG
import main
from conftest import FIXTURES
from fake_dhan import FakeDhan, make_history, make_minute_history


class FastClock(D.Clock):
    """Advances 2 s per reading, so a whole afternoon passes in a few thousand loop turns."""
    start = None

    def __init__(self):
        super().__init__()
        self.t = FastClock.start

    def ts(self):
        self.t += 2.0
        return self.t

    def calibrate(self, http_date_header, max_apply=120.0, min_apply=1.5):
        return None


class NullFeed:
    def __init__(self, *a, **k):
        self.subs = []

    def subscribe(self, *a):
        self.subs.append(a)

    def start(self):
        pass

    def stop(self):
        pass


@pytest.fixture
def offline(monkeypatch):
    today = datetime(2026, 12, 7)
    FastClock.start = D.epoch_from_ist(datetime(2026, 12, 7, 15, 10))
    df = pd.read_csv(FIXTURES / "master_subset.csv", dtype=str)
    monkeypatch.setattr(D, "Clock", FastClock)
    monkeypatch.setattr(D, "download_master", lambda url, und: D.filter_master(df, und))
    monkeypatch.setattr(main, "MarketFeed", NullFeed)
    monkeypatch.setattr(main, "Depth20Feed", NullFeed)
    cal = D.Calendar(main.NSE_HOLIDAYS)
    m = D.InstrumentMaster(D.filter_master(df, main.UNDERLYINGS))
    hist = {}
    for name, px in (("NIFTY", 26000.0), ("BANKNIFTY", 59000.0)):
        for c in (m.spot(name), m.futures(name, today.date())):
            hist[c.security_id] = make_history(cal, datetime(2026, 12, 7, 15, 5), 450, lambda i, n, px=px: px,
                                               lambda i, n: 1e7)
    holder = {"hist1": {}, "cal": cal, "master": m, "today": today.date()}

    def fake_sdk(context):
        holder["dhan"] = FakeDhan(FastClock(), today.date(), history=hist,
                                  expiries={"13": ["2026-12-08"], "25": ["2026-12-29"]}, history1=holder["hist1"])
        return holder["dhan"]

    sdk = types.ModuleType("dhanhq")
    sdk.DhanContext = lambda cid, tok: (cid, tok)
    sdk.dhanhq = fake_sdk
    monkeypatch.setitem(sys.modules, "dhanhq", sdk)

    def fake_load(self):
        self.ready, self.engine, self.error = True, "stub", ""
        return True

    monkeypatch.setattr(KG.KronosGate, "load", fake_load)
    return holder


def run_and_capture(capsys, **over):
    base = dict(CLIENT_ID="1000000001", ACCESS_TOKEN="test-token", LOOP_SLEEP_SECONDS=0.0)
    base.update(over)
    main.run(base)
    return capsys.readouterr().out


def test_run_full_afternoon_to_eod(offline, capsys):
    out = run_and_capture(capsys)
    assert "NB Confluence Buyer v1" in out and "mode=LIVE" in out
    assert "NIFTY warm-up: futures" in out and "NIFTY option expiry: 2026-12-08" in out
    assert "REBUILD: entries today=0" in out
    assert "EOD SUMMARY 2026-12-07 (LIVE)" in out and "Trades: none" in out
    assert "Strategy process finished." in out
    assert "test-token" not in out                      # the token is never logged
    names = {c[0] for c in offline["dhan"].calls}
    assert "place_order" not in names


def test_run_dry_run_variable_and_kill_switch_false(offline, capsys):
    out = run_and_capture(capsys, DRY_RUN_VAR="true", TRADING_ENABLED_VAR="false")
    assert "mode=DRY_RUN" in out and "TRADING_ENABLED=false" in out
    assert "EOD SUMMARY 2026-12-07 (DRY_RUN)" in out


def test_run_does_nothing_on_holiday(offline, capsys):
    FastClock.start = D.epoch_from_ist(datetime(2026, 12, 25, 10, 0))
    out = run_and_capture(capsys)
    assert "Market closed today" in out and "warm-up" not in out


def test_run_without_credentials_stops(offline, capsys):
    out = run_and_capture(capsys, CLIENT_ID="{" + "{CLIENT_ID}" + "}", ACCESS_TOKEN="")
    assert "CLIENT_ID / ACCESS_TOKEN not available" in out and "warm-up" not in out


def test_placeholders_resolve():
    assert main.resolve_var("{" + "{X}" + "}") is None and main.resolve_var(" none ") is None
    assert main.resolve_var("abc") == "abc"
    assert main.as_bool("FALSE") is False and main.as_bool("yes") is True and main.as_bool("maybe") is None
    cfg = main.build_config()
    assert cfg.DRY_RUN is False and cfg.DAILY_LOSS_CAP == 2000.0 and cfg.KRONOS_PATHS == 10


def test_vpin_replay_mode_reports_and_never_trades(offline, capsys):
    m, cal, today = offline["master"], offline["cal"], offline["today"]
    # earlier sessions without any price change (no flow either way), then NIFTY sells off until 10:30
    offline["hist1"][m.futures("NIFTY", today).security_id] = make_minute_history(
        cal, today, 20, 26000.0, 0.0, 2000.0, today_until="10:30", today_step=-4.0, today_vol=3000.0)
    offline["hist1"][m.futures("BANKNIFTY", today).security_id] = make_minute_history(
        cal, today, 20, 59000.0, 0.0, 2000.0, today_until="15:10", today_vol=2000.0)
    out = run_and_capture(capsys, SIGNALS=["S5"], VPIN_REPLAY_DAYS=3, SCALP_MODE=False, VPIN_VWAP_FILTER=False,
                          ENTRY_PAUSE="", MAX_ENTRIES_PER_DAY=2)          # plain S5, whatever the build's defaults
    assert "VPIN REPLAY of the last 3 sessions" in out
    assert "REPLAY NIFTY 2026-12-07 PE in 09:40 @" in out and "(end of data)" in out
    assert "REPLAY NIFTY result: 1 trade, 1 won (100%)" in out and "REPLAY NIFTY rough option P&L" in out
    assert "REPLAY BANKNIFTY result: no trades" in out
    assert "REPLAY done." in out and "warm-up" not in out and "EOD SUMMARY" not in out
    assert "GRID NIFTY | your settings " in out and "GRID NIFTY | scalp: target 1.5 / stop 1.0 ATR, 20 min" in out
    calls = offline["dhan"].calls
    assert {c[0] for c in calls} <= {"intraday_minute_data", "get_fund_limits"}
    assert all(kw["interval"] == 1 for name, kw in calls if name == "intraday_minute_data")


def test_vpin_scalp_replay_grid(offline, capsys):
    m, cal, today = offline["master"], offline["cal"], offline["today"]
    offline["hist1"][m.futures("NIFTY", today).security_id] = make_minute_history(
        cal, today, 20, 26000.0, 0.0, 2000.0, today_until="10:30", today_step=-4.0, today_vol=3000.0)
    offline["hist1"][m.futures("BANKNIFTY", today).security_id] = make_minute_history(
        cal, today, 20, 59000.0, 0.0, 2000.0, today_until="15:10", today_vol=2000.0)
    out = run_and_capture(capsys, SIGNALS=["S5"], VPIN_REPLAY_DAYS=3, SCALP_MODE=True, VPIN_VWAP_FILTER=True,
                          ENTRY_PAUSE="11:30-13:15", MAX_ENTRIES_PER_DAY=3)
    assert "Rules: entries 09:30-14:30 (paused 11:30-13:15), max 3 a day" in out and ", VWAP filter," in out
    assert ("scalp exits: futures target 1.5 ATR, stop 1 ATR (reward : risk 1.5 : 1), time stop 20 min, breakeven off"
            in out)
    lines = [ln for ln in out.splitlines() if "REPLAY NIFTY 2026-12-07 PE in" in ln]
    assert len(lines) == 3 and all("(target)" in ln and " ATR " in ln for ln in lines)   # the sell-off keeps going
    assert "REPLAY NIFTY result: 3 trades, 3 won (100%)" in out
    assert "GRID NIFTY: 3 sessions; net of 3.0 futures pts a trade (charges Rs 63" in out
    assert "GRID NIFTY | your settings                          |      3 |  100 |" in out
    for row in ("target 1.0 ATR", "stop 0.75 ATR", "no time stop", "breakeven at 1.0 ATR", "VWAP filter off",
                "no entry pause", "S5 exits only (no target/stop/time)", "flow exit off"):
        assert "GRID NIFTY | " + row in out
    assert "GRID NIFTY: your settings = +36.6 pts" in out
    assert "GRID BANKNIFTY: no trades under any of the 14 variations" in out
    assert {c[0] for c in offline["dhan"].calls} <= {"intraday_minute_data", "get_fund_limits"}


def test_run_scalp_settings_are_logged_at_start(offline, capsys):
    out = run_and_capture(capsys, SIGNALS=["S5"], EMA_EXIT_MODE="off", SCALP_MODE=True, VPIN_VWAP_FILTER=True,
                          ENTRY_PAUSE="11:30-13:15")
    assert "entries 09:30-14:30 (paused 11:30-13:15), square-off 15:15" in out
    assert "either way, CE only above the futures VWAP and PE only below; flow exit on" in out
    assert ("Scalp exits: futures target 1.5 ATR, stop 1 ATR (reward : risk 1.5 : 1), time stop 20 min, breakeven "
            "off | ATR(14) of 5-minute futures candles; the option's exchange stop (25% of premium) stays as the "
            "backstop") in out
    assert "EOD SUMMARY 2026-12-07 (LIVE)" in out and "Strategy process finished." in out
