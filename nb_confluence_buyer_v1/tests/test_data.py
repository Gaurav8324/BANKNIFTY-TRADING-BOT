from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest

import data as D
from conftest import FIXTURES


@pytest.fixture(scope="module")
def master():
    df = pd.read_csv(FIXTURES / "master_subset.csv", dtype=str)
    return D.InstrumentMaster(D.filter_master(df, ["NIFTY", "BANKNIFTY"]))


def test_master_filters_other_rows():
    df = pd.read_csv(FIXTURES / "master_subset.csv", dtype=str)
    f = D.filter_master(df, ["NIFTY", "BANKNIFTY"])
    assert len(f) < len(df)
    assert set(f["EXCH_ID"]) == {"NSE"}


def test_spot_contracts(master):
    n, b = master.spot("NIFTY"), master.spot("BANKNIFTY")
    assert (n.security_id, n.segment, n.tick_size) == ("13", "IDX_I", 0.05)
    assert (b.security_id, b.segment) == ("25", "IDX_I")


def test_futures_selection_lot_and_tick(master):
    f = master.futures("NIFTY", date(2026, 12, 7))
    assert (f.security_id, f.lot_size, f.tick_size, f.expiry) == ("58875", 65, 0.10, date(2026, 12, 29))
    b = master.futures("BANKNIFTY", date(2026, 12, 7))
    assert (b.security_id, b.lot_size, b.tick_size) == ("58872", 30, 0.20)
    # on the monthly expiry day: roll to next month (or keep it when rolling is off)
    assert master.futures("NIFTY", date(2026, 12, 29), roll_on_expiry_day=True).expiry == date(2027, 1, 25)
    assert master.futures("NIFTY", date(2026, 12, 29), roll_on_expiry_day=False).expiry == date(2026, 12, 29)


def test_option_lookup_and_by_security(master):
    o = master.option("NIFTY", date(2026, 12, 8), 26000, "CE")
    assert o is not None and o.option_type == "CE" and o.lot_size == 65 and o.tick_size == 0.05
    again = master.by_security(o.security_id)
    assert again.underlying == "NIFTY" and again.strike == 26000 and again.expiry == date(2026, 12, 8)
    assert master.option("NIFTY", date(2026, 12, 8), 26025, "CE") is None


def test_normalise_tick():
    assert D.normalise_tick("5.0000") == 0.05
    assert D.normalise_tick("0.0500") == 0.05
    assert D.normalise_tick("20.0000") == 0.2
    assert D.normalise_tick(None) == 0.05


def test_choose_expiry_skips_today():
    exps = ["2026-12-08", "2026-12-15", "2026-12-22"]
    assert D.choose_expiry(exps, date(2026, 12, 7)) == date(2026, 12, 8)
    assert D.choose_expiry(exps, date(2026, 12, 8)) == date(2026, 12, 15)     # expiry day -> next one
    assert D.choose_expiry([], date(2026, 12, 8)) is None
    assert D.choose_expiry(exps, date(2026, 12, 7), min_days=3) == date(2026, 12, 15)   # OPTION_MIN_DAYS_TO_EXPIRY
    assert D.choose_expiry(exps, date(2026, 12, 7), min_days=0) == date(2026, 12, 8)    # never below 1 day
    assert D.choose_expiry(exps, date(2026, 12, 20), min_days=3) is None


def test_pick_strike_moves_into_the_money():
    chain = {"last_price": 26012.4, "oc": {
        "%.6f" % k: {"ce": {"security_id": 100 + i}, "pe": {"security_id": 200 + i}}
        for i, k in enumerate((25900, 25950, 26000, 26050, 26100))}}
    assert D.pick_strike(chain, "CE")[1:] == (26000.0, {"security_id": 102})
    assert D.pick_strike(chain, "PE")[1:] == (26000.0, {"security_id": 202})
    assert D.pick_strike(chain, "CE", 1)[1:] == (25950.0, {"security_id": 101})     # ITM call: lower strike
    assert D.pick_strike(chain, "PE", 2)[1:] == (26100.0, {"security_id": 204})     # ITM put: higher strike
    assert D.pick_strike(chain, "PE", 3) is None and D.pick_strike({"last_price": 0, "oc": {}}, "CE") is None
    chain["last_price"] = 26025.0                                        # exact tie -> lower strike, as pick_atm
    assert D.pick_strike(chain, "CE")[1] == 26000.0


def test_expiry_pattern_and_past_expiries():
    cal = D.Calendar(["2026-11-24", "2026-11-10", "2026-12-25"])
    assert D.expiry_pattern([date(2026, 12, 8), date(2026, 12, 15), date(2026, 12, 29)]) == ("WEEK", 1)
    # monthly, one moved to a Monday by a holiday: the tie goes to the later weekday (Tuesday)
    assert D.expiry_pattern([date(2026, 12, 29), date(2027, 1, 25)]) == ("MONTH", 1)
    # weekly Tuesdays; 10 Nov falls before `first` once moved back, 24 Nov (holiday) moves to Monday 23 Nov
    assert D.past_expiries("WEEK", 1, date(2026, 11, 10), date(2026, 12, 8), cal) == [
        date(2026, 11, 17), date(2026, 11, 23), date(2026, 12, 1), date(2026, 12, 8)]
    assert D.past_expiries("MONTH", 1, date(2026, 9, 1), date(2026, 12, 29), cal) == [
        date(2026, 9, 29), date(2026, 10, 27), date(2026, 11, 23), date(2026, 12, 29)]
    flag, exps = D.replay_expiries([date(2026, 12, 15), date(2026, 12, 8)], date(2026, 11, 16), cal)
    assert flag == "WEEK" and exps == [date(2026, 11, 17), date(2026, 11, 23), date(2026, 12, 1), date(2026, 12, 8),
                                       date(2026, 12, 15)]
    assert D.replay_expiries([], date(2026, 11, 16), cal) == ("WEEK", [])


def test_expiry_for_a_replayed_day():
    exps = [date(2026, 11, 23), date(2026, 12, 1), date(2026, 12, 8), date(2026, 12, 15)]
    assert D.expiry_for(exps, date(2026, 11, 30)) == (date(2026, 12, 1), 1)
    assert D.expiry_for(exps, date(2026, 12, 1)) == (date(2026, 12, 8), 2)       # expiry day: the next one, code 2
    assert D.expiry_for(exps, date(2026, 11, 30), min_days=3) == (date(2026, 12, 8), 2)
    assert D.expiry_for(exps, date(2026, 12, 2), min_days=7) == (date(2026, 12, 15), 2)
    assert D.expiry_for(exps, date(2026, 12, 15)) == (None, 0)


def test_master_option_expiries_strikes_and_step(master):
    assert master.option_expiries("NIFTY") == [date(2026, 12, 8), date(2026, 12, 15)]
    assert master.option_expiries("BANKNIFTY") == [date(2026, 12, 29), date(2027, 1, 25)]
    ks = master.option_strikes("NIFTY", date(2026, 12, 8), "PE")
    assert ks == [25900.0, 25950.0, 26000.0, 26050.0, 26100.0] and D.strike_step(ks) == 50.0
    assert D.strike_step(master.option_strikes("BANKNIFTY", date(2026, 12, 29), "CE")) == 100.0
    assert D.strike_step([25900, 25950, 26000, 26100, 26200]) == 50.0 and D.strike_step([1.0]) == 0.0


def test_parse_rolling_answer():
    t0 = int(D.epoch_from_ist(datetime(2026, 10, 27, 12, 0)))
    leg = {"open": [142.5, None, 139.0], "high": [145.0, 141.8, 140.0], "low": [139.6, 138.9, 138.0],
           "close": [140.2, 139.4, 0.0], "iv": [13.8, 13.7, 13.7], "spot": [25812.4, 25806.9, 25800.0],
           "strike": [25800.0, 25800.0, 25800.0], "timestamp": [t0 + 60, t0, t0 + 120]}
    ser = D.parse_rolling({"data": {"ce": leg, "pe": None}}, "CE")
    assert ser["ts"].tolist() == [t0, t0 + 60]                        # sorted; the bar with no price dropped
    assert ser["open"].tolist() == [139.4, 142.5]                     # a missing open takes the close
    assert ser["close"].tolist() == [139.4, 140.2] and ser["strike"].tolist() == [25800.0, 25800.0]
    assert ser["iv"].tolist() == [13.7, 13.8] and ser["spot"].tolist() == [25806.9, 25812.4]
    assert D.parse_rolling({"ce": leg, "pe": None}, "CE") is not None          # without the outer "data"
    assert D.parse_rolling({"data": {"ce": leg, "pe": None}}, "PE") is None    # the other leg is empty
    assert D.parse_rolling({"data": {"ce": None, "pe": None}}, "CE") is None and D.parse_rolling("", "CE") is None
    ist = dict(leg, timestamp=[t + 19800 for t in leg["timestamp"]])          # IST wall-clock epochs
    assert D.parse_rolling({"ce": ist}, "CE")["ts"].tolist() == [t0, t0 + 60]


def test_pick_atm_from_chain():
    chain = {"last_price": 26012.4, "oc": {
        "25950.000000": {"ce": {"security_id": 1}, "pe": {"security_id": 2}},
        "26000.000000": {"ce": {"security_id": 3, "top_ask_price": 101.5}, "pe": {"security_id": 4}},
        "26050.000000": {"ce": {"security_id": 5}, "pe": {"security_id": 6}},
    }}
    spot, strike, ce, pe = D.pick_atm(chain)
    assert strike == 26000.0 and ce["security_id"] == 3 and pe["security_id"] == 4
    chain["last_price"] = 26025.0                                        # exact tie -> lower strike
    assert D.pick_atm(chain)[1] == 26000.0
    assert D.pick_atm({"last_price": 0, "oc": {}}) is None


def test_calendar_next_candles_wrap_and_holidays():
    cal = D.Calendar(["2026-12-25"])
    last = datetime(2026, 12, 24, 15, 20)
    nxt = cal.next_candle_starts(last, 3)
    assert nxt[0] == datetime(2026, 12, 24, 15, 25)
    assert nxt[1] == datetime(2026, 12, 28, 9, 15)       # skips the Christmas holiday and the weekend
    assert nxt[2] == datetime(2026, 12, 28, 9, 20)
    assert not cal.is_trading_day(date(2026, 12, 25)) and cal.is_trading_day(date(2026, 12, 24))


def _payload(starts, base=100.0, oi=True):
    n = len(starts)
    p = {"timestamp": [float(s) for s in starts], "open": [base + i for i in range(n)],
         "high": [base + i + 1 for i in range(n)], "low": [base + i - 1 for i in range(n)],
         "close": [base + i + 0.5 for i in range(n)], "volume": [1000 + i for i in range(n)]}
    if oi:
        p["open_interest"] = [5000 + i for i in range(n)]
    return p


def _starts(day="2026-12-07", n=10):
    t0 = D.epoch_from_ist(datetime.fromisoformat(day + "T09:15:00"))
    return [int(t0 + 300 * i) for i in range(n)]


def test_parse_intraday_closed_only_and_oi():
    st = _starts(n=10)
    df = D.parse_intraday(_payload(st), now_ts=st[-1] + 10, closed_only=True)
    assert len(df) == 9 and df.index[0] == st[0]                    # last candle still forming
    assert df["oi"].iloc[0] == 5000
    df2 = D.parse_intraday(_payload(st, oi=False), now_ts=st[-1] + 300)
    assert len(df2) == 10 and df2["oi"].isna().all()


def test_parse_intraday_detects_ist_shifted_epochs():
    st = _starts(n=20)
    df = D.parse_intraday(_payload([s + 19800 for s in st]), now_ts=st[-1] + 300)
    assert list(df.index) == st


def test_candle_store_merge_upsert_and_dtypes():
    st = _starts(n=6)
    store = D.CandleStore("t")
    store.upsert(st[5], 1, 2, 0.5, 1.5, 10, 700, "tick")             # tick candle first (empty store)
    store.merge_api(D.parse_intraday(_payload(st[:5]), now_ts=st[5]))
    assert len(store) == 6 and store.last_start() == st[5]
    assert store.closes().dtype == np.float64 and store.ois()[-1] == 700
    # official candle replaces the tick one; API without OI keeps the live OI snapshot
    p = _payload(st, oi=False)
    store.merge_api(D.parse_intraday(p, now_ts=st[5] + 300))
    assert store.df.loc[st[5], "src"] == "api" and store.df.loc[st[5], "oi"] == 700
    assert store.df.loc[st[5], "close"] == pytest.approx(105.5)
    # a later tick upsert never overwrites an official candle, but fills its missing OI
    store.df.loc[st[4], "oi"] = np.nan
    store.upsert(st[4], 9, 9, 9, 9, 9, 650, "tick")
    assert store.df.loc[st[4], "close"] == pytest.approx(104.5) and store.df.loc[st[4], "oi"] == 650
    x, ts = store.ohlcv_for_kronos(4)
    assert list(x.columns) == ["open", "high", "low", "close", "volume"] and len(ts) == 4
    assert ts.iloc[-1] == datetime(2026, 12, 7, 9, 40)
    assert D.session_vwap(store, date(2026, 12, 7)) > 0


def test_fetch_history_dates():
    calls = {}

    class B:
        def intraday(self, sid, seg, instr, frm, to, interval=5, oi=False):
            calls.update(sid=sid, seg=seg, instr=instr, frm=frm, to=to, oi=oi)
            from broker import ApiResult
            return ApiResult(True, _payload(_starts(n=3)))

    c = D.Contract("58875", "NSE_FNO", "FUTIDX", "NIFTY-Dec2026-FUT", "", "NIFTY", 65, 0.1)
    df, r = D.fetch_history(B(), c, "FUTIDX", 12, date(2026, 12, 7), _starts(n=3)[-1] + 300, oi=True)
    assert len(df) == 3 and calls["frm"] == "2026-11-25" and calls["to"] == "2026-12-08" and calls["oi"]


def test_parse_intraday_one_minute_bars_closed_filter():
    t0 = D.epoch_from_ist(datetime.fromisoformat("2026-12-07T09:15:00"))
    st = [int(t0 + 60 * i) for i in range(10)]
    df = D.parse_intraday(_payload(st, oi=False), now_ts=st[-1] + 30, closed_only=True, bar_seconds=60)
    assert len(df) == 9                                         # the 09:24 bar is still forming
    df = D.parse_intraday(_payload(st, oi=False), now_ts=st[-1] + 60, closed_only=True, bar_seconds=60)
    assert len(df) == 10
