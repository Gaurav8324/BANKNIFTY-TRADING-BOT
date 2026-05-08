# BANKNIFTY-TRADING-BOT

Automated BANKNIFTY signal bot with WhatsApp alerts via Twilio.

## What it does

- Scans BANKNIFTY every 5 minutes during market hours (9:15 AM – 3:30 PM IST)
- Detects EMA crossover + RSI signals for long/short entries
- Calculates entry, stop-loss (1.5× ATR), and 1:2 R/R target
- Sizes positions based on 2% capital risk per trade
- Sends WhatsApp alerts on: market open, trade entry, stop-loss hit, target hit, market close, and daily P&L summary

## Setup

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

### 2. Configure environment

```bash
cp .env.example .env
```

Edit `.env` with your credentials:

| Variable | Description |
|---|---|
| `TWILIO_ACCOUNT_SID` | Your Twilio Account SID |
| `TWILIO_AUTH_TOKEN` | Your Twilio Auth Token |
| `TWILIO_WHATSAPP_FROM` | Twilio sandbox number (default: `whatsapp:+14155238886`) |
| `WHATSAPP_TO` | Your WhatsApp number (e.g. `whatsapp:+919876543210`) |
| `CAPITAL` | Trading capital in INR (default: `100000`) |
| `MAX_RISK_PER_TRADE` | Fraction of capital risk per trade (default: `0.02`) |
| `LOT_SIZE` | BANKNIFTY lot size (default: `15`) |

### 3. Twilio WhatsApp Sandbox

1. Sign up at [twilio.com](https://www.twilio.com)
2. Go to **Messaging > Try it out > Send a WhatsApp message**
3. Send the sandbox join code from your phone
4. Use the sandbox number as `TWILIO_WHATSAPP_FROM`

### 4. Run the bot

```bash
python main.py
```

## Strategy

| Indicator | Parameters |
|---|---|
| EMA Fast | 9-period |
| EMA Slow | 21-period |
| RSI | 14-period |
| ATR | 14-period |

**LONG signal**: EMA(9) crosses above EMA(21) and RSI < 70  
**SHORT signal**: EMA(9) crosses below EMA(21) and RSI > 30  
**Stop-loss**: 1.5 × ATR from entry  
**Target**: 2 × stop-loss distance (1:2 R/R)

## Project Structure

```
├── main.py              # Entry point / scheduler
├── src/
│   ├── bot.py           # Trade management logic
│   ├── config.py        # Configuration from .env
│   ├── data_fetcher.py  # yfinance market data
│   ├── notifier.py      # Twilio WhatsApp alerts
│   └── strategy.py      # Signal generation
├── requirements.txt
└── .env.example
```
