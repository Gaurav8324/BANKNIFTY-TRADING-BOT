import logging
from dataclasses import dataclass, field
from datetime import datetime, date

import pytz

from src.data_fetcher import fetch_ohlcv, get_current_price, is_market_open
from src.notifier import WhatsAppNotifier
from src.strategy import (
    SIGNAL_LONG,
    SIGNAL_NONE,
    SIGNAL_SHORT,
    calculate_trade_levels,
    generate_signal,
)

logger = logging.getLogger(__name__)
IST = pytz.timezone("Asia/Kolkata")


@dataclass
class Position:
    signal: str
    entry_price: float
    stop_loss: float
    target: float
    quantity: int
    entry_time: datetime = field(default_factory=lambda: datetime.now(IST))


class BankNiftyBot:
    def __init__(self, notifier: WhatsAppNotifier):
        self.notifier = notifier
        self.position: Position | None = None
        self.daily_trades: list[dict] = []
        self.daily_pnl: float = 0.0
        self._last_summary_date: date | None = None
        self._market_was_open: bool = False

    def scan(self) -> None:
        """Single scan cycle — called by scheduler every N seconds."""
        if not is_market_open():
            if self._market_was_open:
                self._on_market_close()
            self._market_was_open = False
            return

        if not self._market_was_open:
            self._on_market_open()
        self._market_was_open = True

        df = fetch_ohlcv()
        if df.empty:
            logger.warning("Empty dataframe; skipping scan cycle.")
            return

        if self.position:
            self._manage_position(df)
        else:
            self._look_for_entry(df)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _on_market_open(self) -> None:
        price = get_current_price()
        if price:
            self.notifier.send_market_open(price)
        self.daily_trades = []
        self.daily_pnl = 0.0
        logger.info("Market opened. Bot is active.")

    def _on_market_close(self) -> None:
        if self.position:
            self._exit_position("Market Close")
        self.notifier.send_market_close()
        self.notifier.send_daily_summary(self.daily_trades, self.daily_pnl)
        logger.info("Market closed. Daily P&L: %.2f", self.daily_pnl)

    def _look_for_entry(self, df) -> None:
        signal = generate_signal(df)
        if signal == SIGNAL_NONE:
            return

        levels = calculate_trade_levels(df, signal)
        self.position = Position(
            signal=signal,
            entry_price=levels["entry"],
            stop_loss=levels["stop_loss"],
            target=levels["target"],
            quantity=levels["quantity"],
        )
        self.notifier.send_trade_entry(
            signal=signal,
            price=levels["entry"],
            stop_loss=levels["stop_loss"],
            target=levels["target"],
            quantity=levels["quantity"],
        )
        logger.info("Entered %s at %.2f (SL: %.2f, TP: %.2f)", signal, levels["entry"], levels["stop_loss"], levels["target"])

    def _manage_position(self, df) -> None:
        current_price = float(df.iloc[-1]["close"])
        pos = self.position

        if pos.signal == SIGNAL_LONG:
            if current_price <= pos.stop_loss:
                self._exit_position("Stop Loss", current_price)
            elif current_price >= pos.target:
                self._exit_position("Target Hit", current_price)
        elif pos.signal == SIGNAL_SHORT:
            if current_price >= pos.stop_loss:
                self._exit_position("Stop Loss", current_price)
            elif current_price <= pos.target:
                self._exit_position("Target Hit", current_price)

    def _exit_position(self, reason: str, exit_price: float | None = None) -> None:
        pos = self.position
        if exit_price is None:
            exit_price = get_current_price() or pos.entry_price

        if pos.signal == SIGNAL_LONG:
            pnl = (exit_price - pos.entry_price) * pos.quantity * 15
        else:
            pnl = (pos.entry_price - exit_price) * pos.quantity * 15

        self.daily_pnl += pnl
        trade = {
            "signal": pos.signal,
            "entry": pos.entry_price,
            "exit": exit_price,
            "pnl": pnl,
            "reason": reason,
        }
        self.daily_trades.append(trade)

        self.notifier.send_trade_exit(
            signal=pos.signal,
            entry_price=pos.entry_price,
            exit_price=exit_price,
            pnl=pnl,
            quantity=pos.quantity,
            reason=reason,
        )
        logger.info("Exited %s at %.2f | P&L: %.2f | Reason: %s", pos.signal, exit_price, pnl, reason)
        self.position = None
