import logging
from twilio.rest import Client
from src.config import (
    TWILIO_ACCOUNT_SID,
    TWILIO_AUTH_TOKEN,
    TWILIO_WHATSAPP_FROM,
    WHATSAPP_TO,
)

logger = logging.getLogger(__name__)


class WhatsAppNotifier:
    def __init__(self):
        if not all([TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, WHATSAPP_TO]):
            raise ValueError(
                "Missing Twilio credentials. Check TWILIO_ACCOUNT_SID, "
                "TWILIO_AUTH_TOKEN, and WHATSAPP_TO in your .env file."
            )
        self.client = Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)

    def send(self, message: str) -> bool:
        try:
            msg = self.client.messages.create(
                from_=TWILIO_WHATSAPP_FROM,
                to=WHATSAPP_TO,
                body=message,
            )
            logger.info("WhatsApp sent: %s", msg.sid)
            return True
        except Exception as e:
            logger.error("WhatsApp send failed: %s", e)
            return False

    def send_trade_entry(
        self,
        signal: str,
        price: float,
        stop_loss: float,
        target: float,
        quantity: int,
    ) -> bool:
        direction = "BUY" if signal == "LONG" else "SELL"
        emoji = "📈" if signal == "LONG" else "📉"
        message = (
            f"{emoji} *BANKNIFTY {direction} SIGNAL*\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"Entry Price : ₹{price:,.2f}\n"
            f"Stop Loss   : ₹{stop_loss:,.2f}\n"
            f"Target      : ₹{target:,.2f}\n"
            f"Quantity    : {quantity} lots\n"
            f"Risk/Reward : 1:{abs(target - price) / abs(price - stop_loss):.1f}\n"
            f"━━━━━━━━━━━━━━━━━━"
        )
        return self.send(message)

    def send_trade_exit(
        self,
        signal: str,
        entry_price: float,
        exit_price: float,
        pnl: float,
        quantity: int,
        reason: str,
    ) -> bool:
        result = "PROFIT" if pnl >= 0 else "LOSS"
        emoji = "✅" if pnl >= 0 else "🛑"
        message = (
            f"{emoji} *BANKNIFTY {result} BOOKED*\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"Direction   : {signal}\n"
            f"Entry       : ₹{entry_price:,.2f}\n"
            f"Exit        : ₹{exit_price:,.2f}\n"
            f"P&L         : ₹{pnl:,.2f}\n"
            f"Quantity    : {quantity} lots\n"
            f"Exit Reason : {reason}\n"
            f"━━━━━━━━━━━━━━━━━━"
        )
        return self.send(message)

    def send_daily_summary(self, trades: list, total_pnl: float) -> bool:
        wins = sum(1 for t in trades if t.get("pnl", 0) >= 0)
        losses = len(trades) - wins
        win_rate = (wins / len(trades) * 100) if trades else 0
        emoji = "🟢" if total_pnl >= 0 else "🔴"
        message = (
            f"{emoji} *DAILY SUMMARY - BANKNIFTY*\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"Total Trades : {len(trades)}\n"
            f"Wins         : {wins} | Losses: {losses}\n"
            f"Win Rate     : {win_rate:.1f}%\n"
            f"Total P&L    : ₹{total_pnl:,.2f}\n"
            f"━━━━━━━━━━━━━━━━━━"
        )
        return self.send(message)

    def send_market_open(self, banknifty_price: float) -> bool:
        return self.send(
            f"🔔 *Market Open - BANKNIFTY*\n"
            f"Opening Price: ₹{banknifty_price:,.2f}\n"
            f"Bot is active and scanning for signals."
        )

    def send_market_close(self) -> bool:
        return self.send(
            "🔕 *Market Closed*\n"
            "BANKNIFTY trading session ended. Daily summary will follow."
        )

    def send_error(self, error_msg: str) -> bool:
        return self.send(f"⚠️ *BOT ERROR*\n{error_msg}")
