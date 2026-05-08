import logging
from datetime import datetime, timedelta

import pandas as pd
import pytz
import yfinance as yf

from src.config import SYMBOL

logger = logging.getLogger(__name__)

IST = pytz.timezone("Asia/Kolkata")


def fetch_ohlcv(period: str = "5d", interval: str = "5m") -> pd.DataFrame:
    """Fetch OHLCV data for BANKNIFTY from Yahoo Finance."""
    try:
        ticker = yf.Ticker(SYMBOL)
        df = ticker.history(period=period, interval=interval)
        if df.empty:
            logger.warning("No data returned for %s", SYMBOL)
            return pd.DataFrame()
        df.index = df.index.tz_convert(IST)
        df = df[["Open", "High", "Low", "Close", "Volume"]].copy()
        df.columns = ["open", "high", "low", "close", "volume"]
        return df
    except Exception as e:
        logger.error("Failed to fetch market data: %s", e)
        return pd.DataFrame()


def get_current_price() -> float | None:
    """Return the latest BANKNIFTY price."""
    try:
        ticker = yf.Ticker(SYMBOL)
        info = ticker.fast_info
        return float(info.last_price)
    except Exception as e:
        logger.error("Failed to get current price: %s", e)
        return None


def is_market_open() -> bool:
    now = datetime.now(IST)
    if now.weekday() >= 5:  # Saturday/Sunday
        return False
    market_open = now.replace(hour=9, minute=15, second=0, microsecond=0)
    market_close = now.replace(hour=15, minute=30, second=0, microsecond=0)
    return market_open <= now <= market_close
