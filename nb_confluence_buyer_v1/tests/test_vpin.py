"""VPIN engine: BVC classification, volume buckets, VPIN, percentile, net flow and the S5 signal."""

import math
from dataclasses import fields
from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest

import data as D
import main
from fake_dhan import make_minute_history
from risk import scalp_plan
from signals import Signal
from vpin import (OptionReplay, ReplayData, ReplayRule, ReplayTrade, VpinResult, _vp_minute_exit, compute_vpin,
                  cost_points, expiry_code_verdict, implied_days, option_reasons, option_stats, replay_grid_rules,
                  replay_rule, replay_stats, s5_entry_filters, s5_vpin, s5_vwap_filter, vp_bucket_sizes,
                  vp_buy_share, vp_days, vp_fill_buckets, vp_hhmm, vp_price_changes, vp_series, vpin_flow_against,
                  vpin_replay, vpin_states)

TODAY = date(2026, 12, 7)
CAL = D.Calendar(main.NSE_HOLIDAYS)
PARAMS = dict(buckets_per_day=50, window=25, adv_days=5, sigma_bars=375, cdf_buckets=500, flow_buckets=5,
              min_history=100)


def frame(h):
    return pd.DataFrame({k: h[k] for k in ("open", "high", "low", "close", "volume")},
                        index=pd.Index(h["starts"], name="start"))


def upto(hhmm):
    return int(D.epoch_from_ist(datetime.fromisoformat("2026-12-07T%s:00" % hhmm)))


def history(today_step, today_until="10:00", sessions=8, today_vol=3000.0):
    return frame(make_minute_history(CAL, TODAY, sessions, 26000.0, 2.0, 2000.0, today_until=today_until,
                                     today_step=today_step, today_vol=today_vol))


# ------------------------------------------------------------- building blocks
def test_price_changes_skip_the_overnight_gap():
    days = np.array([1, 1, 1, 2, 2])
    opens = np.array([100.0, 101.0, 103.0, 110.0, 111.0])
    closes = np.array([101.0, 103.0, 102.0, 111.0, 110.0])
    assert vp_price_changes(days, opens, closes).tolist() == [1.0, 2.0, -1.0, 1.0, -1.0]


def test_bvc_buy_share():
    s = vp_buy_share(np.array([0.0, 1.0, -1.0, 5.0, 2.0, np.nan]), np.array([1.0, 1.0, 1.0, 0.0, np.nan, 1.0]))
    assert s[0] == pytest.approx(0.5)
    assert s[1] == pytest.approx(0.8413, abs=1e-4) and s[2] == pytest.approx(0.1587, abs=1e-4)
    assert s[3] == 0.5                       # no volatility yet: treat as balanced
    assert math.isnan(s[4]) and math.isnan(s[5])


def test_buckets_split_big_bars_and_drop_unfinished_ones_at_the_session_change():
    days = np.array([1, 2, 2])
    starts = np.array([60, 86460, 86520])
    b = vp_fill_buckets(days, starts, np.array([250.0, 30.0, 30.0]), np.array([1.0, 0.0, 0.0]), {1: 100.0, 2: 50.0})
    assert b["size"].tolist() == [100.0, 100.0, 50.0]          # 250 -> 2 full buckets, 50 dropped at day 2
    assert b["buy"].tolist() == [100.0, 100.0, 0.0]
    assert b["sell"].tolist() == [0.0, 0.0, 50.0]               # 30 + 20 of the next bar; 10 left unfinished
    assert b["day"].tolist() == [1, 1, 2] and b["end"].tolist() == [60, 60, 86520]


def test_bucket_sizes_past_sessions_by_own_volume_today_by_average():
    days = np.repeat([10, 11, 12, 13], [375, 375, 60, 100])      # day 12 is a short session, 13 is today
    vols = np.concatenate([np.full(375, 3000.0), np.full(375, 1000.0), np.full(60, 9e9), np.full(100, 9e9)])
    sizes, n = vp_bucket_sizes(days, vols, 13, per_day=50, adv_days=5)
    assert n == 2
    assert sizes[10] == pytest.approx(375 * 3000.0 / 50)        # a full past session: its own volume
    assert sizes[11] == pytest.approx(375 * 1000.0 / 50)
    assert sizes[12] == pytest.approx(375 * 2000.0 / 50)        # short session: mean of days 10 and 11
    assert sizes[13] == pytest.approx(375 * 2000.0 / 50)        # today: the same average, never its own volume
    sizes, _ = vp_bucket_sizes(days[:375], vols[:375], 10)
    assert sizes == {}                                          # today with no earlier session: no size


def test_bucket_size_follows_a_volume_step_up():
    # after the monthly roll the new contract's earlier sessions traded far less: the last session floors it
    days = np.repeat([10, 11, 12, 13], 375)
    vols = np.concatenate([np.full(375, 100.0), np.full(375, 200.0), np.full(375, 900.0), np.full(375, 1000.0)])
    sizes, _ = vp_bucket_sizes(days, vols, 13, per_day=50, adv_days=5)
    assert sizes[13] == pytest.approx(375 * 900.0 / 50)         # not the mean of 100, 200 and 900


def test_vpin_series():
    buy = np.array([10.0, 0.0, 5.0, 5.0])
    sell = np.array([0.0, 10.0, 5.0, 0.0])
    size = np.full(4, 10.0)
    v = vp_series(buy, sell, size, window=2)
    assert math.isnan(v[0])
    assert v[1:].tolist() == pytest.approx([1.0, 0.5, 0.25])


# ------------------------------------------------------------- full computation
def test_toxic_selling_gives_bearish_s5():
    r = compute_vpin(history(-4.0), upto("10:00"), **PARAMS)
    assert r.ready, r.reason
    assert r.sessions == 8 and r.bucket_size == pytest.approx(375 * 2000.0 / 50)
    assert r.cdf >= 0.95 and r.flow <= -0.5 and r.buckets_today >= 5
    sig = s5_vpin(r, 0.80, 0.15)
    assert sig.direction == -1 and "toxic selling" in sig.reason


def test_toxic_buying_gives_bullish_s5():
    r = compute_vpin(history(+4.0), upto("10:00"), **PARAMS)
    sig = s5_vpin(r, 0.80, 0.15)
    assert sig.direction == 1 and r.flow >= 0.5, sig.reason


def test_quiet_flow_is_not_toxic():
    r = compute_vpin(history(0.0), upto("10:00"), **PARAMS)
    assert r.ready, r.reason
    sig = s5_vpin(r, 0.80, 0.15)
    assert sig.direction == 0 and "not toxic" in sig.reason and r.cdf < 0.5


def test_only_bars_closed_by_the_boundary_are_used():
    df = history(-4.0, today_until="10:30")
    early, late = compute_vpin(df, upto("09:40"), **PARAMS), compute_vpin(df, upto("10:30"), **PARAMS)
    assert early.buckets < late.buckets and early.buckets_today < late.buckets_today


def test_not_ready_cases():
    assert "no 1-minute" in compute_vpin(None, upto("10:00"), **PARAMS).reason
    one_day = frame(make_minute_history(CAL, TODAY, 1, 26000.0, 2.0, 2000.0, today_until="10:00", today_step=-4.0))
    r = compute_vpin(one_day, upto("10:00"), **PARAMS)
    assert not r.ready and "warm-up" in r.reason
    no_prior = frame(make_minute_history(CAL, TODAY, 0, 26000.0, 2.0, 2000.0, today_until="10:00", today_step=-4))
    assert "no earlier session" in compute_vpin(no_prior, upto("10:00"), **PARAMS).reason
    r = compute_vpin(history(-4.0, today_until="09:17"), upto("09:20"), **PARAMS)
    assert not r.ready and "buckets completed today" in r.reason
    r = compute_vpin(history(-4.0, today_until="09:40"), upto("10:00"), **PARAMS)
    assert not r.ready and "no futures bars" in r.reason
    assert s5_vpin(VpinResult(reason="VPIN warm-up: 3/25 buckets")).direction == 0


def test_flow_against_position():
    r = VpinResult(ready=True, flow=-0.2)
    assert vpin_flow_against(r, +1, 0.15) and not vpin_flow_against(r, -1, 0.15)
    r.flow = 0.3
    assert vpin_flow_against(r, -1, 0.15) and not vpin_flow_against(r, +1, 0.15)
    r.flow = 0.1
    assert not vpin_flow_against(r, +1, 0.15) and not vpin_flow_against(r, -1, 0.15)
    assert not vpin_flow_against(None, +1) and not vpin_flow_against(VpinResult(flow=-1.0), +1)


# ------------------------------------------------------------------- replay
def day_with_phases(phases, until="15:30", vol=3000.0):
    """Eight balanced sessions, then today: [(until "HH:MM", step per bar), ...] then flat to `until`."""
    h = make_minute_history(CAL, TODAY, 8, 26000.0, 2.0, 2000.0)
    starts, rows = list(h["starts"]), [list(h[k]) for k in ("open", "high", "low", "close", "volume")]
    t, px = upto("09:15"), float(h["close"][-1])
    for end, step in list(phases) + [(until, 0.0)]:
        while t < upto(end):
            op, px = px, px + step
            starts.append(t)
            for col, val in zip(rows, (op, max(op, px), min(op, px), px, vol)):
                col.append(val)
            t += 60
    return pd.DataFrame(dict(zip(("open", "high", "low", "close", "volume"), rows)),
                        index=pd.Index(starts, name="start"))


def test_replay_trades_like_the_strategy_without_look_ahead():
    df = day_with_phases([("10:15", -4.0), ("11:15", +4.0)])     # heavy selling, then heavy buying, then flat
    trades, sigs, days = vpin_replay(df, 1, "09:30", "14:30", "15:15", cooldown=1, max_entries=2, **PARAMS)
    assert len(days) == 1 and len(trades) == 2
    pe, ce = trades
    assert pe.direction == -1 and vp_hhmm(pe.entry_ts) == "09:40" and pe.reason.startswith("flow exit +")
    assert "10:15" < vp_hhmm(pe.exit_ts) < "10:45" and pe.points > 0
    assert ce.direction == 1 and ce.entry_ts - pe.exit_ts >= 600           # one full candle of cooldown
    assert ce.reason == "square-off" and vp_hhmm(ce.exit_ts) == "15:15" and ce.points > 100
    first = sigs[0]
    assert first[0] == pe.entry_ts and first[1] == -1 and first[4][15] > 0
    # cut the data at 10:00: the same first trade, closed at the end of the data
    t2, _, _ = vpin_replay(df[df.index < upto("10:00")], 1, "09:30", "14:30", "15:15", **PARAMS)
    assert len(t2) == 1 and t2[0].entry_ts == pe.entry_ts and t2[0].reason == "end of data"


def test_replay_respects_max_entries_and_entry_window():
    df = day_with_phases([("10:15", -4.0), ("11:15", +4.0)])
    trades, sigs, _ = vpin_replay(df, 1, "09:30", "14:30", "15:15", max_entries=1, **PARAMS)
    assert len(trades) == 1 and trades[0].direction == -1
    trades, sigs, _ = vpin_replay(df, 1, "11:00", "14:30", "15:15", **PARAMS)
    assert all(vp_hhmm(s[0]) >= "11:00" for s in sigs)
    assert all(vp_hhmm(t.entry_ts) >= "11:00" for t in trades)


# ------------------------------------------------------- one-pass replay states
def test_replay_states_match_compute_vpin_at_every_boundary():
    df = frame(make_minute_history(CAL, TODAY, 9, 26000.0, 2.0, 2000.0, today_until="12:41", today_step=-1.5))
    df["volume"] = np.random.default_rng(3).integers(500, 20000, len(df)).astype(float)
    ud = np.unique(vp_days(df.index))
    df = df.drop(df.index[vp_days(df.index) == ud[-4]][90:])         # a short session (90 bars)
    df = df.drop(df.index[vp_days(df.index) == ud[-2]][100:115])     # a 15-minute feed gap
    df.iloc[len(df) - 30, df.columns.get_loc("close")] = np.nan       # a broken bar
    for kw in (PARAMS, dict(PARAMS, window=10, max_stale=300)):
        rd = vpin_states(df, 4, **kw)
        n = ready = 0
        for d in rd.replay_days:
            for st in rd.states[d]:
                r = compute_vpin(df, st.ts, None, **kw)
                n, ready = n + 1, ready + st.r.ready
                for f in fields(VpinResult):
                    a, b = getattr(st.r, f.name), getattr(r, f.name)
                    assert a == b or (a != a and b != b), (vp_hhmm(st.ts), f.name, a, b)
        assert n > 150 and 0 < ready < n


def test_replay_states_vwap_and_atr():
    df = day_with_phases([("10:15", -4.0), ("11:15", +4.0)])
    rd = vpin_states(df, 1, **PARAMS)
    st = {vp_hhmm(s.ts): s for s in rd.states[rd.replay_days[0]]}
    s = st["09:40"]
    assert s.px == pytest.approx(25884.0)                            # close of the 09:39 bar
    today = df[(df.index >= upto("09:15")) & (df.index < upto("09:40"))]
    assert s.vwap == pytest.approx(((today["high"] + today["low"] + today["close"]) / 3).mean())   # equal volumes
    # 5-minute candles: today's moved 20 points each; the ATR mixes them with yesterday's quieter ones
    assert 5.0 < s.atr < 20.0 and st["10:15"].atr > s.atr


# ----------------------------------------------------------------- VWAP filter
def test_s5_vwap_filter():
    buy, sell = Signal(1, "toxic buying", {"cdf": 0.9}), Signal(-1, "toxic selling", {})
    assert s5_vwap_filter(buy, 101.0, 100.0).direction == 1
    assert s5_vwap_filter(buy, 99.0, 100.0).direction == 0 and "not above VWAP" in s5_vwap_filter(buy, 99, 100).reason
    assert s5_vwap_filter(sell, 99.0, 100.0).direction == -1
    assert s5_vwap_filter(sell, 101.0, 100.0).direction == 0
    assert s5_vwap_filter(buy, 101.0, float("nan")).direction == 0
    assert s5_vwap_filter(buy, 101.0, 100.0).values["cdf"] == 0.9    # keeps S5's values for the log
    assert s5_vwap_filter(Signal(), 1.0, 2.0).direction == 0


# --------------------------------------------------------------- scalp replay
def minute_bars(*ohlc):
    o, h, lo, c = (np.array(x, dtype=float) for x in zip(*ohlc))
    starts = np.arange(len(o), dtype=np.int64) * 60
    return ReplayData(starts, o, h, lo, c, vp_days(starts), [], {})


def test_minute_exit_inside_a_bar():
    def plan(d=1, be=0.0):
        return scalp_plan(d, 100.0, 10.0, 0, target_atr=1.0, stop_atr=1.0, time_stop_minutes=3, breakeven_atr=be)

    rd = minute_bars((100, 105, 95, 101), (101, 111, 89, 100))
    assert _vp_minute_exit(rd, plan(), 0) is None
    assert _vp_minute_exit(rd, plan(), 1) == (90.0, 81, "stop", "level")      # both touched: the stop counts first
    assert _vp_minute_exit(rd, plan(-1), 1) == (110.0, 81, "stop", "level")
    assert _vp_minute_exit(minute_bars((85, 86, 80, 84)), plan(), 0) == (85.0, 1, "stop", "open")  # opened through it
    assert _vp_minute_exit(minute_bars((112, 115, 108, 114)), plan(), 0) == (110.0, 1, "target", "open")
    rd = minute_bars((100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 99, 100.5))
    p = plan()
    assert [_vp_minute_exit(rd, p, i) for i in range(3)] == [None, None, (100.5, 181, "time stop", "close")]
    p = plan(be=0.5)                                                    # breakeven trigger 105
    rd = minute_bars((100, 106, 99.5, 104), (104, 104.5, 99, 99.5))
    assert _vp_minute_exit(rd, p, 0) is None and p.be_done and p.stop == 100.0
    assert _vp_minute_exit(rd, p, 1) == (100.0, 81, "breakeven stop", "level")


def test_replay_scalp_targets_stops_time_and_breakeven():
    def run(phases, **rule):
        rd = vpin_states(day_with_phases(phases), 1, **PARAMS)
        return replay_rule(rd, ReplayRule("t", **rule), "09:30", "14:30", "15:15", 1, 2)

    a, b = run([("10:15", -4.0), ("11:15", +4.0)], target_atr=1.0, stop_atr=1.0, time_stop=20)
    assert (a.reason, b.reason) == ("target", "target") and a.direction == b.direction == -1
    assert a.points == pytest.approx(a.plan.atr) and b.points == pytest.approx(b.plan.atr)
    assert vp_hhmm(a.entry_ts) == "09:40" and vp_hhmm(a.exit_ts) == "09:42"
    assert vp_hhmm(b.entry_ts) == "09:50"                       # exit 09:42:41 -> the 09:45 candle is the cooldown
    a, b = run([("09:45", -4.0), ("11:00", +4.0)], target_atr=3.0, stop_atr=1.0)
    assert a.reason == "stop" and a.points == pytest.approx(-a.plan.atr)
    assert b.direction == 1 and b.reason == "target" and b.points == pytest.approx(3 * b.plan.atr)
    (t,) = run([("09:40", -4.0)], target_atr=1.0, stop_atr=1.0, time_stop=20)
    assert t.reason == "time stop" and t.exit_ts == t.entry_ts + 20 * 60 + 1 and t.points == 0
    a, b = run([("09:42", -4.0), ("10:30", +4.0)], target_atr=3.0, stop_atr=1.0, breakeven_atr=0.5)
    assert a.reason == "breakeven stop" and a.points == 0
    assert b.reason == "stop" and b.points < 0                  # VPIN's flow lags the turn: still short at 09:50


def test_replay_vwap_filter_and_entry_pause():
    df = day_with_phases([("10:15", -4.0), ("11:15", +4.0)])
    rd = vpin_states(df, 1, **PARAMS)
    trades = replay_rule(rd, ReplayRule("p", pause=(("09:30", "11:00"),)), "09:30", "14:30", "15:15", 1, 2)
    assert [vp_hhmm(t.entry_ts) for t in trades] == ["11:00"]
    trades = replay_rule(rd, ReplayRule("v", vwap_filter=True, cdf_min=0.0, flow_min=0.0), "09:30", "14:30", "15:15",
                         1, 9)
    for t in trades:
        st = next(s for s in rd.states[rd.replay_days[0]] if s.ts == t.entry_ts)
        assert (st.px > st.vwap) if t.direction > 0 else (st.px < st.vwap)


def test_replay_stats_and_grid():
    def tr(day, pts):
        ts = int(D.epoch_from_ist(datetime(2026, 12, day, 10, 0)))
        return ReplayTrade(1, ts, 100.0, ts + 600, 100.0 + pts, "x")

    days = [int(vp_days([D.epoch_from_ist(datetime(2026, 12, d, 10, 0))])[0]) for d in (1, 2, 3, 4)]
    s = replay_stats([tr(1, 12.0), tr(2, -8.0), tr(3, 22.0), tr(4, 2.0)], 2.0, days)
    assert s["n"] == 4 and s["win"] == 0.5                      # +10, -10, +20, 0 after costs
    assert s["avg_win"] == 15.0 and s["avg_loss"] == -5.0 and s["rr"] == 3.0
    assert s["exp"] == 5.0 and s["total"] == 20.0 and s["half1"] == 0.0 and s["half2"] == 20.0
    assert s["se"] == pytest.approx(np.std([10, -10, 20, 0], ddof=1) / 2)
    assert replay_stats([], 2.0, days)["n"] == 0
    base = ReplayRule("your settings", vwap_filter=True, pause=(("11:30", "13:15"),), target_atr=1.5, stop_atr=1.0,
                      time_stop=20)
    rules = replay_grid_rules(base)
    assert rules[0] is base and len({r.key() for r in rules}) == len(rules)
    for r in rules[1:]:                                          # each changes one setting (S5-only drops four)
        changed = sum(1 for a, b in zip(r.key(), base.key()) if a != b)
        assert changed == 1 or (changed in (2, 3, 4) and r.name.startswith(("VPIN", "S5 exits")))
    names = [r.name for r in rules]
    assert "VWAP filter off" in names and "no entry pause" in names and "target 2.0 ATR" in names
    assert "S5 exits only (no target/stop/time)" in names and "flow exit off" in names
    assert any(n.startswith("scalp:") for n in (r.name for r in replay_grid_rules(ReplayRule())))


# ------------------------------------------------------------- entry filters
def test_cost_points():
    assert cost_points(63.0, 65, 26000.0) == pytest.approx(63.0 / 32.5 + 1.04)
    assert cost_points(54.0, 30, 59000.0) == pytest.approx(3.6 + 2.36)


def test_s5_entry_filters():
    buy, sell = Signal(1, "toxic buying", {"cdf": 0.9}), Signal(-1, "toxic selling", {})
    assert s5_entry_filters(buy, 105.0, 100.0, 2.0) is buy                     # every filter off
    assert s5_entry_filters(Signal(), 105.0, 100.0, 2.0, max_vwap_atr=1.0).direction == 0
    # stretch: 2.5 ATR past VWAP in the signal's direction
    s = s5_entry_filters(buy, 105.0, 100.0, 2.0, max_vwap_atr=1.5)
    assert s.direction == 0 and "futures 2.5 ATR above VWAP > 1.5" in s.reason and s.values["stretch"] == 2.5
    assert s5_entry_filters(buy, 105.0, 100.0, 2.0, max_vwap_atr=3.0).direction == 1
    assert s5_entry_filters(sell, 95.0, 100.0, 2.0, max_vwap_atr=1.5).direction == 0
    assert s5_entry_filters(sell, 105.0, 100.0, 2.0, max_vwap_atr=1.5).direction == -1     # the other side: no stretch
    assert "unknown" in s5_entry_filters(buy, 105.0, float("nan"), 2.0, max_vwap_atr=1.5).reason
    # cost: 3 points against a 10-point ATR is 0.30 ATR
    s = s5_entry_filters(buy, 105.0, 100.0, 10.0, cost=3.0, max_cost_atr=0.25)
    assert s.direction == 0 and "costs 3.0 pts = 0.30 ATR > 0.25" in s.reason
    assert s5_entry_filters(buy, 105.0, 100.0, 20.0, cost=3.0, max_cost_atr=0.25).direction == 1
    assert "ATR is unknown" in s5_entry_filters(buy, 105.0, 100.0, float("nan"), cost=3.0, max_cost_atr=0.25).reason
    # OI: must have risen over the 15 minutes
    s = s5_entry_filters(sell, 95.0, 100.0, 2.0, oi_now=1_010_000, oi_then=1_000_000, oi_confirm=True)
    assert s.direction == -1 and s.reason == "toxic selling, OI +10000 in 15 min" and s.values["oi_change"] == 10000
    s = s5_entry_filters(sell, 95.0, 100.0, 2.0, oi_now=990_000, oi_then=1_000_000, oi_confirm=True)
    assert s.direction == 0 and "OI -10000 in 15 min (no new positions)" in s.reason
    assert s5_entry_filters(sell, 95.0, 100.0, 2.0, oi_now=None, oi_then=1.0, oi_confirm=True).direction == 0
    # all three, all passing
    s = s5_entry_filters(buy, 101.0, 100.0, 4.0, 2e6, 1e6, 0.5, max_vwap_atr=1.0, oi_confirm=True, max_cost_atr=0.2)
    assert s.direction == 1 and s.values["cdf"] == 0.9 and s.values["atr"] == 4.0


def test_replay_states_carry_the_oi_and_the_filters_use_it():
    df = day_with_phases([("10:15", -4.0), ("11:15", +4.0)])
    plain = vpin_states(df, 1, **PARAMS)
    assert all(math.isnan(s.oi) for s in plain.states[plain.replay_days[0]])     # no OI column: unknown
    base = replay_rule(plain, ReplayRule("t"), "09:30", "14:30", "15:15", 1, 2)
    assert not replay_rule(plain, ReplayRule("t", oi_confirm=True), "09:30", "14:30", "15:15", 1, 2)
    df["oi"] = 1e6 + 100.0 * np.arange(len(df))                                   # OI rising all the time
    df.iloc[5, df.columns.get_loc("oi")] = 0.0                                    # a bar without OI keeps the last
    rd = vpin_states(df, 1, **PARAMS)
    st = {vp_hhmm(s.ts): s for s in rd.states[rd.replay_days[0]]}
    assert st["10:00"].oi - st["10:00"].oi_then == pytest.approx(1500.0)          # 15 one-minute bars of +100
    assert st["10:00"].bar == upto("09:59") and st["10:00"].px == float(df["close"].loc[upto("09:59")])
    rising = replay_rule(rd, ReplayRule("t", oi_confirm=True), "09:30", "14:30", "15:15", 1, 2)
    assert [(t.entry_ts, t.exit_ts) for t in rising] == [(t.entry_ts, t.exit_ts) for t in base]
    df["oi"] = 2e6 - 100.0 * np.arange(len(df))                                   # OI falling: no new positions
    rd = vpin_states(df, 1, **PARAMS)
    assert not replay_rule(rd, ReplayRule("t", oi_confirm=True), "09:30", "14:30", "15:15", 1, 2)


def test_replay_cost_and_stretch_filters():
    rd = vpin_states(day_with_phases([("10:15", -4.0), ("11:15", +4.0)]), 1, **PARAMS)
    base = replay_rule(rd, ReplayRule("t"), "09:30", "14:30", "15:15", 1, 2)
    assert base
    assert not replay_rule(rd, ReplayRule("t", max_cost_atr=0.25), "09:30", "14:30", "15:15", 1, 2, cost=1000.0)
    cheap = replay_rule(rd, ReplayRule("t", max_cost_atr=0.25), "09:30", "14:30", "15:15", 1, 2, cost=0.01)
    assert [t.entry_ts for t in cheap] == [t.entry_ts for t in base]
    for t in replay_rule(rd, ReplayRule("t", max_vwap_atr=1.5, cdf_min=0.0, flow_min=0.0), "09:30", "14:30", "15:15",
                         1, 9):
        s = next(x for x in rd.states[rd.replay_days[0]] if x.ts == t.entry_ts)
        assert t.direction * (s.px - s.vwap) / s.atr <= 1.5


def test_grid_rows_for_the_entry_filters():
    scalp = ReplayRule("your settings", target_atr=1.5, stop_atr=1.0, time_stop=20)
    names = [r.name for r in replay_grid_rules(scalp)]
    assert len(names) == 19 and names[-5:] == ["OI must rise over 15 min", "at most 1.5 ATR past VWAP",
                                               "at most 3.0 ATR past VWAP", "costs at most 0.15 ATR",
                                               "costs at most 0.25 ATR"]
    assert len(replay_grid_rules(ReplayRule())) == 13
    on = ReplayRule("your settings", oi_confirm=True, max_vwap_atr=1.5, max_cost_atr=0.25)
    names = [r.name for r in replay_grid_rules(on)]
    assert {"no OI filter", "no stretch filter", "no cost filter", "at most 3.0 ATR past VWAP",
            "costs at most 0.15 ATR"} <= set(names) and "at most 1.5 ATR past VWAP" not in names


# ------------------------------------------------------- replay on option prices
NOV30 = date(2026, 11, 30)
EXPIRIES = [date(2026, 11, 23), date(2026, 12, 1), date(2026, 12, 8), date(2026, 12, 15)]


def ist(d, hhmm):
    return int(D.epoch_from_ist(datetime.combine(d, datetime.strptime(hhmm, "%H:%M").time())))


def index_at(t, d=NOV30):
    """The index on the synthetic day: 26000 at 09:15, -4 a minute until 10:30, then flat."""
    return 26000.0 - 4.0 * min(max((t - ist(d, "09:15")) // 60, 0), 75)


def option_bars(side, strike_of, d=NOV30):
    """A day of 1-minute option bars: close = 100 + 0.5 x (moneyness), open 0.5 above, high +1, low -2."""
    ts = np.array([ist(d, "09:15") + 60 * n for n in range(375)], dtype=np.int64)
    s = np.array([index_at(t, d) for t in ts])
    k = np.array([strike_of(x) for x in s])
    c = 100.0 + 0.5 * ((s - k) if side == "CE" else (k - s))
    return {"ts": ts, "open": c + 0.5, "high": c + 1.0, "low": c - 2.0, "close": c, "strike": k,
            "iv": np.full(len(ts), 12.0), "spot": s}


def rolling_fetcher(conv, log):
    """Expired-options series relative to each minute's ATM; conv = +1: "ATM+1" is the next higher strike."""
    def fetch(day, flag, code, label, side):
        log.append((day, flag, code, label, side))
        j = 0 if label == "ATM" else int(label[3:])
        return option_bars(side, lambda s: round(s / 50.0) * 50.0 + conv * j * 50.0, day), ""
    return fetch


def put_trade(exit_at="close", exit_hhmm="09:52", exit_px=25852.0, d=NOV30):
    return ReplayTrade(-1, ist(d, "09:40"), 25904.0, ist(d, exit_hhmm) + 41, exit_px, "target",
                       entry_bar=ist(d, "09:39"), exit_bar=ist(d, exit_hhmm), exit_at=exit_at)


def replay_for(today, rolling=None, listed=None, index=None, max_calls=100, expiries=EXPIRIES):
    st = np.array([ist(NOV30, "09:52")], dtype=np.int64)
    rd = ReplayData(st, np.array([25853.0]), np.array([25855.0]), np.array([25849.0]), np.array([25852.0]),
                    vp_days(st), [int(vp_days(st)[0])], {})

    def missing(*a):
        return None, "not expected"

    return OptionReplay(rd, expiries, "WEEK", 50.0, today, 65, rolling or missing, listed or missing,
                        index or missing, lambda e, s: [25800.0, 25850.0, 25900.0, 25950.0, 26000.0],
                        lambda buy, sell: 50.0, slip_pct=0.2, max_calls=max_calls)


@pytest.mark.parametrize("conv", [1, -1])
def test_option_replay_follows_the_strike_across_atm_labels(conv):
    calls = []
    rep = replay_for(date(2026, 12, 7), rolling=rolling_fetcher(conv, calls))
    f, why = rep.price(put_trade())
    assert why == "" and f.source == "expired" and f.side == "PE" and f.expiry == date(2026, 12, 1) and f.code == 1
    assert f.strike == 25900.0                                   # ATM at 09:39 (index 25904)
    assert f.entry == pytest.approx(98.0 + 0.196)                # close 98.00 + 0.2% slippage
    assert f.exit == pytest.approx(124.0 - 0.248)                # at 09:52 the ATM is 25850: the 25900 put is ATM+1 away
    assert f.net == pytest.approx((f.exit - f.entry) * 65 - 50.0) and f.charges == 50.0
    labels = [c[3] for c in calls]
    assert labels == (["ATM", "ATM+1"] if conv == 1 else ["ATM", "ATM+1", "ATM-1"]) and rep.sign["PE"] == conv
    assert all(c[:3] == (NOV30, "WEEK", 1) for c in calls) and rep.calls == len(calls)
    rep.price(put_trade())                                       # cached: no new calls
    assert rep.calls == len(calls)
    assert rep.checks and rep.checks[0][:3] == (NOV30, 1, "PE") and math.isfinite(rep.checks[0][-1])


def test_option_replay_exit_inside_a_bar():
    rep = replay_for(date(2026, 12, 7), rolling=rolling_fetcher(1, []))
    f, _ = rep.price(put_trade("open"))
    assert f.exit == pytest.approx(124.5 - 0.249)                # the option's open
    f, _ = rep.price(put_trade("level", exit_px=25851.0))        # 1/3 up the futures bar = 2/3 up the put's bar
    assert f.exit == pytest.approx(122.0 + 2.0 / 3.0 * 3.0 - 0.248)


def test_option_replay_listed_contract_and_strike_offset():
    calls = []

    def listed(expiry, strike, side):
        calls.append((expiry, strike, side))
        return option_bars(side, lambda s: strike), ""

    def index():
        b = option_bars("CE", lambda s: 0.0)
        return {"ts": b["ts"], "open": b["spot"], "high": b["spot"], "low": b["spot"], "close": b["spot"],
                "strike": b["strike"]}, ""

    rep = replay_for(NOV30, listed=listed, index=index)          # replayed today: the 1 Dec expiry is still listed
    f, why = rep.price(put_trade())
    assert why == "" and f.source == "listed" and f.strike == 25900.0 and f.expiry == date(2026, 12, 1)
    assert f.entry == pytest.approx(98.196) and f.exit == pytest.approx(123.752)
    f, _ = rep.price(put_trade(), offset=1)                      # one strike in the money: the 25950 put
    assert f.strike == 25950.0 and f.entry == pytest.approx(123.0 + 0.246)
    assert calls == [(date(2026, 12, 1), 25900.0, "PE"), (date(2026, 12, 1), 25950.0, "PE")]
    assert rep.calls == 3                                        # the index once, each contract once
    ce = ReplayTrade(1, ist(NOV30, "09:40"), 25904.0, ist(NOV30, "09:52"), 25852.0, "stop",
                     entry_bar=ist(NOV30, "09:39"), exit_bar=ist(NOV30, "09:52"))
    f, _ = rep.price(ce, offset=1)
    assert f.side == "CE" and f.strike == 25850.0 and f.net < 0  # ITM call: the lower strike
    late = ReplayTrade(-1, ist(NOV30, "10:41"), 25700.0, ist(NOV30, "10:52"), 25700.0, "stop",
                       entry_bar=ist(NOV30, "10:40"), exit_bar=ist(NOV30, "10:52"))
    # the index (25700) is 2 strikes below the lowest listed one (25800): no ATM contract to price
    assert rep.price(late) == (None, "strike outside the listed range")


def test_option_replay_reasons_it_cannot_price():
    today = date(2027, 1, 5)
    many = [date(2026, 12, 1), date(2026, 12, 8), date(2026, 12, 15), date(2026, 12, 22), date(2026, 12, 29)]
    rep = replay_for(today, rolling=rolling_fetcher(1, []), expiries=many)
    assert rep.price(put_trade(), min_days=25) == (None, "expiry beyond the data's far one")
    assert rep.price(put_trade(), min_days=60) == (None, "no expiry far enough")
    # the next expiry (code 2) has data up to 3 strikes from the ATM: by 10:30 the index fell 200 points
    assert rep.price(put_trade(exit_hhmm="10:30", exit_px=25700.0), min_days=3) == \
        (None, "strike outside the data's ATM range")
    failing = replay_for(today, rolling=lambda *a: (None, "API data DH-907"), expiries=many)
    assert failing.price(put_trade()) == (None, "API data DH-907")
    assert failing.price(put_trade()) == (None, "API data DH-907") and failing.calls == 1     # failures are cached
    capped = replay_for(today, rolling=rolling_fetcher(1, []), max_calls=1, expiries=many)
    assert capped.price(put_trade()) == (None, "option-data call limit reached")   # ATM+1 needed at the exit
    fills = [capped.price(put_trade()), (None, "x"), (None, "x")]
    assert option_reasons(fills) == {"option-data call limit reached": 1, "x": 2}
    good = replay_for(date(2026, 12, 7), rolling=rolling_fetcher(1, []))
    t = put_trade()
    st = option_stats([t, t], [good.price(t), (None, "x")], [int(vp_days([t.entry_ts])[0])])
    assert st["n"] == 1 and st["win"] == 1.0 and st["total"] == pytest.approx(good.price(t)[0].net)


def test_implied_days():
    price = 26000 * 0.12 * math.sqrt(7 / 365.0) / math.sqrt(2 * math.pi)     # Bachelier ATM, 7 days at 12%
    assert implied_days(price, 26000.0, 26000.0, 12.0, True) == pytest.approx(7.0, rel=1e-4)
    assert implied_days(price, 26000.0, 26000.0, 12.0, False) == pytest.approx(7.0, rel=1e-4)
    assert implied_days(price + 50, 26050.0, 26000.0, 12.0, True) > 7.0 > implied_days(price, 26050.0, 26000.0, 12.0)
    assert implied_days(40.0, 26100.0, 26000.0, 12.0, True) == 0.0          # below intrinsic value
    assert math.isnan(implied_days(100.0, 26000.0, 26000.0, float("nan"))) and math.isnan(implied_days(0, 1, 1, 12))


def test_expiry_code_verdict():
    t = ist(NOV30, "09:30")                                      # 1 Dec 15:30 is 1.25 days later
    row = (NOV30, 1, "PE", t, 25950.0, 107.0, 12.0, 25936.0, date(2026, 12, 1))
    med, n, ok = expiry_code_verdict([row + (2.0,), row + (2.6,), row + (float("nan"),)], "WEEK")
    assert n == 2 and ok and med == pytest.approx(1.05)
    med, n, ok = expiry_code_verdict([row + (8.4,), row + (8.1,)], "WEEK")    # a week further out: codes shifted
    assert n == 2 and not ok and med == pytest.approx(7.0)
    assert expiry_code_verdict([row + (8.4,)], "MONTH")[2]                    # monthly expiries are further apart
    assert expiry_code_verdict([], "WEEK")[1:] == (0, True)
