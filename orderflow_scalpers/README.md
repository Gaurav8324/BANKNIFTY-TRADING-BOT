# Order-flow scalpers for Dhan Cloud

Three intraday strategies built only on order flow: **delta** (buy volume minus sell volume), **cumulative delta
(CVD)**, **VWAP with its standard-deviation bands** and the **value area / POC** of each order-flow candle. Each
one is a single self-contained file in `dist/`, ready to upload to Dhan Cloud. All three start in **paper mode**
(`DRY_RUN = True`).

| Upload this file | What it trades | Backtest after all charges | Verdict |
|---|---|---|---|
| `dist/of_index_options.py` | NIFTY ATM weekly option, 1 lot. It **sells** the option against the order flow's direction; BANKNIFTY flow must agree. Entries 09:30–14:15. | 610 trades, 2019 to Feb 2023: **56.2 % win**, profit factor 1.24, **+₹109 a trade**. Out of sample (2022–23): 56.6 % win, +₹104 a trade. | The only one that met the brief (≥ 55 % win, net profit). The edge is small. Paper-trade it first. |
| `dist/of_stock_selector.py` | NIFTY 500 cash stocks. At 11:30 it ranks a bullish top 5 and a bearish top 5 and picks one stock per side. It trades only the side the market's breadth agrees with. Held to 15:15. | 528 trades, 2021 to Feb 2023: 47.7 % win, payoff 1.36, profit factor 1.24, **+₹78 a trade**. Out of sample: +₹92 a trade. | Profitable, but the win rate is below 55 %. The edge comes from the market filter: without it, it lost money. |
| `dist/of_crude_options.py` | CRUDEOILM ATM option, 1 lot, 18:00–23:00. It **buys** CE or PE with the CRUDEOIL futures order flow. | 790 trades, 2018–2022: 34.4 % win, profit factor 0.66, **−₹42 a trade**. | **No edge found.** Every variant tested lost money. Run it in paper or replay mode only. |

**Also here: `dist/ob_overnight_breakout.py`.** This one is not an order-flow strategy. It is a NIFTY weekly option
breakout held overnight; see [Overnight Breakout](#overnight-breakout-ob_overnight_breakoutpy) at the end.

These are honest numbers, and the evidence is modest. The index strategy's full-sample edge is about 2.2 standard
errors from zero. Its out-of-sample edge alone (136 trades) is not statistically different from zero. Options were
priced with a model, because the archive has no option prices. **Run the replay mode on Dhan Cloud before anything
else** (see [Replay mode](#replay-mode-the-backtest-on-dhans-own-data)). It re-runs the same rules on Dhan's
own recent history, with real option prices.

---

## 1. Put a strategy on Dhan Cloud

1. **One strategy per file.** Create a strategy in Dhan Cloud and **upload** the file from `dist/` (don't paste
   it: the files are about 4,800 lines). Each file already contains every module it needs, so there is no
   separate `main.py`: the file *is* the strategy. Upload it as the strategy's only file and delete the default
   `main.py`, as with your VPIN files, or rename it to `main.py`. It starts itself under either name.
2. **Dependencies:** `dhanhq==2.3.0`, `pandas==2.3.3`, `numpy==2.3.5`, `requests==2.34.2`,
   `websockets==15.0.1`.
3. **Credentials:** leave `CLIENT_ID = "{{CLIENT_ID}}"` and `ACCESS_TOKEN = "{{ACCESS_TOKEN}}"` exactly as they
   are. Dhan Cloud fills them in when the run starts. Never type a token into the file. The logs only say
   `set` or `MISSING`, never the value.
   * **Log in to Dhan Cloud every trading morning, before 09:00.** Dhan tokens last at most 24 hours (SEBI's
     retail-algo rules) and can't be extended. Dhan Cloud renews the token when you log in, and a running
     strategy keeps the token it started with. After a morning login, one token covers the whole day, MCX
     evening included. A token from an evening login runs out the next evening, in the middle of the crude
     session.
   * You don't need the access token on the *DhanHQ Trading APIs* page of web.dhan.co for Dhan Cloud. That
     page is for programs you run elsewhere.
   * Each run logs `Access token: valid until …` at start (read from the token's expiry field; the token itself
     is never logged). If the token runs out before the run's square-off, the strategy logs a warning and takes
     only trades it can close in time. If the token stops working mid-run, the strategy logs it once, books a
     paper position at the last price seen (marked *not a real exit*) and stops. In live mode it names the
     position for you to close in the Dhan app; the position's exchange stop order stays live.
4. **Schedule (Mon–Fri):**

   | Strategy | Start | Stops by itself | Typical run |
   |---|---|---|---|
   | Stock selector | **09:00** (it can start as late as ~11:00) | right after the 11:30 selection when nothing is open, else after the 15:15 square-off | 2.5–6.3 h |
   | Index options | **09:10** | once flat with no entry left (both entries made, loss cap hit, or after 14:15), else 15:20 | 5–6 h |
   | Crude options | **17:45** | once flat after its one trade a day, or after 22:30 | 2–5 h |

   At the roughly 25 credits an hour you have seen per strategy, the early stops save credits every day.
   On an NSE holiday, the index and stock strategies see no data by 09:25 and stop. The crude strategy does the
   same at 18:15.
5. **Start in paper mode** (the default). Watch the logs for a few weeks. To go live, set `DRY_RUN = False` in
   the file *and* make sure the Global Variable `DRY_RUN` is not `true`.

### Global Variables and safety switches

| Variable | Effect |
|---|---|
| `DRY_RUN` | `true` forces paper trading, whatever the file says. |
| `TRADING_ENABLED` | `false` means no new entries. With `KILL_SWITCH_EXITS = True` (the default) open positions are also closed. If unset, trading is enabled. |
| `KILL_SWITCH_URL` | Optional. A URL whose content is `true` / `false` or `{"trading_enabled": false}`. It is read about 15 s before every minute. If the URL is unreachable, the last state is kept. |
| Dhan account kill switch | Live mode only: when you activate it in Dhan, the strategy stops entering and closes its positions. |

### What a healthy start looks like (paper mode)

```
OF Index Options v1 | 2026-12-14 | mode=DRY_RUN (paper: no orders are sent)
Variables: TRADING_ENABLED=unset(->enabled) KILL_SWITCH_URL=unset DRY_RUN=unset (file DRY_RUN=True) CLIENT_ID=set ACCESS_TOKEN=set
Access token: valid until Tue 15 Dec 08:47 IST (23.6 h left)
Risk: daily loss cap Rs 2000, max 2 entries a day, 1 open, cooldown 10 min, square-off 15:15
NIFTY: index id=13 | future NIFTY Dec FUT id=... expiry 2026-12-29 | options expiry 2026-12-15, strikes every 50, lot 65
NIFTY warm-up: 1875 bars (0 today), 375 candles, sigma 10.39, previous session POC 26482.50 VA 26340.00-26520.00
CANDLE NIFTY 10:05-10:10 O26316.55 H26349.10 L26314.85 C26335.20 V56000 delta +22725 (+41%, min +0 max +27997) CVD +71601 VWAP 26268.97 sd 37.73 POC 26272.50 VA 26215.00-26285.00 ...
SIGNAL NIFTY LONG at 10:10 -> SELL PE | trend up: 1.8 sd above VWAP 26268.97, VWAP +1.0 ATR in 6 candles, session delta +22%, candle delta +41% | BANKNIFTY z +2.19 CVD +2.9%
ENTRY #1 NIFTY SELL NIFTY 15 Dec 26300 PE qty=65 @ 85.85 (ltp 85.90 bid 85.85 ask 85.95) | ... | stop 107.30 (25% of premium), target 64.40
TRADE CLOSED #1 NIFTY SELL NIFTY 15 Dec 26300 PE units=65 entry=85.85 exit=61.10 gross=+1608.75 charges=59.71 net=+1549.04 | ... | target: premium 61.05 reached 64.40
Nothing more to do today (entry window over at 14:15; no open position): stopping early to save credits
EOD SUMMARY OF Index Options v1 2026-12-14 (DRY_RUN)
```

The stock selector logs its lists at 11:30:

```
SELECTION at 11:30:02 (bars to 11:30): 498 stocks, 491 with features, 212 with turnover >= Rs 20 cr | breadth (median move since open) +0.59% -> LONG side only
BULLISH TOP 5: 1) XXXX +1.82 (vwap +0.81 ATR, cvd +0.298, open +4.84%, slope +0.18, rvol 1.77, Rs 187 cr, close 681.90) | 2) ...
BEARISH TOP 5: 1) YYYY +2.27 (vwap -0.96 ATR, cvd -0.266, open -4.42%, slope -0.20, rvol 1.86, Rs 128 cr, close 1074.95) | ...
PICK SHORT: YYYY (score) - not traded: market filter (breadth +0.59%)
PICK LONG: XXXX (score)
```

(The lines above come from the offline test harness. The stock counts in the SELECTION line are illustrative.)

---

## 2. Running all five together (these three and your two VPIN strategies)

* **Separate books.** Every order carries its strategy's tag (`OFIX1`, `OFCR1`, `OFST1`; your VPIN files use
  `NBVP1` / `NBVS1`). After a restart, a strategy adopts only positions built by its own tagged orders. Each
  strategy has its own ₹2,000 daily loss cap, so the five together can lose up to about ₹10,000 on a bad day.
* **WebSocket connections.** Each of these three files opens one market-feed connection. Each VPIN file opens
  two with `USE_20_LEVEL_DEPTH = True`: the market feed plus the 20-level depth feed. During NSE hours that makes
  1 + 1 + 2 + 2 = **6**. Dhan's documentation allows about 5 market-feed connections per account. It could not be
  confirmed from here whether depth connections count toward that limit, so the safe setup is to set
  `USE_20_LEVEL_DEPTH = False` in **one** VPIN file (it then uses 5-level depth). That keeps the total at 5. The
  crude strategy runs in the evening, when the NSE strategies have stopped.
* **Shared API limits (per account).**
  * Orders: 10/s. Each file paces itself at 8/s, and entries are rare.
  * Data (history): 5/s. Index and crude use 1/s; the stock selector uses 2/s while it loads 30 days of
    1-minute history for every stock (about 5–10 minutes after its start). Your VPIN files pace at 4/s.
  * Quote: 1/s. These files call the Market Quote API only at entries and exits, and when the feed has had
    nothing new for a held instrument for 5 s. Then they call it at most every 3 s and never wait on a
    rate-limit error.

  A rate-limit error on orders or history is retried with backoff, so a collision costs seconds, not a trade.
  Start the stock selector first (09:00) so its history load is done before the others warm up.
* **Margin when live.**
  * Selling one NIFTY lot needs roughly ₹1–1.5 lakh. The strategy asks Dhan's margin calculator before each
    sale (`CHECK_MARGIN = True`).
  * The stock selector holds at most 2 × ₹1.25 lakh of stock, about ₹50,000 of MIS margin at 5×.
  * Crude buys options, so it needs only the premium.

---

## 3. How each strategy decides

**Delta is an estimate, not exchange-reported data.** Prices and traded volume are real. But neither Dhan's
live feed nor its history says which side, buyer or seller, started each trade, so the buy / sell split has to
be inferred. All three strategies infer it the same way live, in replay mode and in the backtest: each 1-minute
bar's volume is split by **bulk volume classification** (Easley, López de Prado & O'Hara). The share of buys is
N(ΔP / σ), where:

* ΔP is the bar's close minus the previous bar's close;
* σ is the standard deviation of the last 375 such changes (one session);
* N is the normal distribution.

So a bar that rises by one σ counts about 84 % of its volume as buying, and an unchanged bar splits 50 / 50.
Delta = buys − sells.

The other order-flow measures:

* **CVD:** the session's running sum of delta.
* **VWAP** and its standard-deviation bands: volume-weighted over the session.
* **POC** and the **70 % value area:** from the session's volume profile.
* **5-minute order-flow candles:** each carries its delta and the delta's lowest and highest point inside the
  candle (footprint style).

The live logs also print a trade-level delta from the WebSocket next to it (`tick-delta`):

* Volume traded at or above the ask counts as buying, at or below the bid as selling; otherwise the tick rule
  decides. Stocks are streamed without depth, so for them it is the tick rule only.
* It is an estimate too: the feed sends snapshots, so several trades can arrive as one volume change.
* It is logged for comparison only. Decisions use the bar-based delta, because that is what the backtest could
  measure.
* The one exception is the index strategy's option-tape veto, which uses the trade-level estimate on the ATM
  option.

### Index options (`of_index_options.py`)

* **Order flow source:** NIFTY and BANKNIFTY **futures** (they carry the volume; the index has none). On the
  monthly futures expiry day it uses next month's future.
* **Signal on each 5-minute close, 09:30–14:15:**
  * the close is 1–2 sd beyond the session VWAP (beyond 2 is chasing);
  * VWAP itself moved ≥ 0.3 ATR the same way in 30 minutes;
  * the session CVD is ≥ 5 % of the session volume the same way;
  * the 15-minute opening range is broken.
* **Confirmation:** BANKNIFTY is on the same side of its VWAP with its CVD the same way. (BANKNIFTY traded on its
  own lost money out of sample, so it only confirms.)
* **Option tape veto** (real time only, not in the backtest): if ≥ 65 % of the ATM option's own classified
  volume over 5 minutes is against the trade (≥ 30 trades), the entry is skipped. Set `OPTION_TAPE_MODE = "log"`
  to only watch it.
* **Trade:** sell 1 lot of the ATM PE on a bullish signal, or the ATM CE on a bearish one. It uses the nearest
  expiry; on expiry day, the next one. Selling won because the same signals with *bought* options lost money
  (45.8 % win, −₹66 a trade): the seller collects time decay while the flow moves the premium in the seller's favour.
* **Exits:**
  * target: the premium drops 25 %;
  * stop: an **exchange stop-loss order** 25 % above the premium, tightened to fit the day's remaining loss
    budget (the trade is skipped if that would make the stop tighter than 10 %);
  * 90-minute time stop;
  * square-off at 15:15.
* **Limits:** at most 2 entries a day and one position at a time, with a 10-minute cooldown after an exit.

### Stock selector (`of_stock_selector.py`)

* **Universe:** the NIFTY 500 list from NSE's archive. If that can't be downloaded, it falls back to the F&O
  stocks from Dhan's instrument master, and the log says which one it used. The strategy streams every stock in
  Quote mode and loads 30 days of 1-minute history per stock (for ATR, volatility and relative volume).
* **At 11:30 every stock gets a score:** the average cross-sectional z-score of
  1. its distance from the session VWAP in daily ATRs;
  2. its session CVD as a share of its volume;
  3. its move since the open;
  4. its VWAP's drift over the last 30 minutes.
* **Bullish top 5:** the highest scores among stocks that are above VWAP, have CVD > 0, are up since the open
  and have traded at least ₹20 crore by 11:30. **Bearish top 5:** the mirror image. One pick per side: the best
  score of its five.
* **Market filter (breadth):** if the median stock of the universe is up since the open, only the bullish pick
  is traded; if it is down, only the bearish pick. In the backtest, trading both picks lost money (−₹9 a trade),
  and trading against the filter lost a lot (−₹105 a trade). If the pick can't be traded (rejection, spread
  > 0.3 %, margin), the next stock of its five is tried.
* **Trade:** a marketable limit order right after 11:30.
  * Stop: an exchange stop-loss 0.4 × daily ATR(14) away.
  * No target; the trade is held to 15:15. A 1R target cut the edge to −₹38 a trade.
  * Size: ₹750 lost at the stop, but at most ₹1.25 lakh in one stock.

### Crude options (`of_crude_options.py`)

* **Order flow source:** the 100-barrel CRUDEOIL future, which has far more volume than the mini. Its VWAP, CVD
  and value area count from 09:00.
* **Signal:** the same momentum rules as the index strategy, with looser thresholds (z 0.5–2.0, slope ≥ 0.1 ATR).
  Signals come on 5-minute closes from 18:00 to 22:30, with none 19:45–21:30 on Wednesdays (the US EIA crude
  inventory report).
* **Trade:** buy 1 lot of the ATM CRUDEOILM CE on a bullish signal, or the PE on a bearish one. It uses the
  nearest expiry with ≥ 2 trading days left.
  * Exits: target +40 %, exchange stop −30 %, 120-minute time stop, square-off 23:00.
  * At most one trade a day.
  * `MCX_ORDER_QTY_MODE = "lots"` sends quantity 1 for one lot. If Dhan wants units, that order is rejected; it
    can never be 10 times too big.

---

## Replay mode (the backtest on Dhan's own data)

This session had no access to your Dhan account. The Dhan connector only returns summaries and the last few
candles, which is not enough for a full backtest. Each strategy can therefore replay itself inside Dhan Cloud
instead:

1. Set `REPLAY_DAYS` in the file and run it once. Suggested values: 20 for the index, 10–20 for stocks, 20 for
   crude. The maximums are 60, 60 and 40.
2. It sends no orders. It replays the exact live rules over Dhan's 1-minute history, logs every signal and trade
   and a summary, and stops.
3. Set `REPLAY_DAYS = 0` again for normal running.

* **Index replay** prices each trade with **real 1-minute option prices** from Dhan's expired-options data, or
  from the listed contract. It prints an expiry check. If the check says the premiums look one expiry too far,
  set `REPLAY_EXPIRY_CODE_NEAREST = 0`. (Dhan's expiry-code numbering could not be verified from here.)
* **Stock replay** rebuilds every day's top-5 lists and the trade. It makes about 1–2 history calls per stock
  per day, so start small.
* **Crude replay** uses real option prices where the contract is still listed, else a Black-Scholes estimate.

---

## 4. Backtest: method and full results

Reproduce it with `research/build_datasets.py` and `research/final_bt.py`. The backtest reads each strategy
file's settings and takes every decision with the **same `rules.py` functions the live code calls**. A parity
test checks the stock panel against them: 0 mismatches over more than 1,000 stock-days.

* **Data:** the public 1-minute archive
  [aeron7/nifty-banknifty-intraday-data](https://github.com/aeron7/nifty-banknifty-intraday-data), covering
  NIFTY / BANKNIFTY futures and indices, India VIX, CRUDEOIL futures and 91 F&O stocks. Days are deduplicated
  and limited to regular-session minutes.
* **Option premiums** (the archive has none) are Black-Scholes on the future, minute by minute:
  * NIFTY: IV = 0.86 × India VIX (calibrated on weekly ATM premiums), using the nearest weekly expiry;
  * CRUDEOILM: IV = 1.1 × 20-day realised volatility.
* **Slippage** per side: 0.15 % of premium (min ₹0.05) for index options, 0.3 % (min ₹0.30) for crude options,
  0.02 % for stocks.
* **Charges:** today's Dhan brokerage plus STT/CTT, exchange, SEBI, stamp duty and GST, on every order.
* **Sizing:** today's NIFTY lot (65) for every year.
* **In-sample / out-of-sample split:** index before / from 2022, crude before / from 2021, stocks before / from
  July 2022.

### Index options as configured (NIFTY, sell, BANKNIFTY confirmation)

| Sample | Trades | Win % | Avg win / avg loss | Profit factor | Net ₹ | ₹ per trade (SE) |
|---|---|---|---|---|---|---|
| All (Jan 2019 – Feb 2023) | 610 | 56.2 | +998 / −1,033 | 1.24 | +66,436 | +108.9 (49.0) |
| In sample (2019–21) | 474 | 56.1 | | 1.26 | +52,304 | +110.3 (52.7) |
| Out of sample (2022–23) | 136 | 56.6 | +1,200 / −1,327 | 1.18 | +14,132 | +103.9 (121.5) |

* **Overall:** max drawdown ₹20,671, and 55 % of trading days were up.
* **Per trade by year:** 2019 +₹58 (173 trades), 2020 +₹63 (162), 2021 +₹230 (139), 2022 +₹85 (112), 2023 +₹191
  (24).
* **By signal:** bearish signals (CE sold) made +₹212 a trade over 303 trades. Bullish signals (PE sold) made
  +₹7.5 over 307. This is an in-sample observation, not a reason to drop one side.
* **Exits:** time stop 327, target 143, stop 135, square-off 5.
* **Variants:**

  | Variant | Trades | Win % | ₹ per trade | Out of sample |
  |---|---|---|---|---|
  | No confirmation | 720 | 55.4 | +98 | +117 |
  | Options **bought** instead of sold | 613 | 45.8 | −66 | −127 |
  | BANKNIFTY traded as well | 731 | — | +112 | — |
  | BANKNIFTY alone | 267 | — | +103 | −25 (35 trades) |

### Stock selector as configured (91 F&O stocks, Jan 2021 – Feb 2023)

| Sample | Trades | Win % | Payoff | Profit factor | Net ₹ | ₹ per trade (SE) |
|---|---|---|---|---|---|---|
| All | 528 | 47.7 | 1.36 | 1.24 | +41,377 | +78.4 (49.4) |
| In sample (to Jun 2022) | 363 | | | | | +72.4 |
| Out of sample (Jul 2022 on) | 165 | | | | | +91.5 (70.4) |

* **Overall:** max drawdown ₹7,436, average result +0.19 R.
* **Per trade by year:** 2021 +₹110 (240 trades), 2022 +₹45 (247), 2023 +₹94 (41).
* **By side:** long +₹81 (231 trades), short +₹77 (297).
* **Exits:** square-off 353, stop 175.
* **Without the market filter:** 1,058 trades, −₹8.8 a trade (out of sample −₹35). **Against the filter:** −₹105
  (out of sample −₹162).

### Crude options as configured (buy, 2018–2022)

| Sample | Trades | Win % | Profit factor | ₹ per trade (SE) |
|---|---|---|---|---|
| All | 790 | 34.4 | 0.66 | −41.8 (10.3) |
| In sample (2018–20) | | | | −52.2 |
| Out of sample (2021–22) | | | | −30.2 |

* **Exits:** time stop 601, square-off 73, stop 59, target 57.
* **Variants:** selling the options instead lost −₹54 a trade. Only 2022 was barely positive (+₹5).

### Caveats (read these)

* **Model-priced options.** Real premiums carry skew, IV moves on trend days and real spreads. The replay mode on
  Dhan Cloud uses real option prices; trust it over these tables.
* **The data ends in February 2023.** NIFTY weeklies expired on Thursdays then (Tuesdays now), lot sizes and
  charges changed, and markets change. Current charges and lot size were applied to every year.
* **Survivorship.** The stock test used the 91 F&O stocks present in the archive, not the NIFTY 500 as it was on
  each date.
* **Some selection bias.** The breadth filter was chosen after trying three market-direction proxies. Many
  thresholds were tuned in sample. The out-of-sample results stay positive for index and stocks, but their
  standard errors are as large as the edge.
* **Win rate.** Only the index strategy reaches 55 %. The stock edge comes from winners larger than losers. Buying
  crude options is structurally a low-win-rate trade, and no profitable version was found.

---

## 5. Safety features

* **Paper by default.** Live orders need two switches (file and Global Variable).
* **Exchange stop-loss order** for every position: a stop-limit order, re-placed if it goes missing. A triggered
  stop whose limit doesn't fill is chased with a marketable order after 3 s.
* **Daily loss cap.** Realised plus open MTM plus estimated charges; each option stop is cut to the remaining
  budget.
* **Per-trade cap (index options).** `MAX_RISK_PER_TRADE = 1300`: one trade's stop may lose at most ₹1,300, so a
  single loser cannot use the whole ₹2,000 day (on 16 Dec 2026 one sold call did). A trade whose capped stop would
  be tighter than `MIN_STOP_PCT` (10 %) of the premium is skipped. Backtest as configured: 597 trades, 54.3 % won,
  PF 1.24, max drawdown ₹17.4k (₹20.7k without the cap); out of sample ₹+19.8k (₹+14.1k without). HEALTH lines
  show the open position's P&L as `(open ...)`.
* **Restart recovery.** After a restart, a strategy rebuilds the day from its own tagged orders (entries made,
  charges, last exit), adopts its open position and places a stop if none is live.
* **Kill switches.** `TRADING_ENABLED`, `KILL_SWITCH_URL` and Dhan's account kill switch (see above).
* **Feed watchdog.** A minute the WebSocket missed is fetched from the history API, and the feed reconnects when
  stale. No data by the "closed" time is treated as a holiday, and the strategy stops.
* **Rate limiting** per API category, with retries and backoff on rate-limit errors.
* **No secrets.** Credentials only via Dhan Cloud placeholders; the token is never logged.
* **Access token expiry.**
  * At start, each run logs when its token expires.
  * Entries stop early enough that a position can be closed by its time stop or the square-off 5 minutes
    before the token expires. A run with no possible entry stops.
  * A token Dhan stops accepting mid-run counts as gone when either of these happens:
    * the feed closes with codes 807–810;
    * Dhan refuses the token after its expiry time, or for 2 minutes in a row.
  * Then the run reports it once, settles or names what is open (paper / live) and stops. It doesn't keep
    calling Dhan for hours.
* **Code scanner.** The files contain none of the constructs Dhan Cloud's code scanner rejects (a test checks
  this).

---

## 6. Files

```
dist/                      the three upload files (generated: edit the sources, then rebuild)
index_options.py           strategy: NIFTY / BANKNIFTY options          ┐
stock_selector.py          strategy: NIFTY 500 top 5 / pick              │ settings at the top
crude_options.py           strategy: CRUDEOILM options                   ┘ of each file
rules.py                   pure decision rules (live, replay and backtest share them)
ofcore.py                  order-flow engine: BVC delta, CVD, VWAP bands, volume profile, candles, charges
runtime.py                 strategy loop, positions, stops, risk, kill switches, EOD report
broker.py  orders.py       Dhan API wrapper with rate limits; order / stop / exit handling
feed.py    data.py         WebSocket market feed; instrument master, history, expiries, calendar
risk.py                    daily risk state
tools/build_single_file.py merges each strategy and its modules into dist/
tests/                     76 tests: whole simulated sessions against an offline fake Dhan, plus rule tests
research/                  datasets and backtests (not uploaded)
```

* **Rebuild** after editing a source: `python tools/build_single_file.py`.
* **Tests:** `python -m pytest -q tests`. The rule-parity test runs only when `OF_DATA` / `OF_CACHE` point to
  the research data.
* **Research:**
  1. `python3 -I research/build_datasets.py <archive> <data_dir>`
  2. `OF_DATA=<data_dir> OF_CACHE=<cache_dir> python research/final_bt.py [index] [crude] [stocks]`

## Sources

* [DhanHQ API v2 documentation](https://dhanhq.co/docs/v2/): orders, market feed, market quote, history,
  expired options, rate limits; [authentication](https://dhanhq.co/docs/v2/authentication/) (24-hour tokens,
  API key and secret, renewal).
* Dhan support: [maximum token validity](https://dhan.co/support/platforms/dhanhq-api/what-is-the-maximum-validity-of-an-api-access-token-in-dhan-apis/)
  and [Dhan Cloud renews the token at your daily login](https://dhan.co/support/platforms/dhanhq-api/do-i-need-to-generate-an-access-token-manually/).
* [MCX Crude Oil Mini options (Zerodha bulletin)](https://zerodha.com/marketintel/bulletin/376789/mcx-launches-crude-oil-mini-options-contracts-with-crude-oil-mini-10-barrels-futures-as-underlying):
  the options are on the 10-barrel future.
* [aeron7/nifty-banknifty-intraday-data](https://github.com/aeron7/nifty-banknifty-intraday-data): the 1-minute
  archive used for the backtest.
* Easley, López de Prado & O'Hara, "Flow Toxicity and Liquidity in a High-frequency World", *Review of Financial
  Studies* (2012), and "Discerning Information from Trade Data", *Journal of Financial Economics* (2016): bulk
  volume classification.

*Not investment advice. Backtests are estimates; paper-trade before risking money.*


---

# Overnight Breakout (`ob_overnight_breakout.py`)

This strategy follows the rules from the video you sent. Its premise is that NIFTY makes most of its gains
overnight, not during the session.

## The rules, as coded

| Step | What the strategy does |
|---|---|
| 09:20 | It picks the NIFTY weekly **CE and PE whose premium is closest to ₹62.5**, and only inside **₹50–75**. Weekly means the nearest expiry at least one day away. On an expiry day (Tuesday) that is next week's, because today's options expire before tomorrow's exit. If no option of a side is in the range, that side sits out the day. |
| Buy-stop | It places a buy-stop **50 % above** each option's 09:20 price. Example: ₹60 becomes a buy at ₹90. Live, this is a STOP_LOSS BUY order at the exchange, with its limit 3 % above the trigger. |
| Stop | Once bought, an exchange stop-loss goes **50 % below the buy price** (₹90 → ₹45). There is no target. |
| Overnight | A position still open at the close is carried overnight (product `MARGIN`) and **sold the next trading day at 09:25**. Its 50 % stop is placed again at 09:15. If the option opens below the stop, it is sold at the open. |
| Repeat | Each side trades at most once a day. If the CE is stopped out and the PE breaks out later, the PE is bought too. Buy-stops still unfilled at 15:25 are cancelled. |

Everything in the table is a setting at the top of the file: `TARGET_PREMIUM`, `PREMIUM_MIN` / `PREMIUM_MAX`,
`BREAKOUT_PCT`, `STOP_PCT`, `SELECT_TIME`, `EXIT_TIME`, `ENTRY_END`, `LOTS`, `TRADE_CE` / `TRADE_PE`.

## Dhan Cloud setup

1. Upload `dist/ob_overnight_breakout.py` as the strategy's only file (or rename it `main.py`). The dependencies
   and the `{{CLIENT_ID}}` / `{{ACCESS_TOKEN}}` placeholders are the same as for the other files.
2. **Schedule: Mon–Fri at 09:10.** Start it before 09:15 so it can sell yesterday's position at 09:25.
3. **Log in to Dhan Cloud before 09:00.** The token then lasts the whole session. If the token runs out during
   the session, the buy-stops are cancelled at that time.
4. Start in paper mode (`DRY_RUN = True`, the default). To go live, set `DRY_RUN = False` and leave the Global
   Variable `DRY_RUN` unset or `false`.

**How long it runs (credits).** It stops by itself when nothing is left to do:

* both sides have bought or are out of play; or
* the buy-stops expire at 15:25.

On a day where one side never breaks out, it runs from 09:10 to 15:25, about 6¼ h. A live run that holds a
position stays until 15:30, to chase its exchange stop if that triggers without a fill. It uses one market-feed
connection.

### Paper mode and the overnight position

Dhan Cloud keeps no files between runs, so a paper run can't remember yesterday's position. Instead, each
morning it **rebuilds the previous day from Dhan's 1-minute history** using the same rules:

* the closes before 09:20 that it used to pick the options;
* the buy-stop fill;
* the stop.

If the position was still open at yesterday's close, the run carries it in and sells it at 09:25. To keep this
exact, paper mode also picks its options from the 1-minute closes. It reads them about 20 s after 09:20, once the
history API has them. It also logs what the live option chain would have picked (`CHAIN CHECK`).

Because a paper run is settled from history, it can stop early even while it holds a paper position. The
position's later stop is still applied the next morning. The rebuild doesn't know whether yesterday's run
actually ran: on your first day it may settle a trade from the day before.

### Live mode

* Carried positions are read from Dhan's positions API: long NIFTY options under product `MARGIN`. Their cost
  price comes from Dhan.
* Every order carries the tag `OBNB1`. After a restart, the strategy picks up its resting buy-stops and its
  open positions from today's tagged orders.
* If Dhan rejects the exchange buy-stop (for example because of price-band rules), the strategy watches the
  price itself and buys with a limit order at the trigger (`BUY_STOP_MODE = "watch"` does this always).
* A Dhan stop order lasts only for the day. Overnight there is **no stop**, and a gap past the stop is sold at
  the next open.

## Risk, before you go live

* **One lot loses about ₹2,900–3,100 at the 50 % stop.** NIFTY's lot is 65, and the entry is about ₹90–110.
  Overnight the loss can be larger: the option can open far below the stop. `DAILY_LOSS_CAP` is off by default
  (`0`), because the method's own risk is its stop. This is above the ₹2,000 per strategy you set for the
  others.
* **The time value an option loses overnight works against the index's overnight gain.** It is worst over
  weekends: a Friday position pays three days of time decay. In the offline simulation, a Friday PE bought at
  ₹93.90 opened Monday at ₹18.95. Replay variant 4 shows what skipping the weekend carry would change.
* **The premise, on recent data.** NIFTY 50 daily data from 19 Dec 2024 to 18 Dec 2026 (492 sessions, NSE
  Bhavcopy) splits like this:

  | Part of the day | NIFTY points |
  |---|---|
  | Overnight (close → next open) | **+2,721** |
  | Intraday (open → close) | **−945** |

  So the premise holds for the index in these two years. This says nothing yet about the option trade: the
  replay answers that.

## Replay first

Set `REPLAY_DAYS = 40`, run it once (it sends no orders) and send the log. The replay uses Dhan's real 1-minute
option prices:

* expired weeklies from the expired-options API;
* the current weekly from its listed contract.

Each position is settled on the next session's 09:25 price. The log has:

* `REPLAY TRADE`: one line per trade, splitting each overnight position into buy → close and close → next-day
  exit;
* `REPLAY INDEX`: the index's own overnight / intraday points;
* `REPLAY RESULT`: one line for each of four variants:

  | # | Variant |
  |---|---|
  | 1 | As configured |
  | 2 | Sold at 15:20 the same day: is the overnight hold what pays? |
  | 3 | No stop |
  | 4 | No weekend / holiday carry |

It takes about 10–20 minutes, mostly history calls at 1 per second. As with the index strategy, check the
`REPLAY expiry check` line. If it says the premiums look one expiry too far, set
`REPLAY_EXPIRY_CODE_NEAREST = 0`.

Tests: `python -m pytest -q tests/test_overnight.py`. They cover the rules, and paper and live sessions on two
consecutive days (the overnight carry included), with restarts, rejected buy-stops, the kill switch, the token
expiry, the replay and the merged single file.
