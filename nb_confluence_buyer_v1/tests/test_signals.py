import numpy as np
import pandas as pd

import signals as S


def test_ema_matches_pandas_adjust_false():
    x = np.random.default_rng(1).normal(100, 5, 200)
    ref = pd.Series(x).ewm(span=9, adjust=False).mean().to_numpy()
    assert np.allclose(S.ema(x, 9), ref, atol=1e-10)


def _flat_then(values_tail, base=100.0, n_flat=30):
    return np.r_[np.full(n_flat, base), np.asarray(values_tail, dtype=float)]


# ------------------------------------------------------------------- S1 (OI)
def test_s1_long_buildup_bullish():
    oi = _flat_then([100, 99, 98, 104, 106], base=100)       # crosses above EMA9 two bars ago, still rising
    close = _flat_then([10, 10, 10, 10.5, 11], base=10)       # futures close up on the candle
    sig = S.s1_oi(close, oi)
    assert sig.direction == 1, sig.reason
    assert sig.reason == "long buildup"
    assert sig.values["oi"] > sig.values["oi_ema"]


def test_s1_short_buildup_bearish():
    oi = _flat_then([100, 99, 98, 104, 106], base=100)
    close = _flat_then([10, 10, 10, 10.5, 10.2], base=10)     # futures close down while OI rises
    sig = S.s1_oi(close, oi)
    assert sig.direction == -1 and sig.reason == "short buildup"


def test_s1_oi_below_ema_no_trade():
    oi = _flat_then([100, 101, 102, 98, 96], base=100)
    close = _flat_then([10, 10.1, 10.2, 10.3, 10.4], base=10)
    sig = S.s1_oi(close, oi)
    assert sig.direction == 0 and sig.reason == "OI below EMA9"


def test_s1_cross_older_than_lookback_ignored():
    oi = _flat_then([95, 101, 102, 103, 104, 105, 106], base=100)   # crossed 5 bars ago
    close = _flat_then(np.linspace(10, 11, 7), base=10)
    sig = S.s1_oi(close, oi)
    assert sig.direction == 0 and "no cross" in sig.reason


def test_s1_oi_must_rise_on_the_candle():
    oi = _flat_then([100, 98, 104, 106, 105], base=100)        # above EMA but fell on the last candle
    close = _flat_then([10, 10, 10.2, 10.4, 10.6], base=10)
    sig = S.s1_oi(close, oi)
    assert sig.direction == 0 and "not rising" in sig.reason


def test_s1_missing_oi_and_warmup():
    oi = _flat_then([100, 99, 98, 104, np.nan], base=100)
    close = _flat_then([10, 10, 10, 10.5, 11], base=10)
    assert "missing" in S.s1_oi(close, oi).reason
    assert "warm-up" in S.s1_oi(close[-5:], oi[-5:]).reason


def test_s1_history_without_oi_uses_live_oi_run():
    # history API returned no OI (NaN) -> only today's live OI snapshots exist
    live = _flat_then([100, 99, 98, 104, 106], base=100, n_flat=10)        # 15 candles with OI
    close = _flat_then([10, 10, 10, 10.5, 11], base=10, n_flat=10)
    oi = np.r_[np.full(400, np.nan), live]
    close = np.r_[np.full(400, 10.0), close]
    sig = S.s1_oi(close, oi)
    assert sig.direction == 1 and sig.reason == "long buildup", sig.reason
    # fewer than 13 candles with OI so far -> wait
    short = np.r_[np.full(400, np.nan), live[-12:]]
    sig = S.s1_oi(close[-len(short):], short)
    assert sig.direction == 0 and "12/13" in sig.reason


# ----------------------------------------------------------------- S2 (price)
def test_s2_cross_above_bullish_and_mirror():
    up = _flat_then([100, 99.8, 99.6, 100.5, 101.0], base=100)
    sig = S.s2_price(up)
    assert sig.direction == 1, sig.reason
    down = _flat_then([100, 100.2, 100.4, 99.5, 99.0], base=100)
    sig = S.s2_price(down)
    assert sig.direction == -1, sig.reason


def test_s2_no_fresh_cross():
    trend = np.linspace(100, 110, 60)            # above EMA for a long time
    sig = S.s2_price(trend)
    assert sig.direction == 0 and "no fresh cross" in sig.reason


def test_s2_whipsaw_filter():
    chop = _flat_then([101, 99, 101, 99, 101, 99.5, 101.5], base=100)   # many EMA9 crosses in 6 bars
    sig = S.s2_price(chop)
    assert sig.direction == 0 and sig.reason.startswith("whipsaw"), sig.reason
    assert sig.values["crosses6"] > 2


def test_count_crosses_window():
    a = np.array([1, 3, 1, 3, 1, 3, 1, 3], dtype=float)
    b = np.full(8, 2.0)
    assert S.count_crosses(a, b, 6) == 6
    assert S.count_crosses(a, b, 2) == 2


def test_ema_exit_rule():
    up_then_down = _flat_then([100, 101, 102, 103, 99], base=100)
    hit, e = S.ema_exit(up_then_down, +1)
    assert hit and e > 99
    hit, _ = S.ema_exit(up_then_down, -1)
    assert not hit


# ------------------------------------------------------------- S3 (order flow)
def _flow(**kw):
    f = {"present": True, "complete": True, "volume": 10000.0, "delta": 1500.0, "imbalance": 1.3,
         "depth_samples": 290, "depth_src": "20", "max_gap": 2.0}
    f.update(kw)
    return f


def test_s3_all_three_agree():
    sig = S.s3_orderflow(_flow(), fut_close=26010.0, vwap=26000.0)
    assert sig.direction == 1, sig.reason
    sig = S.s3_orderflow(_flow(delta=-1500.0, imbalance=0.8), fut_close=25990.0, vwap=26000.0)
    assert sig.direction == -1, sig.reason


def test_s3_delta_needs_10_percent_of_volume():
    sig = S.s3_orderflow(_flow(delta=900.0), 26010.0, 26000.0)
    assert sig.direction == 0 and "delta +0" in sig.reason
    sig = S.s3_orderflow(_flow(delta=1000.0), 26010.0, 26000.0)     # exactly 10% passes
    assert sig.direction == 1


def test_s3_imbalance_thresholds_and_vwap():
    assert S.s3_orderflow(_flow(imbalance=1.19), 26010.0, 26000.0).direction == 0
    assert S.s3_orderflow(_flow(imbalance=1.2), 26010.0, 26000.0).direction == 1
    assert S.s3_orderflow(_flow(delta=-2000.0, imbalance=0.83), 25990.0, 26000.0).direction == -1
    assert S.s3_orderflow(_flow(), 25990.0, 26000.0).direction == 0          # below VWAP


def test_s3_data_quality_gates():
    assert "partial" in S.s3_orderflow(_flow(complete=False), 26010.0, 26000.0).reason
    assert "gap" in S.s3_orderflow(_flow(max_gap=45.0), 26010.0, 26000.0).reason
    assert "depth samples" in S.s3_orderflow(_flow(depth_samples=10), 26010.0, 26000.0).reason
    assert S.s3_orderflow(None, 26010.0, 26000.0).direction == 0
    assert S.s3_orderflow(_flow(imbalance=float("nan")), 26010.0, 26000.0).direction == 0


def test_ema_exit_modes():
    above = [100.0] * 20 + [101.0, 102.0, 103.0]
    cross = above + [90.0]                       # crosses below EMA9 on the last candle
    stay = cross + [89.0]                        # still below, no fresh cross
    assert S.ema_exit(cross, +1, mode="close")[0] and S.ema_exit(cross, +1, mode="cross")[0]
    assert S.ema_exit(stay, +1, mode="close")[0] and not S.ema_exit(stay, +1, mode="cross")[0]
    assert not S.ema_exit(cross, +1, mode="off")[0]
    assert not S.ema_exit(cross, -1, mode="cross")[0]


def test_config_snapshot_lists_every_config_setting():
    import ast
    from pathlib import Path
    import main
    src = Path(main.__file__).read_text(encoding="utf-8").split("# ============================ END OF CONFIG")[0]
    keys = {t.id for n in ast.parse(src).body if isinstance(n, ast.Assign)
            for t in n.targets if isinstance(t, ast.Name) and t.id.isupper()}
    assert keys and keys == set(main._CONFIG)


def test_candle_atr_resets_the_previous_close_at_each_session():
    import data as D
    from datetime import datetime
    t = [int(D.epoch_from_ist(datetime(2026, 12, d, 15, m))) for d, m in ((4, 20), (4, 25), (7, 15), (7, 20))]
    highs, lows, closes = [105.0, 104.0, 151.0, 152.0], [95.0, 100.0, 149.0, 148.0], [100.0, 102.0, 150.0, 149.0]
    a = S.candle_atr(t, highs, lows, closes, period=2)
    # true ranges: 10, 4 (|104-100| = 4 = high-low), 2 (gap from 102 to 151 ignored), 4 -> mean of the last two
    assert np.isnan(a[0]) and a[1:].tolist() == [7.0, 3.0, 3.0]
    a = S.candle_atr(t, [105.0, 110.0, 151.0, 152.0], [95.0, 109.0, 149.0, 148.0], closes, period=1)
    assert a.tolist() == [10.0, 10.0, 2.0, 4.0]                      # 110 - previous close 100 = 10 > 1
    assert S.candle_atr([], [], [], []).size == 0
