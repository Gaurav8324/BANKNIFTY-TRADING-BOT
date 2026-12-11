# NB Confluence Buyer v1

An intraday options-buying strategy for **Dhan Cloud**, built on Python 3.11, the DhanHQ v2 APIs and the official `dhanhq` SDK.

- **When it trades:** NIFTY 50 or BANKNIFTY, when four independent signals agree on the same closed 5-minute candle.
  - A fifth signal, **S5 VPIN** (one-sided "toxic" futures order flow), can be used too. `single_file/nb_vpin.py` trades it on its own; see [S5: VPIN](#s5-vpin-flow-toxicity-the-nb_vpinpy-variant).
  - `single_file/nb_vpin_scalp.py` trades S5 as a short scalp: only with the trend, with a futures target, stop and time limit sized by ATR. See [Scalp mode](#scalp-mode-the-nb_vpin_scalppy-variant), which also explains how win rate, reward : risk and costs fit together.
  - Before trading either, replay it on Dhan's history (`VPIN_REPLAY_DAYS`). The replay prices every trade on the real option (Dhan's expired-options data), and compares three optional entry filters and other strikes and expiries. See [Getting the win rate you need](#getting-the-win-rate-you-need).
- **What it buys:** 1 lot of the at-the-money CE (bullish) or PE (bearish), from the nearest expiry that is not today's (`OPTION_STRIKE_OFFSET` and `OPTION_MIN_DAYS_TO_EXPIRY` change both). It never sells options short.
- **How it protects the trade:**
  - A stop-loss order goes to the exchange right after the fill.
  - The stop moves to breakeven, then trails.
  - Everything is squared off by 15:15 IST.

> [!WARNING]
> **This places real orders.** `DRY_RUN = False` is the default. Once deployed with `TRADING_ENABLED=true`, the strategy sends live orders from your Dhan account.
>
> Run at least one full session with the Global Variable `DRY_RUN=true` first, and read the logs.
>
> This is software, not investment advice. No signal here, including the Kronos model, is proven to predict Indian index options. Options buyers can lose the whole premium.

## Contents

1. [DhanHQ details I was not sure of, and how the code handles each](#1-dhanhq-details-i-was-not-sure-of-and-how-the-code-handles-each)
2. [What is in the ZIP](#2-what-is-in-the-zip)
3. [Set it up on Dhan Cloud](#3-set-it-up-on-dhan-cloud)
4. [Global Variables and the kill switch](#4-global-variables-and-the-kill-switch)
5. [Schedule](#5-schedule)
6. [How the strategy works](#6-how-the-strategy-works)
7. [Configuration](#7-configuration)
8. [Logs](#8-logs)
9. [Run and test it on your own machine](#9-run-and-test-it-on-your-own-machine)
10. [Assumptions and known limits](#10-assumptions-and-known-limits)
11. [Sources](#11-sources)

---

## 1. DhanHQ details I was not sure of, and how the code handles each

I checked Dhan's public documentation where I could. Where it is silent, the code either detects the behaviour at run time or falls back safely. In both cases it logs what it found.

### The four you asked about

#### 1. Does the intraday history API return open interest for index futures?

**Documented:**
- The intraday charts API (`/v2/charts/intraday`) accepts `"oi": true` for F&O instruments and returns an `open_interest` array.

**Not documented:**
- Whether every past 5-minute candle of NIFTY and BANKNIFTY futures carries OI.

**What the code does:**
- It always asks for history with `oi=true`.
- At warm-up it checks the last 30 futures candles.

| What the check finds | What S1 uses | When S1 can first fire |
|---|---|---|
| More than 90% of the 30 candles have OI > 0 | History OI | Immediately |
| Fewer have OI | The live feed's OI at each candle close; if the feed has none, a REST Market Quote snapshot taken at the close | After 13 candles in a row carry OI (EMA9 + the 3-candle cross window + 1), about 65 minutes after start |

- A candle with no OI never produces an S1 signal.
- A gap in older OI never corrupts the average: the EMA runs only over the unbroken stretch of candles that have OI.

**What to check in the log:**
- The `warm-up:` line for each index says `OI from history API: yes` or `NO -> live snapshots`.
- While S1 is waiting, CANDLE lines show `S1 OI missing in recent candles (k/13 with OI)`.

#### 2. How many depth levels does your plan give?

**Documented:**
- The market feed's Full packet carries 5 levels of depth.
- 20-level depth is a separate WebSocket (`wss://depth-api-feed.dhan.co/twentydepth`).
- Both need Dhan's Data API subscription.

**Not known:**
- Whether your account has the 20-level feed.

**What the code does:**
- With `DEPTH_SOURCE = "auto"`, it opens the 20-level feed for the two futures.
- If that feed fails 3 times without ever sending data (`DEPTH20_MAX_FAILURES`), the code stops trying. S3 then uses the 5-level depth from the Full packet.
- Depth is sampled once a second. A sample whose 20-level data is more than 5 s old uses the 5-level book instead.
- Imbalance = total bid quantity ÷ total ask quantity, averaged over the candle (`DEPTH_IMBALANCE_METHOD`).
- It needs at least 60 samples per candle (`MIN_DEPTH_SAMPLES`), otherwise S3 gives no signal.

**What to check in the log:**
- Every CANDLE line shows which depth was used: `imb=1.234[20]`, `[5]` or `[20+5]`.
- The HEALTH line every 5 minutes shows `depth20=on` or `off(5-level)`.

#### 3. Are Super Orders available for index options, and is their stop on the exchange?

**Documented:**
- Super Orders (entry + target + stop-loss legs, with trailing) are offered for all segments, including NSE F&O.
- The stop-loss leg is held in Dhan's order system. It goes to the exchange only when triggered: a pending SL leg has no exchange order ID.
- So it is a broker-side stop, not one that rests at the exchange.
- Stop-loss *market* (SL-M) orders are not available for index options, so a stop that rests at the exchange has to be a stop-limit order.

**What the code does (default `STOP_MODE = "SL_LIMIT"`):**
- Right after the entry fill, it places a SELL stop-loss-limit order (`STOP_LOSS`: trigger + limit).
- That order rests in the exchange's stop-loss book. It keeps protecting the position even if the strategy, Dhan Cloud or your connection stops.
- The limit price is 5% below the trigger (at least 2 ticks).
- If the price gaps through the limit and the triggered stop has not filled within 3 s, the code cancels it and sells with LIMIT orders at the bid: up to 8 tries, 2 s apart.
- If the stop cannot be placed at all, the position is closed straight away. A position is never left without a stop.

**Optional `STOP_MODE = "SUPER_ORDER"`:**
- Uses Dhan's Super Order instead.
- Its target is set to +300%, so it never acts as a fixed target.
- Trailing modifies the SL leg.
- Both modes are covered by the tests.

#### 4. How does the strategy get the access token on Dhan Cloud?

**Documented:**
- When a run starts, Dhan Cloud replaces `{{CLIENT_ID}}` and `{{ACCESS_TOKEN}}` in the code text.
- Both are auto-synced, locked Global Variables.
- `os.getenv` and file access are blocked.

**What the code does:**
- The CONFIG block contains only `CLIENT_ID = "{{CLIENT_ID}}"` and `ACCESS_TOKEN = "{{ACCESS_TOKEN}}"`.
- No credential is written anywhere else, and the token is never logged: the start-up line shows only `set` or `MISSING`.
- If the placeholders were not substituted, it logs `CLIENT_ID / ACCESS_TOKEN not available` and stops without trading.

**If the token expires mid-run:**
- The values are fixed for the whole run, so an expired token shows up as authentication errors: `DH-901`, or feed disconnect codes 807–810.
- The strategy then halts new entries.
- The exchange-side stop keeps protecting any open position.
- Positions in the INTRADAY product are also subject to Dhan's own end-of-day auto square-off.

### Other details handled defensively

| Detail | How the code handles it |
|---|---|
| **Data API subscription** | The live feed, quotes and option chain need it. These feed disconnect codes are treated as fatal: no new entries for the rest of the run, but an open position is still managed over REST and protected by its exchange stop. <ul><li>806 ("Data APIs not subscribed")</li><li>807–810 (token or client ID errors)</li></ul> |
| **Timestamps** | Two things are detected from the data itself and logged once: <ul><li>whether history candles use true UTC epochs or IST-shifted ones</li><li>whether the feed's last-trade time is IST-shifted</li></ul> |
| **ATM option and its security ID** | The ATM strike is the live option-chain strike nearest to spot (no hardcoded strike step). The chain's security ID is cross-checked against the instrument master. If the chain gives no ID, the master is searched by underlying, expiry, strike and CE/PE. Any mismatch means no trade. |
| **Expiry day** | Options use the nearest expiry from the expiry-list API. On that expiry day, the next one is used instead. The futures contract rolls to next month on its own expiry day (`FUT_ROLL_ON_EXPIRY_DAY`). |
| **Lot size and tick size** | Both come from Dhan's instrument master (`api-scrip-master-detailed.csv`). Tick sizes in the master are in paise and are converted. At the time of writing: NIFTY 65, BANKNIFTY 30. |
| **Funds field name** | Dhan's funds response spells it `availabelBalance`. Both spellings are read. |
| **Dhan account kill switch** | `killSwitchStatus` counts as active for `ACTIVE`, `ACTIVATE` or `ACTIVATED`. |
| **Rate limits** | Requests are paced below Dhan's published limits and retried with exponential backoff on rate-limit (`DH-904`, 805) and network errors. The WebSockets reconnect on their own. <ul><li>Orders: 8 per s (limit 10)</li><li>Data: 4 per s (limit 5)</li><li>Quotes: at most 1 per s</li><li>Option chain: 1 per 3.1 s</li></ul> |
| **Global Variables are fixed for a run** | Values are substituted when the run starts, so `TRADING_ENABLED` cannot change mid-run. [Section 4](#4-global-variables-and-the-kill-switch) gives two kill switches that do work live. |
| **Variables that do not exist** | Dhan may leave the literal `{{NAME}}` text in the code, or substitute an empty string. Both are treated as "unset". |
| **File layout and entry point** | Dhan Cloud supports multi-file strategies. The code assumes all ten `.py` files sit in the same folder, and that Dhan runs `main.py` as a script. If Dhan keeps only one file, use a single-file build ([section 3](#3-set-it-up-on-dhan-cloud)). |
| **Kronos weights** | Dhan Cloud has no file access. So the pinned weights (about 115 MB) are downloaded from Hugging Face into memory at each start and checked against SHA-256. |
| **Kronos without torch** | Dhan installs packages from plain PyPI, where torch for Linux pulls in several GB of CUDA libraries. So on Dhan Cloud, Kronos runs through `kronos_numpy.py`, a NumPy re-implementation. The tests check that it produces exactly the same tokens as the official PyTorch model. |
| **Holidays** | NSE's 2026 trading holidays are listed in CONFIG; add 2027's when NSE publishes them. Separately, if no futures ticks and no new candles arrive by 09:25, the day is treated as closed. |
| **Charges** | Brokerage, STT, exchange charge, SEBI fee, stamp duty, IPFT and GST are estimated from the CONFIG rates. They feed the daily loss cap and the end-of-day report. Compare them with your contract notes. |

---

## 2. What is in the ZIP

```
nb_confluence_buyer_v1/
├── main.py              entry point: CONFIG block, start-up, main loop, entries, position management, EOD
├── data.py              instrument master, NSE calendar, history fetch/parse, candle stores, expiry and strike
│                        pick, expired-options data
├── feed.py              market-feed and 20-level-depth WebSockets (binary parser, auto-reconnect), order flow
├── signals.py           S1 OI, S2 price vs EMA9, S3 order flow, EMA9 exit rule, ATR for the scalp exits
├── vpin.py              S5 VPIN on 1-minute futures bars (BVC, volume buckets, percentile, net flow), VWAP and
│                        entry filters, replay with its GRID table, replayed trades priced on their options
├── kronos_gate.py       S4: loads Kronos once, runs 10 paths, PASS/FAIL, 60 s timeout, error handling
├── kronos_numpy.py      NumPy inference for Kronos-small + Kronos-Tokenizer-base (used on Dhan Cloud)
├── orders.py            LIMIT entry, exchange stop, trailing modifies, exits, DRY_RUN simulation
├── risk.py              loss cap, entry limits and pause, cooldown, trailing rule, scalp exit levels, charge model
├── broker.py            dhanhq wrapper: rate limits, retries, error classification, order/quote helpers
├── dhan_cloud_dependencies.txt   the lines for Dhan Cloud's Dependencies tab
├── requirements.txt     pinned packages for running on your own machine (CPU-only torch)
├── requirements-dev.txt requirements.txt + pytest
├── model/               vendored official Kronos PyTorch code (MIT licence), used locally when torch is installed
├── single_file/         the strategy merged into one file, in five variants (section 3)
├── tools/
│   ├── build_single_file.py  rebuilds single_file/ from the modules
│   ├── download_weights.py   downloads the pinned weights into ./weights
│   ├── run_local.py          runs the strategy on your own machine
│   └── weights_local.py      local-only reader: ./weights first, Hugging Face second
├── tests/               pytest suite with an offline fake of the Dhan API (166 tests)
└── README.md
```

> [!IMPORTANT]
> Upload to Dhan Cloud **only the ten `.py` files in the top folder**.
>
> `model/`, `tools/` and `tests/` are for running and testing on your own machine:
> - `model/` needs torch.
> - `tools/` and `tests/` read local files, which Dhan's code scanner would block.

---

## 3. Set it up on Dhan Cloud

1. **Create the strategy.** Dhan Cloud → new strategy → **Blank**. Name it, for example `NB Confluence Buyer v1`.
2. **Upload the code.** In the **Explorer**, upload these ten files:
   - `main.py`, `data.py`, `feed.py`, `signals.py`, `vpin.py`, `kronos_gate.py`, `kronos_numpy.py`, `orders.py`, `risk.py`, `broker.py`
   - Let `main.py` replace the default one.
   - **Upload the files; don't paste them.** Pasting long files into the browser editor can break Python's indentation.
3. **Dependencies tab.** Paste the six lines of `dhan_cloud_dependencies.txt`:
   ```
   dhanhq==2.3.0
   pandas==2.3.3
   numpy==2.3.5
   requests==2.34.2
   websockets==15.0.1
   pyOpenSSL==26.5.1
   ```
   Dhan requires pinned versions. No torch is needed.
4. **Global Variables.**
   - Create `TRADING_ENABLED` = `true`.
   - For the first day, also create `DRY_RUN` = `true`.
   - See [section 4](#4-global-variables-and-the-kill-switch).
5. **Schedule.** Monday to Friday, start 09:15, stop 15:30 IST. See [section 5](#5-schedule).
6. **Deploy.** Dhan's code scanner runs first.
   - The only `{{...}}` text in the code is the five Variable placeholders.
   - The uploaded files never touch files, the shell or environment variables.
   - If the scanner flags something unexpected, re-save and deploy once more. Dhan notes that its AI scanner can vary between runs.
7. **Read Terminal / Runs & Logs.** A healthy start looks like this:
   ```
   NB Confluence Buyer v1 | 2026-12-07 | mode=DRY_RUN (no orders) | stop=SL_LIMIT | engine=auto
   Variables: TRADING_ENABLED=true KILL_SWITCH_URL=unset DRY_RUN_VAR=true CLIENT_ID=set ACCESS_TOKEN=set
   Limits: loss cap Rs 2000, max 2 entries/day, 1 open, entries 09:30-14:30, square-off 15:15
   Funds: available=...
   NIFTY: index id=13 | future NIFTY-Dec2026-FUT id=58875 lot=65 tick=0.10 expiry=2026-12-29
   BANKNIFTY: index id=25 | future BANKNIFTY-Dec2026-FUT id=58872 lot=30 tick=0.20 expiry=2026-12-29
   torch/vendored model not importable (...); using the NumPy engine
   Kronos ready: engine=numpy tokenizer=[huggingface NeoQuasar/Kronos-Tokenizer-base@0e011738] model=[huggingface NeoQuasar/Kronos-small@901c26c1] in ...s
   NIFTY warm-up: futures 450 candles (OI from history API: yes), index 450 candles, last ...
   NIFTY option expiry: 2026-12-08
   ```
   After that you get:
   - 2 CANDLE lines (one per index) every 5 minutes
   - a HEALTH line every 5 minutes
   - every order request and response
   - an EOD SUMMARY at 15:20
**If Dhan Cloud keeps only one file** (uploaded files disappear, or the run log says `No code found in script data`), use the single-file build instead:
- There are five single-file strategies in `single_file/`. Each one has all ten modules merged, with the CONFIG block and variable placeholders still at the top. They differ only in a few CONFIG lines:

  | File | Entry needs | Exits besides the stop, trail and square-off | Tag prefix |
  |---|---|---|---|
  | `nb_full_confluence.py` | S1 OI + S2 EMA9 + S3 order flow + S4 Kronos | index closes against EMA9 | `NBCB1` |
  | `nb_ema_oi.py` | S1 OI + S2 EMA9 (Kronos is not loaded, so it starts faster) | index closes against EMA9 | `NBEO1` |
  | `nb_kronos_only.py` | S4 Kronos alone; Kronos picks CE (≥7/10 up) or PE (≥7/10 down) | only a fresh cross of EMA9 | `NBKR1` |
  | `nb_vpin.py` | S5 VPIN alone; toxic buying → CE, toxic selling → PE | the order flow flips (no EMA9 exit) | `NBVP1` |
  | `nb_vpin_scalp.py` | S5 VPIN, only with the trend (CE above the futures VWAP, PE below); no new entries 11:30–13:15; up to 3 entries a day | futures target 1.5 ATR, futures stop 1 ATR, 20-minute time stop, or the flow flips ([scalp mode](#scalp-mode-the-nb_vpin_scalppy-variant)) | `NBVS1` |

  All five keep the same order handling and risk rules: LIMIT entry, exchange stop, breakeven, trail, 15:15 square-off and the ₹2,000 daily cap. The two VPIN files refresh their candles 50 s (`nb_vpin.py`) and 55 s (`nb_vpin_scalp.py`) after each close instead of 40 s, so variants running side by side do not hit the history API in the same second (DH-904).
- Upload **only one** of these files as the strategy's only file, and delete every other file in the strategy. To run two variants at once, create a separate Dhan strategy for each. Each variant has its own tag prefix, so restart rebuilds never adopt another variant's orders. The daily loss cap is counted per strategy.
- To rebuild the files after editing the modules, run `python tools/build_single_file.py`. The full variant passes the whole test suite; the other four pass every test that does not depend on the full variant's defaults.

8. **Go live.** After a clean paper session, set `DRY_RUN` to `false` (or delete the variable) and restart.

---

## 4. Global Variables and the kill switch

| Variable | Needed? | Value | Effect |
|---|---|---|---|
| `CLIENT_ID`, `ACCESS_TOKEN` | automatic | — | Synced by Dhan Cloud. Nothing to do. |
| `TRADING_ENABLED` | **yes** | `true` / `false` | `false`: no new entries, and an open position is exited. An unset variable counts as `true`, so create it explicitly. |
| `DRY_RUN` | optional | `true` / `false` | `true` overrides `DRY_RUN = False` in CONFIG. The strategy logs simulated fills and calls no order endpoint. |
| `KILL_SWITCH_URL` | optional | an `https://` URL | A live kill switch, read 15 s before every candle close. |

Values are case-insensitive:
- **On:** `true`, `1`, `yes`, `on`, `enable`, `enabled`, `y`
- **Off:** `false`, `0`, `no`, `off`, `disable`, `disabled`, `stop`, `n`

> [!IMPORTANT]
> Dhan Cloud substitutes variables only when a run starts. Changing `TRADING_ENABLED` during a run has **no effect until the strategy restarts**.

The strategy checks three kill switches before every candle. If any one is off, it takes no new entries and exits the open position.

1. **`TRADING_ENABLED=false`, then restart the strategy.**
   - On start it rebuilds today's state from your Dhan orders and positions.
   - It exits any open position it opened, and takes no new entries.
2. **Dhan's account kill switch** (Dhan web or app).
   - Its status is read before every candle when `CHECK_DHAN_KILL_SWITCH = True`.
   - Dhan asks you to close positions and cancel pending orders before you activate it.
3. **`KILL_SWITCH_URL`**: any URL whose content you can change without touching the strategy. Examples: a one-cell Google Sheet published to the web as CSV, a JSON bin, or your own endpoint.
   - Accepted content: plain text `true` or `false` (first line), JSON `{"trading_enabled": false}`, or JSON `false`.
   - If the URL cannot be reached or its content is not recognised, the last known state is kept and a warning is logged.
   - Some hosts cache content for minutes, so allow for that delay.

---

## 5. Schedule

In the strategy's schedule settings, set **Monday to Friday, start 09:15, stop 15:30 IST**.

**Start-up:**
- Downloading the instrument master and the Kronos weights and warming up from history takes roughly 10–60 s.
- Entries are only allowed from the candle that closes at 09:30, so starting at 09:15 leaves plenty of margin. Starting a few minutes earlier is fine too: the strategy waits for the market.
- The first candle seen after start-up is partial, so its order flow is ignored.

**Holidays and weekends:**
- The process logs `Market closed today` and exits without trading.

**End of day:**

| Time (IST) | What happens |
|---|---|
| 15:15 | Any open position is squared off |
| 15:20 | The EOD summary is printed and the process exits (once flat) |
| 15:30 | The scheduler's stop is a backstop |

**Mid-day restarts are safe.** State is rebuilt from today's orders (every order is tagged with a correlation ID starting `NBCB1-`) and from your positions:
- entries already used today
- realised P&L and charges
- the last exit time, for the cooldown
- the open position, if any:
  - if its stop order is still live, the strategy adopts it
  - if no stop order is found, a new stop is placed immediately

---

## 6. How the strategy works

### Data, per index

- **Index spot (IDX_I):** 5-minute OHLC.
- **Current-month future (NSE_FNO):** 5-minute OHLCV plus OI.
- **Warm-up:**
  - The history API covers at least the 400 futures candles Kronos needs (`HISTORY_DAYS = 12` calendar days, extended to 30 if short) and enough index candles for EMA9.
- **Live feed:**
  - The market-feed WebSocket streams:
    - futures Full packets: last price and quantity, volume, ATP (the exchange's session VWAP), OI, 5-level depth
    - index ticker packets
  - The 20-level depth WebSocket runs alongside when your plan allows it.
- **Candle building:**
  - Candles are built from ticks.
  - About 40 s after each close they are reconciled with the official history candles.
- **Evaluation:**
  - Only closed candles are evaluated, 1.5 s after each 5-minute boundary, well inside the 5 s you asked for.

### Entry: all four signals must agree on the same closed candle

| Signal | Bullish (buy CE) | Bearish (buy PE) | Otherwise |
|---|---|---|---|
| **S1: futures OI** | OI crossed above EMA9(OI) on this candle or one of the 2 before, is still above it, rose on this candle, and the futures close rose (**long buildup**) | Same OI conditions with the futures close falling (**short buildup**) | OI below its EMA, no fresh cross, or OI not rising → no trade |
| **S2: index vs EMA9** | Index close crossed above EMA9 within the last 3 candles and is still above | Crossed below within the last 3 candles and is still below | No trade if price crossed EMA9 more than 2 times in the last 6 candles (whipsaw filter) |
| **S3: futures order flow** | All three agree bullish: delta ≥ +10% of candle volume, depth imbalance ≥ 1.2, and futures close above VWAP | All three agree bearish: delta ≤ −10% of volume, imbalance ≤ 0.83, and close below VWAP | Any disagreement → no trade |
| **S4: Kronos** | At least 7 of 10 paths end up, and the median move is ≥ +0.10% | At least 7 of 10 paths end down, and the median move is ≤ −0.10% | Otherwise → no trade |

How S3 is measured:
- **Delta** = buy-initiated minus sell-initiated futures volume, classified by the quote rule:
  - trade at or above the ask = buy
  - trade at or below the bid = sell
  - otherwise the tick rule decides
- **Depth imbalance** = bid quantity ÷ ask quantity, averaged over the candle.
- S3 gives no signal for a partial candle, a feed gap over 20 s, or fewer than 60 depth samples.

How S4 (Kronos) works:
- **Models:** Kronos-small with Kronos-Tokenizer-base, pinned to fixed Hugging Face revisions and loaded once.
- **Input:** the last 400 futures candles (open, high, low, close, volume).
- **Forecast window:** the next 3 market-hour candles (`y_timestamp`).
- **Sampling:** 10 paths through `predict_batch` with the input repeated 10 times; `sample_count=1`, `T=1.0`, `top_p=0.9`.
- **Each path's vote:** its close on the 3rd predicted candle compared with the last actual close.

**When S4 cannot give a verdict:**
- Inference over 60 s → no trade on that candle.
- A load failure or inference error → no new trades for the rest of the run, but open positions are still managed. Both are logged as CRITICAL.

**Speed:**
- Kronos only runs when S1–S3 already agree and no limit blocks the entry, so it rarely runs at all.
- On one CPU, 10 paths take about 0.3–0.4 s.

### S5: VPIN flow toxicity (the `nb_vpin.py` variant)

VPIN (Volume-Synchronized Probability of Informed Trading; Easley, López de Prado and O'Hara, 2012) measures how one-sided the futures order flow is. When aggressive buyers (or sellers) keep taking far more than the other side, the market makers quoting against them keep losing, and price tends to keep moving that way. A high VPIN says the flow is one-sided; the net flow says which side.

**Does Dhan have the data? Yes, with one gap that VPIN's authors designed around:**

| VPIN needs | On Dhan | What the strategy does |
|---|---|---|
| Every trade with its aggressor side (tick-by-tick) | **No.** The feed sends snapshots (last price, last quantity, cumulative volume), not each trade with a buyer/seller flag | Bulk Volume Classification on 1-minute bars (step 1 below), the method the VPIN authors published for bar data |
| 1-minute futures bars with volume | **Yes.** Intraday history API, `interval=1`, up to 90 days per request. Checked on the December NIFTY future: 374–375 bars a day with volume and OI | 14 calendar days at start-up, then today's bars every 5 minutes |
| Live volume | **Yes.** Full packets carry the cumulative day volume | Live 1-minute bars from the volume differences, so a short disconnect loses nothing |
| Volume of the index itself | **No** (no live index volume) | The current-month future |

How S5 is worked out at every 5-minute candle close:

1. **Classify each 1-minute futures bar** (Bulk Volume Classification): buy share = N(ΔP ÷ σ), where ΔP is the bar's price change, σ the standard deviation of the last 375 one-minute changes (one session) and N the normal distribution. A bar that rose by one σ counts as 84% buying; the overnight gap is never counted as flow.
2. **Fill equal-volume buckets** of about 1/50 of a session's volume:
   - Past sessions are split by their own volume, so each has exactly 50 buckets.
   - Today uses the average of the previous 5 sessions, but never less than yesterday's volume.
   - For the NIFTY future (about 2–5 million units a day) a bucket is roughly 40,000–100,000 units, about 7–8 minutes of trading.
3. **VPIN** = Σ |buy − sell| ÷ Σ volume over the last 25 buckets (about half a session). 0 = balanced, 1 = all one way.
4. **Percentile:** that VPIN against the last 500 buckets (about 10 sessions); at least 100 are needed.
5. **Net flow:** (buy − sell) ÷ volume over the last 5 buckets, all of them from today.

| S5 | When |
|---|---|
| **+1 (buy CE)** | VPIN percentile ≥ 80 and net flow ≥ +0.15 ("toxic buying") |
| **−1 (buy PE)** | VPIN percentile ≥ 80 and net flow ≤ −0.15 ("toxic selling") |
| 0 | Otherwise; also until 5 buckets have filled today (usually 15–30 minutes after the open), and when no futures bars have come for 10 minutes |

- **Exit:** besides the stop, breakeven, trail and 15:15 square-off, a position is closed when the net flow of the last 5 buckets turns 0.15 or more against it (`flow exit` in the logs). `nb_vpin.py` switches the EMA9 exit off.
- **Both indices signal:** the higher VPIN percentile wins.
- **Data refresh:** live 1-minute bars come from the feed. About 50 s after each candle, the official 1-minute bars replace them, which costs one extra history call per index every 5 minutes.
- **Cost of the computation:** about 10–25 ms per index per candle.
- **On pure noise** (random, balanced flow in a simulation), S5 still fires on about 4% of candles. A percentile always has a top 20%, and the net-flow test removes most but not all of it.

**Replay it on Dhan's own history before paper trading** (`VPIN_REPLAY_DAYS`):
1. Set `VPIN_REPLAY_DAYS = 10` in the CONFIG block (up to 45; use 30–45 for the scalp file, which trades more often) and run the strategy once, at any time, even after market hours.
2. Instead of trading, it fetches the 1-minute futures history and walks every 5-minute candle of those sessions with the live rules:
   - entry window and entry pause, entries a day, cooldown
   - the VWAP filter and the entry filters, if on
   - the flow exit and the 15:15 square-off
   - the scalp target, stop and time stop, if on, checked inside each 1-minute bar

   It never looks at a bar before that bar has closed.
3. It logs:
   - each trade in futures points, and a summary
   - a rough option P&L (0.5 delta × lot, less estimated charges)
   - how far the futures moved 15, 30 and 60 minutes after each signal
   - a GRID table that replays the same sessions with one setting changed at a time ([how to read it](#reading-the-grid-table))
   - with `VPIN_REPLAY_OPTIONS` (on by default): each trade priced on its real option, then the CONTRACT, OPTGRID and OPTCHECK tables ([replayed on real option prices](#replayed-on-real-option-prices))

   Then it stops. It places no orders and opens no feed.
   - Without option pricing it takes about a minute.
   - Option pricing adds about a second per option-data call. It stops at `VPIN_REPLAY_OPTION_CALLS` (1,500, shared by the indices): at most about 25 minutes, roughly 10 credits at 25 credits an hour. The last `OPTIONS` line says how many calls it made.
4. Set it back to `0` to trade.

With option pricing on, time decay is in the result. The option's own stop, breakeven and trail are still not simulated: the futures exits decide when each trade ends.

#### Reading the GRID table

The first row is your settings. Every other row changes one thing:
- stricter S5 thresholds (percentile 90, flow 0.25)
- the VWAP filter, the entry pause and the flow exit, each switched the other way
- with scalp exits on:
  - targets of 1 and 2 ATR, stops of 0.75 and 1.5 ATR
  - no time stop, or 10 or 30 minutes
  - breakeven at 1 ATR
  - S5's own exits only
- with scalp exits off: three scalp settings to compare with
- the [entry filters](#raise-the-win-rate-you-get-entry-filters): OI rising over 15 minutes, at most 1.5 or 3 ATR past VWAP, costs at most 0.15 or 0.25 ATR (and each one off, if you have it on)

| Column | Meaning |
|---|---|
| trades, win% | Trades, and the share that made money after costs |
| avg win, avg loss, RR | Average winning and losing trade in futures points after costs. RR = avg win ÷ avg loss |
| net/trade (SE) | Average trade after costs, and its standard error |
| net pts | Total after costs |
| 1st half, 2nd half | The same total, split into the older and the newer half of the sessions |

**Costs.** Every number is net of an estimated cost per trade, shown in the GRID header line:
- round-trip charges on a ₹100 premium ÷ (0.5 delta × lot)
- plus slippage of 0.004% of the futures price, about 1 NIFTY point

Option decay is not included.

**How to read it:**
- Judge a row by net/trade, not by win%. A row that wins more often but pays less per win is not better.
- A difference smaller than about 2 SE is luck. With up to 19 rows, one of them usually looks better by chance.
- A real improvement shows in both halves. Don't trust a row that made all its money in one half.
- Prefer changes that have a reason behind them, and confirm one on later sessions before you trade it.

This is the strategy's own replay on a **random walk with no edge** (made-up data), so every difference in it is luck:

```
GRID BANKNIFTY: 30 sessions; net of 6.0 futures pts a trade (charges Rs 54 / (0.5 delta x 30 qty) = 3.6, + 2.4 slippage); each row changes one setting from yours
GRID BANKNIFTY | rule                                     | trades | win% | avg win | avg loss |  RR  | net/trade (SE) | net pts | 1st half | 2nd half
GRID BANKNIFTY | your settings                            |     32 |   50 |   +35.5 |    -36.9 | 0.96 |     -0.7 (7.0) |   -22.6 |    +18.9 |    -41.5
GRID BANKNIFTY | VPIN pct>=90 flow>=0.25                  |      7 |   43 |   +38.3 |    -33.3 | 1.15 |    -2.6 (15.6) |   -18.1 |     +7.7 |    -25.8
GRID BANKNIFTY | VWAP filter off                          |     34 |   47 |   +35.5 |    -35.6 | 1.00 |     -2.2 (6.7) |   -73.1 |    -70.7 |     -2.4
GRID BANKNIFTY | no entry pause                           |     33 |   52 |   +35.8 |    -36.9 | 0.97 |     +0.6 (6.9) |   +18.3 |    +59.9 |    -41.5
GRID BANKNIFTY | target 1.0 ATR                           |     32 |   56 |   +27.2 |    -37.3 | 0.73 |     -1.0 (6.0) |   -33.1 |    -63.0 |    +29.9
GRID BANKNIFTY | target 2.0 ATR                           |     31 |   45 |   +33.5 |    -37.2 | 0.90 |     -5.3 (7.3) |  -163.0 |   -110.7 |    -52.3
GRID BANKNIFTY | stop 0.75 ATR                            |     32 |   41 |   +38.6 |    -28.8 | 1.34 |     -1.4 (6.3) |   -46.2 |    +47.4 |    -93.5
GRID BANKNIFTY | stop 1.5 ATR                             |     31 |   55 |   +31.5 |    -42.5 | 0.74 |     -1.9 (7.7) |   -59.3 |    +79.5 |   -138.7
GRID BANKNIFTY | no time stop                             |     30 |   50 |   +48.0 |    -42.4 | 1.13 |     +2.8 (8.4) |   +83.0 |   +138.2 |    -55.2
GRID BANKNIFTY | time stop 10 min                         |     32 |   53 |   +23.9 |    -27.9 | 0.86 |     -0.4 (5.5) |   -12.2 |    -43.5 |    +31.2
GRID BANKNIFTY | time stop 30 min                         |     30 |   57 |   +38.9 |    -42.6 | 0.91 |     +3.6 (7.8) |  +108.1 |   +109.1 |     -1.0
GRID BANKNIFTY | breakeven at 1.0 ATR                     |     32 |   44 |   +38.7 |    -32.5 | 1.19 |     -1.4 (7.0) |   -43.4 |     +4.9 |    -48.3
GRID BANKNIFTY | S5 exits only (no target/stop/time)      |     20 |   55 |  +168.9 |    -99.4 | 1.70 |   +48.2 (41.3) |  +963.2 |   +957.5 |     +5.8
GRID BANKNIFTY | flow exit off                            |     32 |   50 |   +35.5 |    -36.9 | 0.96 |     -0.7 (7.0) |   -22.6 |    +18.9 |    -41.5
GRID BANKNIFTY | OI must rise over 15 min                 |     18 |   39 |   +41.6 |    -36.4 | 1.14 |     -6.1 (9.8) |  -109.0 |    -93.7 |    -15.3
GRID BANKNIFTY | at most 1.5 ATR past VWAP                |     14 |   29 |   +37.6 |    -42.6 | 0.88 |   -19.7 (10.4) |  -275.5 |   -194.8 |    -80.7
GRID BANKNIFTY | at most 3.0 ATR past VWAP                |     27 |   44 |   +35.8 |    -37.8 | 0.95 |     -5.1 (7.8) |  -137.6 |    -91.8 |    -45.8
GRID BANKNIFTY | costs at most 0.15 ATR                   |      5 |   20 |   +57.5 |    -36.0 | 1.60 |   -17.3 (20.6) |   -86.4 |    -46.4 |    -40.1
GRID BANKNIFTY | costs at most 0.25 ATR                   |     32 |   50 |   +35.5 |    -36.9 | 0.96 |     -0.7 (7.0) |   -22.6 |    +18.9 |    -41.5
GRID BANKNIFTY: your settings = -22.6 pts = about Rs -339 over 30 sessions after costs (0.5 delta x 30 qty), before option decay. A row is only better if it wins in both halves and by more than a few SE.
```

The "S5 exits only" row made +963 points, about ₹14,000, on data with no edge:
- Its SE is 41 points a trade, so it is only 1.2 SE from zero.
- 957 of the 963 points came in the first half.

That is what luck looks like in this table. "time stop 30 min" (+108, all in the first half) is the same.

The entry filters' rows at the bottom show it from the other side. On data with no edge a filter can only drop trades at random, and here none of them beat your settings.

### Scalp mode (the `nb_vpin_scalp.py` variant)

Scalp mode keeps S5's entry and adds three exits, measured on the **futures price** in units of ATR (the average 5-minute range of the future):
- take the profit at a target
- cut the loss at a stop
- leave after a fixed time, whatever the price

The option's exchange stop (25% of premium), breakeven and trail keep running underneath as the backstop.

**The backstop when the loss budget is tight.** Normally a trade is skipped when the daily loss budget only allows an exchange stop tighter than `SL_MIN_PCT` (10%) of premium. That rule protects the plain strategy, where the exchange stop is the real exit. In scalp mode the real exit is the futures stop, which is expected to cost about `option delta × SCALP_STOP_ATR × ATR` of premium. Delta comes from the option chain's greeks; without them it is taken as 0.5 for ATM. So scalp mode still takes the trade when the tighter exchange stop sits beyond that move times `SCALP_BACKSTOP_BUFFER` (1.25).

This matters most for BANKNIFTY. Its monthly ATM premium is about ₹700–1,100 on a 30 lot, so with a ₹2,000 cap the budget stop is only about 6% of premium, and every signal used to be skipped. For example, on 11 Dec at 14:10: premium about ₹1,115, ATR 85, so the budget stop was 62.45 points. The scalp stop's expected move was 0.5 × 85 × 1.25 ≈ 53 points, so the trade is now taken. Set `SCALP_BACKSTOP_BUFFER = 0` to keep the plain 10% rule.

#### Win rate, reward : risk and costs

- A tighter target wins more often but pays less per win; a wider one pays more but wins less.
- In a market with no edge the two cancel exactly. Whatever the target and stop, the average trade is zero before costs, and costs make it negative.
- So exits alone can't make a strategy profitable. They decide how the entry's edge, if it has one, is paid out, and what win rate you need to break even:

| Target : stop (ATR) | Reward : risk | Win rate with no edge | Win rate needed after costs* |
|---|---|---|---|
| 0.75 : 1 | 0.75 : 1 | 57% | 66–68% |
| 1 : 1 | 1 : 1 | 50% | 57–60% |
| **1.5 : 1 (the default)** | **1.5 : 1** | **40%** | **46–48%** |
| 2 : 1 | 2 : 1 | 33% | 38–40% |

\* With costs of about 3 NIFTY futures points a trade (₹63 of charges ÷ (0.5 delta × 65) ≈ 1.9 points, plus about 1 point of spread and delay) and a 5-minute ATR of 16–20 points. Each replayed trade logs the ATR at entry, so you can check this on real data.
- Break-even win rate = (stop + cost) ÷ (target + stop).
- Without costs, the win rate on a market with no edge is stop ÷ (target + stop).

So a 65% win rate at 0.75 : 1 sounds good and still loses money, while 50% at 1.5 : 1 sounds poor and makes money (before option decay, below). A high win rate is worth having only above the line for its reward : risk.

#### Checked on random data

Six random walks of 45 sessions each (no edge by construction), replayed with S5 entries and these exits, before costs:

| Exits | Trades | Win rate (no-edge theory) | Reward : risk | Average trade ± SE |
|---|---|---|---|---|
| target 1, stop 1 ATR, 20-minute time stop | 309 | 50.2% (50%) | 1.01 | +0.1 ± 0.8 pts |
| target 1.5, stop 1 ATR, no time stop | 289 | 41.5% (40%) | 1.50 | +0.5 ± 1.0 pts |
| target 1.5, stop 1 ATR, 20-minute time stop | 293 | 45.1% | 1.23 | +0.1 ± 0.9 pts |
| target 2, stop 1 ATR, no time stop | 275 | 33.5% (33.3%) | 1.95 | −0.2 ± 1.2 pts |
| target 0.75, stop 1 ATR, no time stop | 315 | 56.8% (57.1%) | 0.76 | +0.0 ± 0.7 pts |
| S5's own exits only (flow flip, square-off) | 185 | 46.5% | 1.57 | +8.0 ± 4.7 pts |

- The win rates match the theory, and every average is within 2 SE of zero. So the replay adds no bias, and no exit creates an edge.
- A time stop lifts the win rate (45% instead of 40%) by closing trades before they reach the stop. It lowers reward : risk to match (1.23 instead of 1.5).
- The last row shows +8 points a trade on data with no edge. That is the size of luck to expect from a couple of hundred trades with wide exits.

#### What the scalp file changes, and why

| Setting | `nb_vpin_scalp.py` | Why |
|---|---|---|
| `SCALP_MODE` | `True` | Target 1.5 ATR, stop 1 ATR (1.5 : 1), 20-minute time stop, all on the futures price. Needs a win rate of about 47% after costs instead of about 58% at 1 : 1 |
| `VPIN_VWAP_FILTER` | `True` | Toxic selling while the future trades above VWAP is often a pullback in an uptrend, the kind of move that turns and hits a tight stop. With the filter, a CE needs the futures close above VWAP and a PE below it |
| `ENTRY_PAUSE` | `"11:30-13:15"` | Midday volume is thin, ranges are small, and costs are a bigger share of the target. An open position is still managed |
| `MAX_ENTRIES_PER_DAY` | `3` | Scalps are short, so the day has room for a third |

#### How the exits work in the live strategy

1. **At the fill:** it takes a futures quote no more than 5 s old and the ATR(14) of the 5-minute futures candles. It logs a `SCALP PLAN` line with the target, stop and time stop.
2. **Every loop (4 times a second):** it compares the latest futures price from the live feed with the levels, in this order: stop, target, time stop.
   - The target and stop need a futures price no more than 5 s old.
   - The time stop does not.
3. **Breakeven (optional):** with `SCALP_BREAKEVEN_ATR` above 0, the futures stop moves to the entry once the trade is that far in profit.
4. **Exit:** the option's exchange stop is converted into a marketable LIMIT order, as for the EMA exit.
5. **Missing data:**
   - If no fresh futures price is available at the fill, the levels are set as soon as one arrives.
   - After a restart, an adopted position gets levels from the futures price at that moment.
   - No entry is taken while the ATR is unknown (fewer than 14 futures candles).

**Why the futures price and not the option premium?**
- The futures ATR measures how far the index really moves in 5 minutes.
- The levels mean the same for a CE and a PE.
- The replay can test them on Dhan's 1-minute futures history.
- The option premium also moves with implied volatility and time decay.

**Option decay is not in the replay's costs.**
- An at-the-money weekly option loses roughly 0.5–2 premium points to time decay in 20 minutes, the most in the last days before expiry. At 0.5 delta that is 1–4 futures points.
- Add it to the 3 points of costs when you judge a result. With 2 points of decay (5 in all), the break-even win rate at 1.5 : 1 rises from 46–48% to about 50–53%.

### Getting the win rate you need

The win rate a strategy needs is set by its reward : risk and by everything a trade costs ([table above](#win-rate-reward--risk-and-costs)). So there are two ways to close a gap between the win rate you need and the one you get:
- **Need less:** make each trade cheaper. That means charges, slippage and option decay.
- **Get more:** skip the kinds of signal that lose most often.

Both can be measured on Dhan's data before money is at risk. Everything here runs on 1-minute bars of the future, the index and the options. Dhan has no tick-by-tick trades and keeps no history of market depth, so nothing here can use those.

#### Need less: costs, decay and the option you buy

| Lever | Setting | Effect | Measured by |
|---|---|---|---|
| Skip trades whose costs are a big part of the move | `VPIN_MAX_COST_ATR` | In a quiet market the ATR is small, so the ~3 NIFTY points of costs are a bigger share of the target. At 1.5 : 1, costs of 0.10 ATR need a 44% win rate; 0.25 ATR needs 50% | GRID rows "costs at most 0.15 / 0.25 ATR" |
| Buy in the money | `OPTION_STRIKE_OFFSET = 1` | A higher delta brings more of the futures move into the premium, and there is less time value to lose. Against that, more premium is at risk, and the spread can be wider | CONTRACT rows "1 ITM", "2 ITM" |
| Avoid the weekly that expires in a day or two | `OPTION_MIN_DAYS_TO_EXPIRY = 3` | An at-the-money weekly loses its time value fastest in its last two days. A later expiry decays slower but gains less on a quick move (less gamma), and its spread can be wider | CONTRACT rows "expiry >= 3 days", "expiry >= 7 days" |
| A wider target than stop | `SCALP_TARGET_ATR` / `SCALP_STOP_ATR` | 1.5 : 1 needs about 47% instead of about 58% at 1 : 1 (already in `nb_vpin_scalp.py`) | GRID target and stop rows |

`OPTION_MIN_DAYS_TO_EXPIRY = 1`, the default, keeps what the strategy always did: never the contract that expires today.

#### Raise the win rate you get: entry filters

All three are off by default. Each is a GRID row, so the replay shows what it would have done before you switch it on.

| Setting | S5 is skipped when | Why it might help |
|---|---|---|
| `VPIN_OI_CONFIRM = True` | The futures OI has not risen over the last 15 minutes | One-sided flow with rising OI means new positions. With falling OI it is short covering (behind a CE) or long unwinding (behind a PE), which tends to fade sooner |
| `VPIN_MAX_VWAP_ATR`, e.g. `1.5` | The futures are already more than this many ATR beyond their VWAP, in the signal's direction | A late entry into a stretched move often buys near its end |
| `VPIN_MAX_COST_ATR`, e.g. `0.25` | The round-trip cost is more than this many ATR | See the table above |

The CANDLE line says which filter stopped a signal, e.g. `S5=+0(toxic selling: VPIN pct 100, net flow -0.74, but futures 3.0 ATR below VWAP > 0.1)`.

These are reasoned guesses, not results: none of them has been replayed on real NSE data yet.

#### How to decide

1. Run one replay over 45 sessions (`VPIN_REPLAY_DAYS = 45`) with the settings you trade.
2. Switch a filter on, or change the option, only if the change:
   - beats your settings in both halves, in its GRID row (futures points) and in its OPTGRID or CONTRACT row (rupees on the option)
   - by more than about 2 SE
   - without losing most of the trades
3. Change one thing at a time, and paper-trade it on new sessions before trusting it.

#### Replayed on real option prices

With `VPIN_REPLAY_OPTIONS = True` (the default), every replayed trade is also priced on the option the strategy would have bought:

1. **The contract:** the nearest expiry at least `OPTION_MIN_DAYS_TO_EXPIRY` days after the trade's day, and the ATM strike at the entry, moved `OPTION_STRIKE_OFFSET` strikes in the money.
2. **The data:**
   - **An expired contract** comes from Dhan's expired-options data (`/charts/rollingoption`: the last 5 years, one day per call; it needs the same Data API access as the 1-minute history S5 already uses). Its 1-minute bars are labelled by distance from each minute's ATM strike (ATM, ATM+1, ...): up to 10 strikes either side for the nearest index expiry, 3 for the next two. The replay follows its fixed strike across these labels as the index moves.
   - **A contract that is still listed** comes from its own 1-minute bars (the intraday history API), with the strike from the instrument master.
3. **The prices:**
   - Entry: the option's close in the last minute of the signal's candle, plus slippage.
   - Exit: where the futures exit happened. For a scalp target or stop inside a 1-minute bar, the option's price at the same point of its own bar's range; for a bar that opened beyond the level, the option's open; otherwise the close.
   - Slippage: `VPIN_REPLAY_SLIPPAGE_PCT` (0.2% of the premium) each side, at least 2 ticks.
   - Charges: the strategy's charge model on the actual premiums.
4. **What this adds** to the futures estimate: time decay, the option's real delta and gamma, and moves in implied volatility.
5. **What it leaves out:** the option's own stop, breakeven and trail. The futures exits decide when a trade ends.

What it logs ([sample](#8-logs)):
- **Each trade:** the option, its premium in and out, and rupees after charges and slippage, or why it could not be priced.
- **A summary** in rupees, next to the 0.5-delta futures estimate of the same trades. The difference is what decay, the real delta and slippage did.
- **CONTRACT:** the same trades on other options: 1 and 2 strikes in the money, and expiries at least 3 and 7 days away. A row can price fewer trades than yours, for example when a later expiry's strike moves beyond the data's ±3 strikes. Compare rows that priced about the same number.
- **OPTGRID:** the GRID rows again, in rupees on your option.
- **OPTCHECK:** a check of one assumption (below).

**The assumption OPTCHECK checks.** The expired-options data names an expiry by a code: 1 = near, 2 = next, 3 = far. The replay takes code 1 on a given day to be the nearest expiry on or after that day, so on an expiry day it is the contract expiring that day. Dhan's documentation says only "1=Near", and its Python SDK describes the codes as 0–3.
- OPTCHECK turns a few premiums and their IVs back into the days to expiry they imply, and sets them beside the days the replay assumed.
- If the two agree within a few days, it logs "the expiry codes look right".
- If they are about a week apart, it logs a WARNING: the option results are for other contracts than intended. Don't use them; send me that log.

### Choosing between NIFTY and BANKNIFTY, and entry limits

- If both indices pass, the one with the higher Kronos agreement wins (without Kronos and with S5, the higher VPIN percentile). A tie goes to NIFTY.
- Entries are allowed only on candles closing between 09:30 and 14:30 IST, and not inside an `ENTRY_PAUSE` window (`nb_vpin_scalp.py`: 11:30–13:15).
- At most 1 open position and 2 entries per day (3 in `nb_vpin_scalp.py`).
- After any exit, the strategy waits one full candle before a new entry.
- No entry while the daily loss cap has been hit, a kill switch is off, or Kronos is unavailable.

### Before the order

1. **Pick the option.**
   - Fetch the option chain for the chosen expiry: the nearest one at least `OPTION_MIN_DAYS_TO_EXPIRY` days away (by default, never today's).
   - Take the strike nearest to spot, moved `OPTION_STRIKE_OFFSET` strikes in the money (0 by default).
   - Match it in the instrument master.
2. **Check price and liquidity.**
   - Get a fresh REST quote for that option.
   - The bid-ask spread must be ≤ 1% of LTP.
3. **Plan the stop:** SL distance = min(25% of premium, remaining loss budget ÷ quantity).
   - The remaining budget is ₹2,000 plus today's realised net P&L (after charges), minus this trade's estimated round-trip charges. A losing morning shrinks it; a winning one widens it.
   - If that distance is under 10% of the premium, the trade is **skipped**.
4. **Check funds and positions.**
   - Available funds must cover ask × quantity + 5% + charges.
   - There must be no existing position in that option.

### Orders

1. **Entry.** BUY LIMIT at the best ask.
   - If it is not filled within 10 s, it is cancelled with no chasing.
   - A partial fill is kept and protected.
2. **Stop.** Immediately after the fill, a SELL stop-loss-limit order goes to the exchange.
   - Its trigger is recomputed from the actual fill price.
3. **Trailing.** The stop only ever moves up.

   | Option premium vs entry | Stop |
   |---|---|
   | +20% | Moves to the entry price (breakeven) |
   | Above +30% | Trails 15% below the highest price since entry |

   The stop order is modified only when it would rise by at least 1% of the entry premium.

**Other exits:**

| Exit | Trigger | How it exits |
|---|---|---|
| **EMA exit** | Index close crosses back over EMA9 against the position (below EMA9 for a CE, above for a PE) | Converts the stop into a marketable LIMIT order, chasing the bid if needed |
| **Flow exit** (S5) | The net flow turns 0.15 or more against the position | Same as above |
| **Scalp exits** (`SCALP_MODE`) | The futures reach the target or the stop, or the time stop runs out ([scalp mode](#scalp-mode-the-nb_vpin_scalppy-variant)) | Same as above |
| **Square-off** | 15:15 IST | Same as above |
| **Daily loss cap** | Realised P&L + open MTM − estimated charges reaches −₹2,000 | Exits, and stops new entries for the day |
| **Kill switch** | Any kill switch is off | Exits; no new entries |

Without scalp mode there is no fixed profit target. A SELL is only sent after a positions check shows a long quantity, so the strategy can never go short.

---

## 7. Configuration

All settings are flat assignments in the CONFIG block at the top of `main.py`, so they are easy to edit in Dhan's editor. The most important ones:

| Group | Setting | Default | Meaning |
|---|---|---|---|
| Run | `DRY_RUN` | `False` | `True` logs simulated fills; no orders |
| | `TAG_PREFIX` | `"NBCB1"` | Correlation-ID prefix, used to find this strategy's own orders after a restart |
| Strategy | `SIGNALS` | `["S1","S2","S3","S4"]` | Entry signals that must agree; any non-empty subset of S1–S5. Without S4, Kronos is not loaded. With S4 alone, Kronos picks the direction. |
| | `EMA_EXIT_MODE` | `"close"` | `close`: exit when the index closes against EMA9. `cross`: exit only on a fresh cross. `off`: no EMA9 exit. |
| Instruments | `UNDERLYINGS` | NIFTY, BANKNIFTY | Index names in Dhan's instrument master |
| | `TIE_BREAK_ORDER` | NIFTY first | Winner when Kronos agreement is equal |
| | `LOTS` | `1` | Lots per trade |
| | `OPTION_STRIKE_OFFSET` | `0` | Strikes in the money: `0` = ATM, `1` = one in (CE: the next lower strike, PE: the next higher) |
| | `OPTION_MIN_DAYS_TO_EXPIRY` | `1` | The nearest expiry at least this many calendar days away. `1` never buys the contract that expires today; `3` also skips the one due tomorrow or the day after |
| Timing (IST) | `ENTRY_START` / `ENTRY_END` | `09:30` / `14:30` | Entry window (candle close times) |
| | `ENTRY_PAUSE` | `""` | No new entries inside these windows, e.g. `"11:30-13:15"` or `"11:30-13:15, 14:00-14:15"` (start included, end not). An open position is still managed |
| | `SQUARE_OFF_TIME` | `15:15` | Forced exit |
| | `EVAL_DELAY_SECONDS` | `1.5` | Delay after the candle boundary before evaluating |
| | `NSE_HOLIDAYS` | 2026 list | Days with no trading |
| S1 / S2 | `OI_EMA_PERIOD`, `PRICE_EMA_PERIOD` | `9` | EMA lengths |
| | `OI_CROSS_LOOKBACK`, `PRICE_CROSS_LOOKBACK` | `3` | A cross must be this recent |
| | `WHIPSAW_WINDOW` / `WHIPSAW_MAX_CROSSES` | `6` / `2` | Whipsaw filter |
| S3 | `DELTA_MIN_FRACTION` | `0.10` | Minimum \|delta\| ÷ volume |
| | `IMBALANCE_BULL` / `IMBALANCE_BEAR` | `1.2` / `0.83` | Depth thresholds |
| | `DEPTH_SOURCE` | `"auto"` | `auto` (20-level if streaming, else 5-level), or force `20`, `5`, or `totals` |
| S4 | `KRONOS_ENGINE` | `"auto"` | torch if installed, else NumPy |
| | `KRONOS_LOOKBACK` / `KRONOS_PRED_LEN` / `KRONOS_PATHS` | `400` / `3` / `10` | Input candles, forecast candles, paths |
| | `KRONOS_T` / `KRONOS_TOP_P` | `1.0` / `0.9` | Sampling |
| | `KRONOS_MIN_AGREE` / `KRONOS_MIN_MEDIAN_MOVE_PCT` | `7` / `0.10` | Pass rule |
| | `KRONOS_TIMEOUT_SECONDS` | `60` | Slower → no trade this candle |
| | `KRONOS_*_REVISION`, `KRONOS_*_SHA256` | pinned | Exact weights the strategy accepts |
| S5 | `VPIN_BUCKETS_PER_DAY` / `VPIN_WINDOW_BUCKETS` | `50` / `25` | Buckets per session; buckets in each VPIN value |
| | `VPIN_ADV_DAYS` / `VPIN_SIGMA_BARS` | `5` / `375` | Sessions averaged for today's bucket size; 1-minute changes behind σ |
| | `VPIN_HISTORY_DAYS` | `14` | Calendar days of 1-minute futures history loaded at start-up |
| | `VPIN_CDF_MIN` / `VPIN_CDF_BUCKETS` / `VPIN_MIN_HISTORY_BUCKETS` | `0.80` / `500` / `100` | Percentile needed, buckets it is measured against, minimum history |
| | `VPIN_FLOW_BUCKETS` / `VPIN_FLOW_MIN` | `5` / `0.15` | Net flow window and the minimum for a signal (and for the flow exit) |
| | `VPIN_EXIT_ON_FLOW_FLIP` | `True` | Exit when the net flow turns against the position |
| | `VPIN_VWAP_FILTER` | `False` | `True`: S5 counts only with the trend: CE when the futures close is above VWAP, PE when below |
| | `VPIN_OI_CONFIRM` | `False` | `True`: S5 also needs the futures OI up over the last 15 minutes ([entry filters](#raise-the-win-rate-you-get-entry-filters)) |
| | `VPIN_MAX_VWAP_ATR` | `0.0` | Above 0: skip S5 when the futures are already this many ATR past VWAP in the signal's direction |
| | `VPIN_MAX_COST_ATR` | `0.0` | Above 0: skip S5 when the round-trip cost is more than this many ATR |
| | `VPIN_REPLAY_DAYS` | `0` | Above 0: instead of trading, replay S5 with these settings over that many past sessions (up to 45), log the trades and the GRID table, then stop |
| | `VPIN_REPLAY_OPTIONS` | `True` | With `VPIN_REPLAY_DAYS`: also price every replayed trade on its option ([how](#replayed-on-real-option-prices)) |
| | `VPIN_REPLAY_OPTION_CALLS` | `1500` | At most this many option-data calls in one replay, shared by the indices (about 1 s each) |
| | `VPIN_REPLAY_SLIPPAGE_PCT` | `0.2` | Option slippage per side in the replay, % of premium (at least 2 ticks) |
| Scalp | `SCALP_MODE` | `False` | `True`: also exit at a futures target, a futures stop or a time limit ([scalp mode](#scalp-mode-the-nb_vpin_scalppy-variant)). `nb_vpin_scalp.py` sets it |
| | `SCALP_ATR_PERIOD` | `14` | ATR length, in 5-minute futures candles |
| | `SCALP_TARGET_ATR` / `SCALP_STOP_ATR` | `1.5` / `1.0` | Target and stop distance from the futures entry price, in ATR |
| | `SCALP_TIME_STOP_MINUTES` | `20` | Exit after this many minutes whatever the price; `0` = off |
| | `SCALP_BREAKEVEN_ATR` | `0.0` | Above 0: move the futures stop to the entry after this much profit, in ATR |
| | `SCALP_BACKSTOP_BUFFER` | `1.25` | Scalp mode: accept an exchange stop tighter than `SL_MIN_PCT` when it is still this many times wider than the futures stop's expected premium move (delta × stop ATR × ATR). 0 = off |
| Risk | `MAX_OPEN_POSITIONS` / `MAX_ENTRIES_PER_DAY` | `1` / `2` | |
| | `COOLDOWN_CANDLES_AFTER_EXIT` | `1` | Full candles to wait after an exit |
| | `DAILY_LOSS_CAP` | `2000.0` | ₹; realised + open MTM + charges |
| | `MAX_SPREAD_PCT` | `1.0` | Option spread limit, % of LTP |
| Orders | `ENTRY_FILL_TIMEOUT_SECONDS` | `10` | Cancel an unfilled entry after this |
| | `STOP_MODE` | `"SL_LIMIT"` | Or `"SUPER_ORDER"` |
| | `SL_PCT` / `SL_MIN_PCT` | `25` / `10` | Initial stop distance and minimum |
| | `BREAKEVEN_TRIGGER_PCT` | `20` | Move the stop to entry at +20% |
| | `TRAIL_START_PCT` / `TRAIL_GAP_PCT` / `TRAIL_STEP_PCT` | `30` / `15` / `1` | Trailing |
| | `SL_LIMIT_BUFFER_PCT` | `5` | Stop-limit price below the trigger |
| Charges | `BROKERAGE_PER_ORDER`, `STT_SELL_PCT`, ... | Dhan / NSE rates | Estimates for the loss cap and reports |
| API | `ORDER_RATE_PER_SEC`, `DATA_RATE_PER_SEC`, ... | below Dhan's limits | Request pacing |
| | `CHECK_DHAN_KILL_SWITCH` | `True` | Respect Dhan's account kill switch |
| | `USE_BROKER_PNL_EXIT_BACKSTOP` | `False` | Optional Dhan account-wide P&L exit at −`DAILY_LOSS_CAP`. Off by default because it acts on *all* positions in the account |

Overrides are checked against these keys, so a misspelt `--set KEY=...` in the local tools fails at once instead of being ignored.

---

## 8. Logs

Logs go to stdout, which is Dhan's Terminal and Runs & Logs. Timestamps are in IST.

These lines come from the offline test session:

```
ENTRY NIFTY CE NIFTY-Dec2026-26000-CE strike=26000.0 spot=26007.00 ltp=100.00 bid=99.95 ask=100.00 spread=0.05% qty=65 plan:SL 75.00 (25%, dist 25.00 = 25.0%)
ORDER REQUEST ENTRY tag=NBCB1-E1-100501-1 sym=NIFTY-Dec2026-26000-CE sid=42762 side=BUY type=LIMIT qty=65 price=100.0 product=INTRADAY dry_run=False
ORDER RESPONSE ENTRY ok=True data={'orderId': '1001', 'orderStatus': 'TRADED'} err=
ENTRY RESULT order=1001 status=TRADED filled=65 avg=100.00
ORDER REQUEST STOP tag=NBCB1-S1-100501-2 sym=NIFTY-Dec2026-26000-CE side=SELL type=STOP_LOSS qty=65 trigger=75.0 price=71.25 dry_run=False
STOP LIVE order=1002 status=PENDING trigger=75.00 limit=71.25
POSITION OPEN #1 NIFTY NIFTY-Dec2026-26000-CE qty=65 entry=100.00 SL=75.00 (limit 71.25) SL 75.00 (25%, dist 25.00 = 25.0%)
CANDLE 10:05 NIFTY     | OI=10050000 OI_EMA=10001616 S1=+1(long buildup) | close=26013.00 EMA9=25993.88 S2=+1(close crossed above EMA9 0 bar(s) ago) | delta=96850 vol=193050 imb=1.500[5] VWAP=26094.78 fut=26113.15 S3=+1(delta, depth and VWAP agree) | KRONOS votes=8/10 median=0.200% (0.3s) | DECISION=ENTER CE | skip=-
CANDLE 10:05 BANKNIFTY | OI=9960000 OI_EMA=9983616 S1=+0(OI below EMA9) | close=58929.20 EMA9=58966.05 S2=+0(below EMA9, no fresh cross) | delta=650 vol=193050 imb=1.500[5] VWAP=59100.00 fut=59029.18 S3=+0(order flow mixed (delta +0, depth +1, vwap -1)) | KRONOS votes=- median=-% (-s) | DECISION=NO TRADE | skip=S1-S3 not aligned
SL 75.00 -> 100.00 (breakeven at +20%) ltp=121.00 high=121.00
SL 100.00 -> 119.00 (trail 15% below high 140.00) ltp=140.00 high=140.00
STOP FILLED order=1002 avg=117.95
TRADE CLOSED #1 NIFTY NIFTY-Dec2026-26000-CE qty=65 entry=100.00 exit=117.95 gross=+1166.75 charges=64.85 net=+1101.90 | day net=+1101.90 | stop-loss hit
==============================================================================
EOD SUMMARY 2026-12-07 (LIVE)
Trade #1 NIFTY CE NIFTY-Dec2026-26000-CE qty=65 in 10:05:01 @ 100.00 out 10:05:11 @ 117.95 | gross +1166.75 charges 64.85 net +1101.90 | stop-loss hit
Entries 1 | realised gross +1166.75 | est. charges 64.85 | net +1101.90 | halted: no
Signals NIFTY     candles=1 S1 +1/-0 S2 +1/-0 S3 +1/-0 aligned=1 kronos run=1 pass=1 entries=1
Signals BANKNIFTY candles=1 S1 +0/-0 S2 +0/-0 S3 +0/-0 aligned=0 kronos run=0 pass=0 entries=0
```

**CANDLE line** (one per index, every candle):
- OI and its EMA9
- the index close and its EMA9
- delta and volume
- the depth imbalance and which depth was used
- VWAP and the futures close
- the Kronos votes, median move and time taken
- the decision, and the reason for any skip

With S5 (`nb_vpin.py`), the CANDLE line also carries VPIN, its percentile, the net flow and S5's verdict, and a flow exit names the flow that triggered it:

```
CANDLE 10:05 NIFTY     | ... S3=-1(delta, depth and VWAP agree) | VPIN=0.477 pct=100 flow=-0.74 S5=-1(toxic selling: VPIN pct 100, net flow -0.74) | KRONOS votes=- median=-% (-s) | DECISION=ENTER PE | skip=-
CANDLE 10:05 BANKNIFTY | ... | VPIN=0.142 pct=3 flow=0.01 S5=+0(VPIN pct 3 < 80: flow not toxic) | KRONOS votes=- median=-% (-s) | DECISION=NO TRADE | skip=S5 no signal
TRADE CLOSED #1 NIFTY NIFTY-Dec2026-26000-PE qty=65 entry=100.00 exit=96.95 gross=-198.25 charges=62.23 net=-260.48 | day net=-260.48 | flow exit: NIFTY net flow +0.54 over the last 5 VPIN buckets
```

With scalp mode (`nb_vpin_scalp.py`), the start-up lines show the rules, and each trade gets a `SCALP PLAN` line. These come from the offline tests' made-up data:

```
Limits: loss cap Rs 2000, max 3 entries/day, 1 open, entries 09:30-14:30 (paused 11:30-13:15), square-off 15:15
VPIN: 50 buckets/day, window 25 buckets; trade when VPIN pct >= 80 and net flow of the last 5 buckets >= 0.15 either way, CE only above the futures VWAP and PE only below; flow exit on
Scalp exits: futures target 1.5 ATR, stop 1 ATR (reward : risk 1.5 : 1), time stop 20 min, breakeven off | ATR(14) of 5-minute futures candles; the option's exchange stop (25% of premium) stays as the backstop (tighter when the loss budget needs it, down to 1.25 x the futures stop's expected premium move)
...
POSITION OPEN #1 NIFTY NIFTY-Dec2026-26000-PE qty=65 entry=100.00 SL=75.00 (limit 71.25) SL 75.00 (25%, dist 25.00 = 25.0%)
SCALP PLAN #1 NIFTY PE: futures 26086.85, ATR(14) 6.14 -> target 26077.64, stop 26092.99, time stop 10:25:01
CANDLE 10:05 NIFTY     | ... | VPIN=0.477 pct=100 flow=-0.74 S5=-1(toxic selling: VPIN pct 100, net flow -0.74, futures below VWAP 26105.22) | ATR=6.14 | KRONOS votes=- median=-% (-s) | DECISION=ENTER PE | skip=-
TRADE CLOSED #1 NIFTY NIFTY-Dec2026-26000-PE qty=65 entry=100.00 exit=107.95 gross=+516.75 charges=63.60 net=+453.15 | day net=+453.15 | scalp target: NIFTY futures 26077.59 reached 26077.64 (+9.3 pts)
...
Exits: scalp target 1 | won 1 of 1 after charges (avg win 453.15, avg loss -)
```

The other exits, and the two filters, read like this:

```
TRADE CLOSED #1 ... | scalp stop: NIFTY futures 26093.04 crossed 26092.99 (-6.2 pts)
SCALP #1 breakeven: NIFTY futures 26083.16 reached 26083.78 -> futures stop moved to the entry 26086.85
TRADE CLOSED #1 ... | breakeven stop: NIFTY futures 26086.95 back at the entry 26086.85
TRADE CLOSED #1 ... | time stop: 20 min (NIFTY futures price stale)
CANDLE 10:05 NIFTY     | ... S5=+0(toxic selling: VPIN pct 100, net flow -0.74, but futures 26086.85 not below VWAP 25839.00) | ... | DECISION=NO TRADE | skip=S5 no signal
CANDLE 10:05 NIFTY     | ... | DECISION=SKIP | skip=entry pause 10:00-10:30
```

The `Exits:` line in the EOD summary counts each kind of exit and says how many trades won after charges.

A replay (`VPIN_REPLAY_DAYS`) logs lines like these (from the offline test's made-up data, not a real result), then the GRID table ([how to read it](#reading-the-grid-table)):

```
Rules: entries 09:30-14:30 (paused 11:30-13:15), max 3 a day, 1 candle cooldown, VPIN pct >= 80 and net flow of the last 5 buckets >= 0.15, VWAP filter, flow exit on, scalp exits: futures target 1.5 ATR, stop 1 ATR (reward : risk 1.5 : 1), time stop 20 min, breakeven off | ATR(14) of 5-minute futures candles, square-off 15:15
REPLAY NIFTY NIFTY-Dec2026-FUT: 5325 one-minute bars, sessions 2026-12-03 .. 2026-12-07 (3), computed in 0.0s
REPLAY NIFTY 2026-12-07 PE in 09:40 @ 25900.00 -> out 09:42 @ 25889.14 (target) | +10.9 pts | at entry VPIN pct 100 flow -0.96 ATR 7.24
REPLAY NIFTY 2026-12-07 PE in 09:50 @ 25860.00 -> out 09:53 @ 25844.85 (target) | +15.1 pts | at entry VPIN pct 100 flow -1.00 ATR 10.10
REPLAY NIFTY 2026-12-07 PE in 10:00 @ 25820.00 -> out 10:04 @ 25800.56 (target) | +19.4 pts | at entry VPIN pct 100 flow -1.00 ATR 12.96
REPLAY NIFTY result: 3 trades, 3 won (100%), net +45.4 futures pts (avg +15.1, best +19.4, worst +10.9)
REPLAY NIFTY rough option P&L: +45.4 pts x 0.5 delta x 65 qty = Rs +1477 before option decay, less est. charges Rs 188 (Rs 63 a trade) = Rs +1289
REPLAY NIFTY signals: 11 in the entry window (CE 0 / PE 11); futures move in the signal's direction after 15 min avg +60.0 pts (right 100%), 30 min avg +120.0 pts (right 100%)
GRID NIFTY: 3 sessions; net of 3.0 futures pts a trade (charges Rs 63 / (0.5 delta x 65 qty) = 1.9, + 1.0 slippage); each row changes one setting from yours
...
REPLAY BANKNIFTY result: no trades
```

With option pricing (`VPIN_REPLAY_OPTIONS`, [how it works](#replayed-on-real-option-prices)), each trade line ends with its option, and the option tables follow the GRID. Again made-up data from the offline tests:

```
Options: ATM strike, nearest expiry at least 1 day away; every trade is also priced on that option (slippage 0.20% of premium a side, at most 1500 option-data calls)
OPTIONS NIFTY: WEEK expiries, strikes every 50; past expiries assumed: 2026-12-01; listed: 2026-12-08, 2026-12-15
REPLAY NIFTY 2026-11-30 PE in 09:55 @ 25840.00 -> out 15:15 @ 25580.00 (square-off) | +260.0 pts | at entry VPIN pct 100 flow -0.97 | option PE 25850 2026-12-01: 105.21 -> 234.53, Rs +8326 after Rs 80 charges
REPLAY NIFTY 2026-12-07 PE in 09:40 @ 25900.00 -> out 10:30 @ 25700.00 (end of data) | +200.0 pts | at entry VPIN pct 94 flow -0.96 | option PE 25900 2026-12-08: 100.20 -> 199.60, Rs +6386 after Rs 75 charges
REPLAY NIFTY options: 2 of 2 trades priced on the option
REPLAY NIFTY options: 2 won (100%) after charges and slippage, net Rs +14712 = Rs +7356 a trade (SE 970); avg win Rs +7356, avg loss none, RR -; average premium paid 102.70
REPLAY NIFTY options vs the futures estimate of the same 2 trades (0.5 delta, same charges): Rs +14712 vs Rs +14795; the difference (time decay, the option's real delta, slippage) is Rs -83 = Rs -42 a trade
...
CONTRACT NIFTY | option bought                  | priced | win% | avg win | avg loss |  RR  | Rs/trade (SE) |  net Rs | premium
CONTRACT NIFTY | yours: ATM, expiry >= 1 day    |    2/2 |  100 |   +7356 |        - |    - |   +7356 (970) |  +14712 |   102.7
CONTRACT NIFTY | 1 ITM, expiry >= 1 day         |    2/2 |  100 |   +7346 |        - |    - |   +7346 (970) |  +14691 |   127.8
CONTRACT NIFTY | ATM, expiry >= 3 days          |    1/2 |  100 |   +6378 |        - |    - |     +6378 (-) |   +6378 |   120.2
CONTRACT NIFTY not priced: ATM, expiry >= 3 days: strike outside the listed range 1; ATM, expiry >= 7 days: strike outside the listed range 1
OPTGRID NIFTY | rule                                     | priced | win% | avg win | avg loss |  RR  | Rs/trade (SE) |  net Rs | 1st half | 2nd half
OPTGRID NIFTY | your settings                            |    2/2 |  100 |   +7356 |        - |    - |   +7356 (970) |  +14712 |    +8326 |    +6386
OPTCHECK NIFTY 2026-11-30 WEEK PE expiry 1 at 09:30: strike 25950, premium 107.00, IV 12.0%, spot 25936.00 -> about 2.4 days to expiry implied; assumed 2026-12-01 (1.2 days)
OPTCHECK NIFTY: implied minus assumed days to expiry, median +1.1 over 1 check: the expiry codes look right (weekends and holidays count, so a day or two either way is normal).
OPTIONS NIFTY: 12 option-data calls
```

With entry filters or another option choice, the start-up lines say so, and the CANDLE line names the filter that stopped a signal or the OI change that let it through:

```
Options: 1 strike in the money, nearest expiry at least 3 days away
VPIN: 50 buckets/day, window 25 buckets; trade when VPIN pct >= 80 and net flow of the last 5 buckets >= 0.15 either way, CE only above the futures VWAP and PE only below, entry filters: futures OI up over 15 min, at most 1.5 ATR past VWAP, costs at most 0.25 ATR; flow exit on
NIFTY option expiry: none at least 3 days away (listed: 2026-12-08)
CANDLE 10:05 NIFTY     | ... S5=+0(toxic selling: VPIN pct 100, net flow -0.74, but costs 3.0 pts = 0.48 ATR > 0.01) | ATR=6.14 | ... | DECISION=NO TRADE | skip=S5 no signal
CANDLE 10:05 NIFTY     | ... S5=-1(toxic selling: VPIN pct 100, net flow -0.74, OI +60000 in 15 min) | ... | DECISION=ENTER PE | skip=-
```

**Signals line** (at the end of the day): how often each signal fired in each direction.

**Severity:**
- `WARNING` and `CRITICAL` lines (kill switch, loss cap, Kronos failure, feed failure) are worth alerting on.
- In DRY_RUN, simulated fills are marked `[DRY_RUN]`.

---

## 9. Run and test it on your own machine

Not needed for Dhan Cloud. Use these commands for a local paper run, or to check changes.

**Set up:**

```bash
cd nb_confluence_buyer_v1
python3.11 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt          # CPU-only torch comes from download.pytorch.org
python tools/download_weights.py             # pinned Kronos weights into ./weights (SHA-256 checked)
```

**Run the tests** (offline, about a minute):

```bash
python -m pytest -q tests
```

**Run the strategy:**

```bash
export DHAN_CLIENT_ID=...                    # your credentials stay in the environment, never in the code
export DHAN_ACCESS_TOKEN=...
python tools/run_local.py --dry-run          # real market data, simulated fills
python tools/run_local.py --dry-run --set DAILY_LOSS_CAP=1500 --set KRONOS_ENGINE='"numpy"'
```

**Notes:**
- `tools/run_local.py` loads weights from `./weights` first and falls back to Hugging Face.
- It uses torch when torch is installed (`KRONOS_ENGINE = "auto"`).
- Order APIs called from your own computer need your static IP whitelisted with Dhan. Dhan Cloud does not.

**What the tests cover:**
- S1–S3 and the EMA exit, including:
  - the whipsaw filter
  - history without OI
- Risk:
  - loss cap and cooldown
  - stop sizing
  - breakeven and trailing
  - charges
- Feed:
  - binary packet parsing (ticker, Full, OI, disconnect, 20-level depth)
  - candle building
  - quote/tick-rule delta
  - depth fallback
- Data:
  - instrument-master parsing against real master rows
  - expiry and strike selection, past expiries, and the expired-options answer
  - history timestamp detection
- Kronos:
  - the NumPy engine against the official PyTorch model, token for token
- VPIN and scalp mode:
  - VPIN, its percentile and the net flow; the replay's one-pass computation against the live one at every candle
  - ATR across session gaps, the scalp levels, the order of the exits, breakeven and stale prices
  - the VWAP filter and the entry pause
  - replay exits inside a 1-minute bar, and the GRID table
  - the OI, stretch and cost entry filters, live and in the replay
  - replayed trades priced on their options: a strike followed across Dhan's ATM labels, exits inside a bar, listed contracts and strike offsets, the reasons a trade cannot be priced, and the expiry-code check
- Full sessions against a fake Dhan API:
  - entry, stop, breakeven, trailing and stop fills
  - stop-limit chase, EMA exit, 15:15 square-off and loss cap
  - kill switches, tie-break and bearish puts
  - DRY_RUN making no order calls, spread and position checks
  - restart adoption
  - Super Order mode
  - scalp target, stop, breakeven and time-stop exits
  - the entry filters blocking or passing a signal, an in-the-money strike, a later expiry
  - start-up on a holiday and with missing credentials

---

## 10. Assumptions and known limits

### How I read the signal rules

- **"OI up + close up" in S1:** OI rose on this candle, and the futures close rose versus the previous candle.
- **"Crossed within the last 3 candles":** the cross happened on this candle or one of the 2 before it.
- **"Crossed EMA9 more than 2 times in the last 6 candles"** counts crossings in either direction. A close that only touches the EMA keeps its previous side.
- **VWAP is the exchange's ATP** for the futures contract, taken from the feed. If no ATP is available, a session VWAP built from today's candles is used. The replay has no ATP, so its VWAP filter uses a VWAP from the 1-minute bars (typical price × volume).
- **ATR** is the simple average of the true range of the last 14 five-minute futures candles. A session's first candle uses only its own high − low, so the overnight gap does not inflate it.
- **Daily loss cap:** realised P&L + open mark-to-market − estimated charges (both legs) ≤ −₹2,000. Breaching it exits the position and stops entries for the day. The initial stop is sized so that a stop-out stays inside the remaining budget.

### Things that can go wrong

- **A stop-limit order can be skipped by a fast gap.** The 3-second chase limits the damage but cannot remove it.
- **Kronos is not validated on Indian index futures.** It is a research model trained on many markets, and its forecasts here are unproven. It acts here only as a final filter. Treat a FAIL as "not confirmed", not as a forecast.
- **The strategy assumes it is the only thing trading these options in the account.**
  - A restart adopts only positions opened by its own tagged orders today.
  - A manual trade in the same option blocks a new entry in it.
- **Charges are estimates.**
- **Lot sizes and NSE holidays change over time.** Lot sizes are read from the master every day. The holiday list needs a yearly update.
- **Dhan Cloud's AI code scanner can be inconsistent.** Re-save and deploy again before changing code.
- **The strategy keeps nothing on disk** (Dhan Cloud doesn't allow it). After a restart, today's state comes back from Dhan's order book and positions; earlier days are not needed.
- **VPIN (S5) is an estimate from 1-minute bars, not from classified trades.** Dhan has no tick-by-tick trade feed with the aggressor side, so the buy/sell split comes from each bar's price change. Studies of VPIN disagree on how well it predicts; Andersen and Bondarenko (2014) found much of its signal follows volume and volatility. Replay it (`VPIN_REPLAY_DAYS`) and paper-trade it before trusting it.
- **Around the monthly expiry,** futures volume moves to the next contract.
  - From the expiry day the strategy uses next month's future, whose earlier sessions traded far less. For example, the December NIFTY future traded 1.6 M on 18 Nov, 4.6 M on 20 Nov and 7.4 M on the 23 Nov expiry day, then about 2–5 M a day.
  - Past sessions are therefore sized by their own volume, which keeps the VPIN history comparable. A simulation of a roll with the older 5-day-average sizing gave almost no signals for two weeks after expiry.
  - Today's bucket size still comes from earlier sessions, so on the expiry day and the day after, VPIN can read a little high or low.
- **S5 needs history:** with no 1-minute history (a new contract, or the API failing at start-up) it stays at 0 and logs why. The live bars build it up again over the following sessions.
- **Scalp exits are judged on the futures price, but the order is on the option.**
  - The exit fills at the option's bid when the futures touch the level, not at a fixed premium.
  - At 0.5 delta, a 1.5 ATR futures target is worth about 0.75 ATR on the option, less time decay and the spread.
- **The replay is an approximation:**
  - Its futures costs leave out option decay ([scalp mode](#scalp-mode-the-nb_vpin_scalppy-variant)); the option pricing puts it back.
  - Inside each 1-minute bar it assumes the price went open → adverse extreme → favourable extreme → close. So when one bar touches both the stop and the target, it counts the stop.
  - It replays each index on its own. Live, only one position is open at a time, so when both indices signal together there are fewer live trades than the two replays add up to.
- **The GRID table invites overfitting.** It has up to 19 rows (and OPTGRID repeats them), and on a few dozen trades one of them will look better by luck. A setting picked as the best row needs to prove itself on later sessions.
- **The option pricing has limits of its own:**
  - Dhan's expired-options data covers 10 strikes either side of the ATM for the nearest index expiry and 3 for the next two. A trade whose strike drifts further away is not priced.
  - Which contract each expiry code means is an assumption; OPTCHECK tests it ([above](#replayed-on-real-option-prices)).
  - The prices are 1-minute bars, not the bid and ask at that moment. Slippage is a flat 0.2% of the premium a side (at least 2 ticks); spreads are wider in fast markets and on far strikes.
  - The option's own stop, breakeven and trail are not simulated.
- **The entry filters have not been tried on real data.** They are off by default; switch one on only after the replay supports it.

---

## 11. Sources

**Dhan Cloud documentation (docs.dhanhq.co/cloud):**
- [Writing strategies](https://docs.dhanhq.co/cloud/writing-strategies/) (multi-file strategies, `{{CLIENT_ID}}` / `{{ACCESS_TOKEN}}`)
- [Variables](https://docs.dhanhq.co/cloud/core-concepts/variables)
- [Dependencies](https://docs.dhanhq.co/cloud/core-concepts/dependencies)
- [Execution environment](https://docs.dhanhq.co/cloud/core-concepts/execution-environment)
- [Code scanner](https://docs.dhanhq.co/cloud/security/code-scanner)

**DhanHQ v2 API documentation ([dhanhq.co/docs/v2](https://dhanhq.co/docs/v2/), also at [docs.dhanhq.co/api/v2](https://docs.dhanhq.co/api/v2/annexure)):**
- orders, Super Order, historical data, market quote, option chain
- live market feed, 20-level depth
- funds, positions, kill switch

**VPIN:**
- Easley, López de Prado and O'Hara (2012), "Flow Toxicity and Liquidity in a High-Frequency World", *Review of Financial Studies* 25(5).
- Easley, López de Prado and O'Hara (2016), "Discerning Information from Trade Data", *Journal of Financial Economics* 120(2) (Bulk Volume Classification).
- Andersen and Bondarenko (2014), "VPIN and the Flash Crash", *Journal of Financial Markets* 17 (a critique).

**Code and models:**
- DhanHQ Python SDK: https://github.com/dhan-oss/DhanHQ-py (`dhanhq==2.3.0`)
- Kronos: https://github.com/shiyu-coder/Kronos (MIT). The vendored `model/` comes from commit `67b630e6`.
- Weights:
  - https://huggingface.co/NeoQuasar/Kronos-small
  - https://huggingface.co/NeoQuasar/Kronos-Tokenizer-base
- CPU-only PyTorch wheels: https://download.pytorch.org/whl/cpu
