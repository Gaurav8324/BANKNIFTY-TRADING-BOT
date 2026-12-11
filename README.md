# BANKNIFTY-TRADING-BOT

Trading strategies for the NSE index options market.

| Folder | What it is |
|---|---|
| [`nb_confluence_buyer_v1/`](nb_confluence_buyer_v1/) | **NB Confluence Buyer v1**: a Dhan Cloud strategy (Python 3.11, DhanHQ v2, `dhanhq` SDK). It buys the ATM CE or PE on NIFTY 50 / BANKNIFTY when four signals agree on a closed 5-minute candle: futures OI buildup, index close vs EMA9, futures order flow, and a Kronos AI forecast. Every position gets an exchange-side stop-loss and a trailing stop. |

Setup, the Dhan Cloud upload steps, the schedule, Global Variables and assumptions are in [`nb_confluence_buyer_v1/README.md`](nb_confluence_buyer_v1/README.md).

> [!WARNING]
> The strategy places **live orders** by default. Run it with `DRY_RUN=true` first.
