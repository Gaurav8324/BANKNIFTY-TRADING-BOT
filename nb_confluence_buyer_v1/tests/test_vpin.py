"""VPIN engine: BVC classification, volume buckets, VPIN, percentile, net flow and the S5 signal."""

import math
from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest

import data as D
import main
from fake_dhan import make_minute_history
from vpin import (VpinResult, compute_vpin, s5_vpin, vp_bucket_sizes, vp_buy_share, vp_fill_buckets, vp_hhmm,
                  vp_price_changes, vp_series, vpin_flow_against, vpin_replay)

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
