import logging

import numpy as np
import pandas as pd
import ta

from src.config import (
    ATR_PERIOD,
    ATR_SL_MULTIPLIER,
    CAPITAL,
    EMA_FAST,
    EMA_SLOW,
    LOT_SIZE,
    MAX_RISK_PER_TRADE,
    RSI_OVERBOUGHT,
    RSI_OVERSOLD,
    RSI_PERIOD,
)

logger = logging.getLogger(__name__)

SIGNAL_LONG = "LONG"
SIGNAL_SHORT = "SHORT"
SIGNAL_NONE = "NONE"


def compute_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Add EMA, RSI, and ATR to the dataframe."""
    df = df.copy()
    df["ema_fast"] = ta.trend.ema_indicator(df["close"], window=EMA_FAST)
    df["ema_slow"] = ta.trend.ema_indicator(df["close"], window=EMA_SLOW)
    df["rsi"] = ta.momentum.rsi(df["close"], window=RSI_PERIOD)
    df["atr"] = ta.volatility.average_true_range(
        df["high"], df["low"], df["close"], window=ATR_PERIOD
    )
    return df


def generate_signal(df: pd.DataFrame) -> str:
    """
    Signal logic:
    LONG  — EMA fast crosses above EMA slow AND RSI < overbought
    SHORT — EMA fast crosses below EMA slow AND RSI > oversold
    """
    if len(df) < max(EMA_SLOW, RSI_PERIOD) + 2:
        return SIGNAL_NONE

    df = compute_indicators(df)
    latest = df.iloc[-1]
    prev = df.iloc[-2]

    ema_cross_up = prev["ema_fast"] < prev["ema_slow"] and latest["ema_fast"] > latest["ema_slow"]
    ema_cross_down = prev["ema_fast"] > prev["ema_slow"] and latest["ema_fast"] < latest["ema_slow"]

    if ema_cross_up and latest["rsi"] < RSI_OVERBOUGHT:
        return SIGNAL_LONG
    if ema_cross_down and latest["rsi"] > RSI_OVERSOLD:
        return SIGNAL_SHORT
    return SIGNAL_NONE


def calculate_trade_levels(df: pd.DataFrame, signal: str) -> dict:
    """Calculate entry, stop-loss, target, and quantity."""
    df = compute_indicators(df)
    latest = df.iloc[-1]

    entry = float(latest["close"])
    atr = float(latest["atr"])
    sl_distance = atr * ATR_SL_MULTIPLIER

    if signal == SIGNAL_LONG:
        stop_loss = entry - sl_distance
        target = entry + sl_distance * 2
    else:
        stop_loss = entry + sl_distance
        target = entry - sl_distance * 2

    risk_amount = CAPITAL * MAX_RISK_PER_TRADE
    risk_per_lot = sl_distance * LOT_SIZE
    quantity = max(1, int(risk_amount / risk_per_lot)) if risk_per_lot > 0 else 1

    return {
        "entry": round(entry, 2),
        "stop_loss": round(stop_loss, 2),
        "target": round(target, 2),
        "quantity": quantity,
        "atr": round(atr, 2),
    }
