import math
from datetime import datetime

import pytest

import data as D
from conftest import make_cfg
from risk import (ChargeModel, DayRisk, pause_windows, round_tick, scalp_exit, scalp_plan, stop_limit_price,
                  trailing_stop)


def ts(hhmmss, day="2026-12-07"):
    return D.epoch_from_ist(datetime.fromisoformat("%sT%s" % (day, hhmmss)))


@pytest.fixture
def risk(cfg):
    return DayRisk(cfg, ChargeModel(cfg))


def test_round_tick():
    assert round_tick(101.03, 0.05, "up") == 101.05
    assert round_tick(101.03, 0.05, "down") == 101.0
    assert round_tick(101.03, 0.05) == 101.05
    assert round_tick(75.0, 0.05, "up") == 75.0


def test_charges_estimate(cfg):
    cm = ChargeModel(cfg)
    buy = cm.order("BUY", 100 * 65)            # Rs 6,500 premium
    sell = cm.order("SELL", 100 * 65)
    # brokerage 20 + txn 0.03503% + SEBI + IPFT, GST 18% on those; stamp on buy, STT on sell
    gst_base = 20 + 6500 * (0.0003503 + 0.000001 + 0.000005)
    assert buy == pytest.approx(gst_base * 1.18 + 6500 * 0.00003, rel=1e-9)
    assert sell == pytest.approx(gst_base * 1.18 + 6500 * 0.0015, rel=1e-9)
    assert cm.round_trip(6500, 6500) == pytest.approx(buy + sell)
    assert cm.order("SELL", 0) == 0.0


def test_initial_stop_25_percent(risk):
    trig, dist, note = risk.initial_stop(100.0, 65, 0.05)
    assert trig == 75.0 and dist == pytest.approx(25.0) and "25%" in note


def test_initial_stop_limited_by_budget(cfg):
    r = DayRisk(cfg, ChargeModel(cfg))
    r.realized_gross = -800.0                 # Rs 1,200 of the Rs 2,000 cap left
    trig, dist, note = r.initial_stop(100.0, 65, 0.05, est_round_trip_charges=100.0)
    assert dist == pytest.approx((1200 - 100) / 65)          # 16.92 < 25
    assert trig == round_tick(100 - dist, 0.05, "up") and "budget" in note


def test_initial_stop_skips_when_tighter_than_10_percent(cfg):
    r = DayRisk(cfg, ChargeModel(cfg))
    r.realized_gross = -1500.0               # Rs 500 left -> 7.7 points on 65 qty = 7.7%
    trig, dist, note = r.initial_stop(100.0, 65, 0.05)
    assert trig is None and "tighter than 10%" in note


def test_initial_stop_scalp_floor_accepts_a_backstop_beyond_the_scalp_stop(cfg):
    r = DayRisk(cfg, ChargeModel(cfg))
    r.realized_gross = -(2000.0 - 7 * 65)    # 7 points on 65 qty = 7% of premium: below the 10% rule
    trig, dist, note = r.initial_stop(100.0, 65, 0.05)
    assert trig is None and "tighter than 10%" in note
    trig, dist, note = r.initial_stop(100.0, 65, 0.05, min_dist=5.0)  # the scalp stop costs ~5 points
    assert dist == pytest.approx(7.0) and trig == 93.0
    assert "budget" in note and "backstop beyond the scalp stop's expected 5.00" in note
    trig, dist, note = r.initial_stop(100.0, 65, 0.05, min_dist=8.0)  # the backstop would sit inside it
    assert trig is None and "tighter than the scalp stop's expected premium move 8.00" in note


def test_initial_stop_scalp_floor_never_raises_the_10_percent_rule(cfg):
    r = DayRisk(cfg, ChargeModel(cfg))
    trig, dist, note = r.initial_stop(100.0, 65, 0.05, min_dist=30.0)  # wider than 10%: plain rules apply
    assert trig == 75.0 and "25%" in note and "backstop" not in note
    r.realized_gross = -(2000.0 - 9 * 65)
    trig, dist, note = r.initial_stop(100.0, 65, 0.05, min_dist=12.0)
    assert trig is None and "tighter than 10%" in note
    r.realized_gross = -2000.0                # nothing left: never a zero-distance stop
    trig, dist, note = r.initial_stop(100.0, 65, 0.05, min_dist=0.0)
    assert trig is None


def test_loss_cap_includes_open_mtm_and_charges(risk):
    risk.realized_gross = -1000.0
    risk.charges = 100.0
    assert not risk.loss_cap_hit(open_mtm=-850.0, open_exit_charges=40.0)     # -1990
    assert risk.loss_cap_hit(open_mtm=-870.0, open_exit_charges=40.0)         # -2010
    assert risk.remaining_budget() == pytest.approx(900.0)


def test_breakeven_and_trailing(cfg):
    entry, tick = 100.0, 0.05
    # +15%: nothing
    assert trailing_stop(entry, 115, 115, 75, False, cfg, tick)[0] is None
    # +20%: SL to entry
    sl, be, note = trailing_stop(entry, 120, 120, 75, False, cfg, tick)
    assert sl == 100.0 and be and "breakeven" in note
    # +25% after breakeven: nothing new
    assert trailing_stop(entry, 125, 125, 100, True, cfg, tick)[0] is None
    # +40%: trail 15% below the high (140 * 0.85 = 119)
    sl, be, note = trailing_stop(entry, 140, 140, 100, True, cfg, tick)
    assert sl == 119.0 and "trail" in note
    # high moved by less than the 1%-of-premium step: no modification
    assert trailing_stop(entry, 141, 141, 119, True, cfg, tick)[0] is None
    # by enough: modify
    assert trailing_stop(entry, 141.2, 141.2, 119, True, cfg, tick)[0] == 120.0
    # a jump straight to +35% does both at once (breakeven superseded by the trail)
    sl, be, _ = trailing_stop(entry, 135, 135, 75, False, cfg, tick)
    assert be and sl == round_tick(135 * 0.85, tick, "down")


def test_stop_limit_price_buffer(cfg):
    assert stop_limit_price(100.0, 0.05, cfg) == 95.0           # 5% buffer
    assert stop_limit_price(1.0, 0.05, cfg) == 0.9              # min 2 ticks
    assert stop_limit_price(0.05, 0.05, cfg) == 0.05            # never below one tick


def test_entry_block_reasons(cfg):
    r = DayRisk(cfg, ChargeModel(cfg))
    b = ts("10:00:00")
    assert r.entry_block_reason(b, "10:00", 0) == ""
    assert "entry window" in r.entry_block_reason(ts("09:25:00"), "09:25", 0)
    assert r.entry_block_reason(ts("09:30:00"), "09:30", 0) == ""
    assert r.entry_block_reason(ts("14:30:00"), "14:30", 0) == ""
    assert "entry window" in r.entry_block_reason(ts("14:35:00"), "14:35", 0)
    assert "open positions" in r.entry_block_reason(b, "10:00", 1)
    r.entries = 2
    assert "max entries" in r.entry_block_reason(b, "10:00", 0)
    r.entries = 1
    r.halt("test")
    assert r.entry_block_reason(b, "10:00", 0).startswith("halted")


def test_cooldown_one_full_candle(cfg):
    r = DayRisk(cfg, ChargeModel(cfg))
    r.last_exit_ts = ts("10:07:30")
    # candle 10:05-10:10 contains the exit; 10:10-10:15 is the full candle to wait
    assert "cooldown" in r.entry_block_reason(ts("10:10:00"), "10:10", 0)
    assert "cooldown" not in r.entry_block_reason(ts("10:15:00"), "10:15", 0)
    r.last_exit_ts = ts("10:10:00")          # exit exactly at a boundary: 10:10-10:15 is a full candle
    assert "cooldown" in r.entry_block_reason(ts("10:10:00"), "10:10", 0)
    assert r.entry_block_reason(ts("10:15:00"), "10:15", 0) == ""
    r.last_exit_ts = ts("10:10:00.5")
    assert "cooldown" in r.entry_block_reason(ts("10:15:00"), "10:15", 0)
    assert r.entry_block_reason(ts("10:20:00"), "10:20", 0) == ""


def test_config_override_rejects_unknown_keys():
    with pytest.raises(KeyError):
        make_cfg(NOT_A_SETTING=1)


# ------------------------------------------------------------------ entry pause
def test_pause_windows_parse():
    assert pause_windows("") == [] and pause_windows(None) == []
    assert pause_windows("11:30-13:15") == [("11:30", "13:15")]
    assert pause_windows(" 9:30 - 9:45, 14:00-14:10;") == [("09:30", "09:45"), ("14:00", "14:10")]
    for bad in ("11:30", "13:15-11:30", "11:30-11:30", "25:00-26:00", "11.30-12.00", "11:3-12:00"):
        with pytest.raises(ValueError):
            pause_windows(bad)


def test_entry_pause_blocks_new_entries():
    from conftest import make_cfg
    cfg = make_cfg(ENTRY_PAUSE="11:30-13:15")
    r = DayRisk(cfg, ChargeModel(cfg))
    assert r.entry_block_reason(ts("11:25:00"), "11:25", 0) == ""
    assert r.entry_block_reason(ts("11:30:00"), "11:30", 0) == "entry pause 11:30-13:15"
    assert r.entry_block_reason(ts("13:10:00"), "13:10", 0) == "entry pause 11:30-13:15"
    assert r.entry_block_reason(ts("13:15:00"), "13:15", 0) == ""


# ---------------------------------------------------------------- scalp exits
def test_scalp_plan_levels():
    p = scalp_plan(+1, 26000.0, 20.0, 1000.0, target_atr=1.5, stop_atr=1.0, time_stop_minutes=20)
    assert (p.target, p.stop, p.deadline) == (26030.0, 25980.0, 2200.0) and math.isnan(p.be_trigger)
    p = scalp_plan(-1, 26000.0, 20.0, 1000.0, target_atr=1.5, stop_atr=1.0, time_stop_minutes=0, breakeven_atr=0.5)
    assert (p.target, p.stop, p.deadline, p.be_trigger) == (25970.0, 26020.0, 0.0, 25990.0)
    p = scalp_plan(+1, 100.0, 10.0, 0.0, target_atr=0, stop_atr=0, time_stop_minutes=5)
    assert math.isnan(p.target) and math.isnan(p.stop) and p.deadline == 300.0


def test_scalp_exit_order_breakeven_and_stale_price():
    p = scalp_plan(+1, 100.0, 10.0, 0.0, target_atr=1.5, stop_atr=1.0, time_stop_minutes=20, breakeven_atr=1.0)
    assert scalp_exit(p, 100.0, 60.0)[0] == ""
    assert scalp_exit(p, 90.0, 60.0) == ("stop", 90.0)
    assert scalp_exit(p, 115.0, 60.0) == ("target", 115.0)
    assert scalp_exit(p, 105.0, 1200.0)[0] == "time"                 # 20 minutes after entry
    assert scalp_exit(p, float("nan"), 1200.0)[0] == "time"          # needs no price
    assert scalp_exit(p, float("nan"), 60.0)[0] == ""                # stale price: nothing else is decided
    assert scalp_exit(p, 110.0, 60.0)[0] == "" and p.be_done and p.stop == 100.0   # +1 ATR: stop -> entry
    assert scalp_exit(p, 100.5, 70.0)[0] == "" and scalp_exit(p, 100.0, 80.0) == ("stop", 100.0)
    s = scalp_plan(-1, 100.0, 10.0, 0.0, target_atr=1.0, stop_atr=0.5, time_stop_minutes=0, breakeven_atr=2.0)
    assert scalp_exit(s, 105.0, 1e9) == ("stop", 105.0) and scalp_exit(s, 90.0, 1e9) == ("target", 90.0)
    s = scalp_plan(-1, 100.0, 10.0, 0.0, target_atr=0, stop_atr=0.5, time_stop_minutes=0, breakeven_atr=0.2)
    scalp_exit(s, 97.0, 1.0)
    assert s.be_done and s.stop == 100.0                             # tighter: from 105 to the entry
