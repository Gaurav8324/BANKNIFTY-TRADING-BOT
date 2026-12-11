"""
Smoke tests of main.run(): start-up, the main loop, end-of-day summary and
shutdown, with the network pieces (instrument master download, Dhan SDK,
WebSockets, Kronos weights) replaced by local fakes and a fast clock.
"""

import sys
import types
from datetime import datetime, time

import numpy as np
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
        holder["dhan"].rolling = holder.get("rolling")         # expired-options data, when a test provides it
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
    assert "GRID NIFTY | your settings                            |      3 |  100 |" in out
    for row in ("target 1.0 ATR", "stop 0.75 ATR", "no time stop", "breakeven at 1.0 ATR", "VWAP filter off",
                "no entry pause", "S5 exits only (no target/stop/time)", "flow exit off"):
        assert "GRID NIFTY | " + row in out
    assert "GRID NIFTY: your settings = +36.6 pts" in out
    for row in ("OI must rise over 15 min", "at most 1.5 ATR past VWAP", "costs at most 0.25 ATR"):
        assert "GRID NIFTY | " + row in out
    assert "GRID BANKNIFTY: no trades under any of the 19 variations" in out
    assert {c[0] for c in offline["dhan"].calls} <= {"intraday_minute_data", "get_fund_limits"}


def sell_off(h, day, until="10:30", step=-4.0):
    """Turn one earlier session of a make_minute_history dict into a sell-off from 09:15 until `until`."""
    t0 = D.epoch_from_ist(datetime.combine(day, time(9, 15)))
    hi = D.epoch_from_ist(datetime.combine(day, time(*map(int, until.split(":")))))
    st = np.asarray(h["starts"])
    px = None
    for i in np.nonzero((st >= t0) & (st < t0 + 86400))[0]:
        px = h["open"][i] if px is None else px
        op, px = px, px + (step if st[i] < hi else 0.0)
        h["open"][i], h["close"][i], h["high"][i], h["low"][i] = op, px, max(op, px) + 0.05, min(op, px) - 0.05


def day_path(day, until="10:30", start=26000.0, step=-4.0):
    """(bar starts, closes) of a whole session that falls `step` a minute from 09:15 until `until`, then stays flat."""
    t0 = int(D.epoch_from_ist(datetime.combine(day, time(9, 15))))
    moving = (int(D.epoch_from_ist(datetime.combine(day, time(*map(int, until.split(":")))))) - t0) // 60
    return [t0 + 60 * k for k in range(375)], [start + step * min(k + 1, moving) for k in range(375)]


def bars(starts, closes):
    c = np.asarray(closes, dtype=float)
    return {"starts": list(starts), "open": c, "high": c + 1.0, "low": c - 2.0, "close": c,
            "volume": np.full(len(c), 650.0), "oi": np.zeros(len(c))}


def test_vpin_replay_prices_trades_on_options(offline, capsys):
    m, cal, today = offline["master"], offline["cal"], offline["today"]
    nov30 = datetime(2026, 11, 30).date()
    fut = make_minute_history(cal, today, 20, 26000.0, 0.0, 2000.0, today_until="10:30", today_step=-4.0,
                              today_vol=3000.0)
    sell_off(fut, nov30, until="11:00")                    # Monday 30 Nov: the 1 Dec weekly has expired since
    offline["hist1"][m.futures("NIFTY", today).security_id] = fut
    offline["hist1"][m.futures("BANKNIFTY", today).security_id] = make_minute_history(
        cal, today, 20, 59000.0, 0.0, 2000.0, today_until="15:10", today_vol=2000.0)
    t30, idx30 = day_path(nov30, until="11:00")
    t07, idx07 = day_path(today)
    ts, index = t30 + t07, idx30 + idx07
    offline["hist1"][m.spot("NIFTY").security_id] = bars(ts, index)        # the index (listed contracts' strike)
    for expiry, extra in ((datetime(2026, 12, 8).date(), 0.0), (datetime(2026, 12, 15).date(), 20.0)):
        for k in m.option_strikes("NIFTY", expiry, "PE"):      # put = 100 (+20 a week later) + 0.5 x moneyness
            sid = m.option("NIFTY", expiry, k, "PE").security_id
            offline["hist1"][sid] = bars(ts, [100.0 + extra + 0.5 * (k - x) for x in index])

    def rolling(under, flag, code, label, kind, day):         # expired options relative to each minute's ATM
        if (under, flag, day) != ("13", "WEEK", "2026-11-30"):
            return None
        j = 0 if label == "ATM" else int(label[3:])
        strikes = [round(x / 50.0) * 50.0 + 50.0 * j for x in idx30]
        sign = 1.0 if kind == "PUT" else -1.0
        close = [100.0 + 20.0 * (code - 1) + 0.5 * sign * (k - x) for k, x in zip(strikes, idx30)]
        return {"open": close, "high": [c + 1 for c in close], "low": [c - 2 for c in close], "close": close,
                "iv": [12.0] * 375, "spot": idx30, "strike": strikes, "timestamp": t30}

    offline["rolling"] = rolling
    out = run_and_capture(capsys, SIGNALS=["S5"], VPIN_REPLAY_DAYS=6, SCALP_MODE=False, VPIN_VWAP_FILTER=False,
                          ENTRY_PAUSE="", MAX_ENTRIES_PER_DAY=2)
    assert "Options: ATM strike, nearest expiry at least 1 day away; every trade is also priced on that option" in out
    assert ("OPTIONS NIFTY: WEEK expiries, strikes every 50; past expiries assumed: 2026-12-01; listed: 2026-12-08, "
            "2026-12-15") in out
    # 30 Nov: the expired 1 Dec put from the rolling data, followed from "ATM" at the entry (index 25840, strike
    # 25850: 105.00 + 0.2% slippage) to "ATM+5" at 15:14 (index 25580, ATM 25600: 235.00 - 0.2%)
    assert ("REPLAY NIFTY 2026-11-30 PE in 09:55 @ 25840.00 -> out 15:15 @ 25580.00 (square-off) | +260.0 pts"
            in out)
    assert "| option PE 25850 2026-12-01: 105.21 -> 234.53, Rs +8326 after Rs 80 charges" in out
    # today: the listed 8 Dec put from its own 1-minute bars, the strike from the index at 09:39
    assert "REPLAY NIFTY 2026-12-07 PE in 09:40 @ 25900.00 -> out 10:30 @ 25700.00 (end of data)" in out
    assert "| option PE 25900 2026-12-08: 100.20 -> 199.60, Rs +6386 after Rs 75 charges" in out
    assert "REPLAY NIFTY options: 2 of 2 trades priced on the option" in out
    assert ("REPLAY NIFTY options: 2 won (100%) after charges and slippage, net Rs +14712 = Rs +7356 a trade "
            "(SE 970); avg win Rs +7356, avg loss none, RR -; average premium paid 102.70") in out
    assert "REPLAY NIFTY options vs the futures estimate of the same 2 trades" in out
    assert "CONTRACT NIFTY | yours: ATM, expiry >= 1 day    |    2/2 |  100 |" in out
    assert "CONTRACT NIFTY | 1 ITM, expiry >= 1 day         |    2/2 |" in out
    # at least 3 (or 7) days: on 30 Nov that is the 8 Dec weekly, still listed, so priced from its own bars; its
    # lowest strike in this test's master (25900) is more than a strike from the index (25840): not priced
    assert "CONTRACT NIFTY | ATM, expiry >= 3 days          |    1/2 |" in out
    assert "CONTRACT NIFTY | ATM, expiry >= 7 days          |    1/2 |" in out
    assert ("CONTRACT NIFTY not priced: ATM, expiry >= 3 days: strike outside the listed range 1; ATM, expiry >= 7 "
            "days: strike outside the listed range 1") in out
    assert "OPTGRID NIFTY | your settings                            |    2/2 |  100 |" in out
    assert "OPTCHECK NIFTY 2026-11-30 WEEK PE expiry 1 at 09:30: strike 25950" in out
    assert "OPTCHECK NIFTY: implied minus assumed days to expiry, median +1.1 over 1 check: the expiry codes look right" \
        in out
    assert "OPTIONS NIFTY: " in out and "option-data calls" in out
    rolled = [kw for name, kw in offline["dhan"].calls if name == "expired_options_data"]
    assert {kw["strike"] for kw in rolled} >= {"ATM", "ATM+5"} and {kw["code"] for kw in rolled} == {1}
    assert all(kw["day"] == "2026-11-30" and kw["to"] == "2026-12-01" and kw["flag"] == "WEEK" for kw in rolled)
    assert "CONTRACT BANKNIFTY" not in out and "REPLAY BANKNIFTY result: no trades" in out


def test_run_scalp_settings_are_logged_at_start(offline, capsys):
    out = run_and_capture(capsys, SIGNALS=["S5"], EMA_EXIT_MODE="off", SCALP_MODE=True, VPIN_VWAP_FILTER=True,
                          ENTRY_PAUSE="11:30-13:15")
    assert "entries 09:30-14:30 (paused 11:30-13:15), square-off 15:15" in out
    assert "either way, CE only above the futures VWAP and PE only below; flow exit on" in out
    assert ("Scalp exits: futures target 1.5 ATR, stop 1 ATR (reward : risk 1.5 : 1), time stop 20 min, breakeven "
            "off | ATR(14) of 5-minute futures candles; the option's exchange stop (25% of premium) stays as the "
            "backstop (tighter when the loss budget needs it, down to 1.25 x the futures stop's expected premium "
            "move)") in out
    assert "EOD SUMMARY 2026-12-07 (LIVE)" in out and "Strategy process finished." in out


def test_run_entry_filters_and_contract_choice_are_logged_at_start(offline, capsys):
    out = run_and_capture(capsys, SIGNALS=["S5"], VPIN_OI_CONFIRM=True, VPIN_MAX_VWAP_ATR=1.5,
                          VPIN_MAX_COST_ATR=0.25, OPTION_STRIKE_OFFSET=1, OPTION_MIN_DAYS_TO_EXPIRY=3)
    assert "Options: 1 strike in the money, nearest expiry at least 3 days away" in out
    assert ", entry filters: futures OI up over 15 min, at most 1.5 ATR past VWAP, costs at most 0.25 ATR" in out
    assert "NIFTY option expiry: none at least 3 days away (listed: 2026-12-08)" in out   # due tomorrow
    assert "BANKNIFTY option expiry: 2026-12-29" in out
    assert "EOD SUMMARY 2026-12-07 (LIVE)" in out and "Strategy process finished." in out


def test_optcheck_warns_when_the_expiry_codes_look_shifted(caplog):
    caplog.set_level("INFO")
    s = main.Strategy(main.build_config())
    t = D.epoch_from_ist(datetime(2026, 11, 30, 9, 30))
    row = (datetime(2026, 11, 30).date(), 1, "PE", t, 25950.0, 193.0, 12.0, 25936.0, datetime(2026, 12, 1).date())
    s.log_option_checks("NIFTY", types.SimpleNamespace(flag="WEEK", checks=[row + (8.3,), row + (8.0,)]))
    assert "OPTCHECK NIFTY 2026-11-30 WEEK PE expiry 1 at 09:30: strike 25950, premium 193.00" in caplog.text
    assert ("OPTCHECK NIFTY: the option prices imply about 7 days further from expiry than the contracts assumed "
            "(median over 2 checks). Dhan's expiry codes do not match") in caplog.text
    assert any(r.levelname == "WARNING" and "expiry codes" in r.getMessage() for r in caplog.records)
