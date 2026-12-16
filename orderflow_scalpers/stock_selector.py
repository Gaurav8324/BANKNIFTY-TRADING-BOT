# =============================================================================
# OF Stock Selector v1  -  Dhan Cloud strategy (Python 3.11, DhanHQ v2, dhanhq SDK)
#
# NIFTY 500 cash stocks, intraday. At 11:30 every stock gets an order-flow score: the cross-sectional z-score
# average of
#   - its distance from the session VWAP in daily ATRs,
#   - its session cumulative delta (bulk-volume classified 1-minute delta) as a share of its volume,
#   - its move since the open,
#   - the drift of its VWAP over the last 30 minutes (daily ATRs).
# Bullish top 5: the highest scores that are above VWAP, with CVD > 0 and up since the open (turnover so far at
# least Rs 20 crore); bearish top 5: the mirror image. One stock a side: the best score of its five.
# MARKET_FILTER "breadth" (default) trades only the side the market agrees with: the median stock of the
# universe up since the open -> the bullish pick, down -> the bearish pick. "off" trades both picks.
# Trade: marketable limit order right after the checkpoint, exchange stop-loss 0.4 x daily ATR(14) away, no
# target, square-off 15:15. Size: Rs 750 risk / stop distance, at most Rs 1.25 lakh in one stock.
# Daily loss cap Rs 2,000. REPLAY_DAYS > 0 replays the same rules over Dhan's 1-minute history instead.
# See README.md for setup, schedule, backtest results and assumptions.
# =============================================================================

# ============================== CONFIG (edit here) ===========================
# Flat assignments only (safe to edit in the Dhan Cloud browser editor).

# --- run mode ------------------------------------------------------------------------------------------
DRY_RUN = True                     # True: paper trading, no order is ever sent. Live orders need False here
                                   #   AND the Global Variable DRY_RUN not "true".
TAG_PREFIX = "OFST1"               # correlationId prefix of every order (restart recovery finds them by it)
STRATEGY_NAME = "OF Stock Selector v1"
REPLAY_DAYS = 0                    # >0: do not trade; replay the strategy over the last N sessions of Dhan's
                                   #   1-minute history, log every day's top 5 lists, every trade and a summary,
                                   #   then stop (max 60; about 1-2 history calls per stock, so start with 10-20)

# --- universe ----------------------------------------------------------------------------------------------
UNIVERSE = "NIFTY500"              # NIFTY500 | FNO (stocks with futures, from the instrument master) | LIST
UNIVERSE_URLS = [                  # where the NIFTY 500 list is read from (first that works)
    "https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv",
    "https://archives.nseindia.com/content/indices/ind_nifty500list.csv",
    "https://www.niftyindices.com/IndexConstituent/ind_nifty500list.csv",
]
UNIVERSE_FALLBACK = "FNO"          # NIFTY500 list unavailable -> FNO, or LIST (UNIVERSE_SYMBOLS)
UNIVERSE_SYMBOLS = []              # NSE symbols for UNIVERSE = "LIST", e.g. ["RELIANCE", "HDFCBANK"]
EXCLUDE_SYMBOLS = []               # never traded
INSTRUMENT_MASTER_URL = "https://images.dhan.co/api-data/api-scrip-master-detailed.csv"

# --- session (IST) ---------------------------------------------------------------------------------------------
SESSION_START = "09:15"
SESSION_END = "15:30"
CHECKPOINT_TIME = "11:30"          # features use the 1-minute bars that end by this time; entry right after
LATEST_SELECTION_TIME = "11:45"    # data not ready by then (late start, history API down): no trade today
SQUARE_OFF_TIME = "15:15"
EOD_SUMMARY_TIME = "15:20"         # end-of-day report, then stop once flat
NO_DATA_CLOSED_AFTER = "09:25"     # no market data by then: holiday, stop
HOLIDAYS = [
    "2026-01-15", "2026-01-26", "2026-03-03", "2026-03-26", "2026-03-31", "2026-04-03",
    "2026-04-14", "2026-05-01", "2026-05-28", "2026-06-26", "2026-09-14", "2026-10-02",
    "2026-10-20", "2026-11-10", "2026-11-24", "2026-12-25",
]                                  # NSE trading holidays; add 2027 when NSE publishes them
HISTORY_CALENDAR_DAYS = 30         # 1-minute history read per stock (ATR(14), sigma, relative volume)
MIN_HISTORY_BARS = 300             # an earlier session counts for ATR / sigma / volume with >= 300 bars
MIN_TODAY_BAR_SHARE = 0.5          # a stock needs 1-minute bars in at least half of today's minutes so far

# --- selection ---------------------------------------------------------------------------------------------------
COMPONENTS = ["vwap_atr", "cvd_share", "ret_open", "slope30"]   # averaged cross-sectional z-scores
TOP_N = 5                          # bullish top 5 / bearish top 5
MIN_TURNOVER = 2.0e8               # Rs traded by the checkpoint (2e8 = Rs 20 crore)
ALIGN = True                       # bullish: above VWAP, CVD > 0, up since the open (bearish: the mirror)
MAX_VWAP_ATR = 9.0                 # not more than 9 daily ATRs from VWAP (bad prints)
PICK_RULE = "score"                # which of the five: score (best composite) | cvd | rvol | least_extended
MARKET_FILTER = "breadth"          # breadth: only the side the median stock's move since the open agrees with
                                   #   | off: both picks (the backtest without the filter lost money)
TRADE_SIDES = ["LONG", "SHORT"]
FALLBACK_PICKS = 1                 # pick not tradable (rejected, spread, margin): try the next of its five

# --- trade -----------------------------------------------------------------------------------------------------------
STOP_ATR = 0.4                     # exchange stop-loss this many daily ATR(14) from the entry
TARGET_R = 0.0                     # 0 = no target (held to the square-off); e.g. 2.0 = target at 2x the stop
RISK_PER_TRADE = 750.0             # Rs lost at the stop (quantity = risk / stop distance) ...
MAX_EXPOSURE_PER_STOCK = 125000.0  # ... but at most this much Rs in one stock (2 stocks fit Rs 50k at 5x)
ADOPT_STOP_PCT = 1.0               # restart with a position and no stop before the history is loaded: stop 1 %

# --- risk ----------------------------------------------------------------------------------------------------------
MAX_OPEN_POSITIONS = 2
MAX_ENTRIES_PER_DAY = 2
COOLDOWN_MINUTES = 0
DAILY_LOSS_CAP = 2000.0            # Rs: realised + open MTM + estimated charges
MAX_SPREAD_PCT = 0.3               # (ask - bid) at most this % of the mid price
CHECK_MARGIN = True                # live: ask Dhan's margin calculator before each entry
KILL_SWITCH_EXITS = True           # a kill switch also closes open positions

# --- orders & stops ---------------------------------------------------------------------------------------------------
ENTRY_FILL_TIMEOUT_SECONDS = 10
SL_LIMIT_BUFFER_PCT = 0.5          # stop-limit price this far beyond the trigger
SL_LIMIT_BUFFER_MIN_TICKS = 5
STOP_POLL_SECONDS = 2.0
POSITION_RECONCILE_SECONDS = 30
STOP_TRIGGER_GRACE_SECONDS = 3.0   # a triggered stop-limit not filled after this is chased
EXIT_CHASE_SECONDS = 2.0
EXIT_MAX_ATTEMPTS = 8

# --- data at the checkpoint -------------------------------------------------------------------------------------------
HISTORY_SECONDS_PER_MINUTE = 45    # the morning history load runs in slices of at most 45 s a minute
GAP_TOLERANCE_MINUTES = 1          # a top-5 stock whose feed missed more minutes is re-read from the history API
REFETCH_LIMIT = 30                 # ... at most this many history calls at the checkpoint

# --- replay (REPLAY_DAYS) -----------------------------------------------------------------------------------------------
REPLAY_SLIPPAGE_PCT = 0.02         # per side, % of the price

# --- API & infrastructure -----------------------------------------------------------------------------------------------
HTTP_TIMEOUT_SECONDS = 20
ORDER_RATE_PER_SEC = 8             # Dhan: 10/s for the account (shared by all strategies)
DATA_RATE_PER_SEC = 2              # history calls per second (Dhan: 5/s for the account)
NON_TRADING_RATE_PER_SEC = 10
QUOTE_MIN_INTERVAL_SECONDS = 1.05
OPTION_CHAIN_MIN_INTERVAL_SECONDS = 3.1
WS_STALE_SECONDS = 20
LOOP_SLEEP_SECONDS = 0.25
EVAL_DELAY_SECONDS = 2.0           # a minute is handled this long after it closes
API_REFRESH_DELAY_SECONDS = 30
API_REFRESH_SECONDS = 15
API_BAR_WAIT_SECONDS = 80
CHECK_DHAN_KILL_SWITCH = True
KILL_SWITCH_REFRESH_LEAD_SECONDS = 15

# --- Dhan Cloud variables (filled in when the run starts; never hardcode secrets) ---------------------------------------
CLIENT_ID = "{{CLIENT_ID}}"
ACCESS_TOKEN = "{{ACCESS_TOKEN}}"
TRADING_ENABLED_VAR = "{{TRADING_ENABLED}}"     # Global Variable: "true" / "false"
KILL_SWITCH_URL_VAR = "{{KILL_SWITCH_URL}}"     # optional live kill switch (see README)
DRY_RUN_VAR = "{{DRY_RUN}}"                     # Global Variable: "true" forces paper trading
# ============================ END OF CONFIG ==================================
_CONFIG = {    # every CONFIG setting above, by name (tests check this list is complete)
    "DRY_RUN": DRY_RUN, "TAG_PREFIX": TAG_PREFIX, "STRATEGY_NAME": STRATEGY_NAME, "REPLAY_DAYS": REPLAY_DAYS,
    "UNIVERSE": UNIVERSE, "UNIVERSE_URLS": UNIVERSE_URLS, "UNIVERSE_FALLBACK": UNIVERSE_FALLBACK,
    "UNIVERSE_SYMBOLS": UNIVERSE_SYMBOLS, "EXCLUDE_SYMBOLS": EXCLUDE_SYMBOLS,
    "INSTRUMENT_MASTER_URL": INSTRUMENT_MASTER_URL, "SESSION_START": SESSION_START, "SESSION_END": SESSION_END,
    "CHECKPOINT_TIME": CHECKPOINT_TIME, "LATEST_SELECTION_TIME": LATEST_SELECTION_TIME,
    "SQUARE_OFF_TIME": SQUARE_OFF_TIME, "EOD_SUMMARY_TIME": EOD_SUMMARY_TIME,
    "NO_DATA_CLOSED_AFTER": NO_DATA_CLOSED_AFTER, "HOLIDAYS": HOLIDAYS,
    "HISTORY_CALENDAR_DAYS": HISTORY_CALENDAR_DAYS, "MIN_HISTORY_BARS": MIN_HISTORY_BARS,
    "MIN_TODAY_BAR_SHARE": MIN_TODAY_BAR_SHARE, "COMPONENTS": COMPONENTS, "TOP_N": TOP_N,
    "MIN_TURNOVER": MIN_TURNOVER, "ALIGN": ALIGN, "MAX_VWAP_ATR": MAX_VWAP_ATR, "PICK_RULE": PICK_RULE,
    "MARKET_FILTER": MARKET_FILTER, "TRADE_SIDES": TRADE_SIDES, "FALLBACK_PICKS": FALLBACK_PICKS,
    "STOP_ATR": STOP_ATR, "TARGET_R": TARGET_R, "RISK_PER_TRADE": RISK_PER_TRADE,
    "MAX_EXPOSURE_PER_STOCK": MAX_EXPOSURE_PER_STOCK, "ADOPT_STOP_PCT": ADOPT_STOP_PCT,
    "MAX_OPEN_POSITIONS": MAX_OPEN_POSITIONS, "MAX_ENTRIES_PER_DAY": MAX_ENTRIES_PER_DAY,
    "COOLDOWN_MINUTES": COOLDOWN_MINUTES, "DAILY_LOSS_CAP": DAILY_LOSS_CAP, "MAX_SPREAD_PCT": MAX_SPREAD_PCT,
    "CHECK_MARGIN": CHECK_MARGIN, "KILL_SWITCH_EXITS": KILL_SWITCH_EXITS,
    "ENTRY_FILL_TIMEOUT_SECONDS": ENTRY_FILL_TIMEOUT_SECONDS, "SL_LIMIT_BUFFER_PCT": SL_LIMIT_BUFFER_PCT,
    "SL_LIMIT_BUFFER_MIN_TICKS": SL_LIMIT_BUFFER_MIN_TICKS, "STOP_POLL_SECONDS": STOP_POLL_SECONDS,
    "POSITION_RECONCILE_SECONDS": POSITION_RECONCILE_SECONDS,
    "STOP_TRIGGER_GRACE_SECONDS": STOP_TRIGGER_GRACE_SECONDS, "EXIT_CHASE_SECONDS": EXIT_CHASE_SECONDS,
    "EXIT_MAX_ATTEMPTS": EXIT_MAX_ATTEMPTS, "HISTORY_SECONDS_PER_MINUTE": HISTORY_SECONDS_PER_MINUTE,
    "GAP_TOLERANCE_MINUTES": GAP_TOLERANCE_MINUTES, "REFETCH_LIMIT": REFETCH_LIMIT,
    "REPLAY_SLIPPAGE_PCT": REPLAY_SLIPPAGE_PCT, "HTTP_TIMEOUT_SECONDS": HTTP_TIMEOUT_SECONDS,
    "ORDER_RATE_PER_SEC": ORDER_RATE_PER_SEC, "DATA_RATE_PER_SEC": DATA_RATE_PER_SEC,
    "NON_TRADING_RATE_PER_SEC": NON_TRADING_RATE_PER_SEC, "QUOTE_MIN_INTERVAL_SECONDS": QUOTE_MIN_INTERVAL_SECONDS,
    "OPTION_CHAIN_MIN_INTERVAL_SECONDS": OPTION_CHAIN_MIN_INTERVAL_SECONDS, "WS_STALE_SECONDS": WS_STALE_SECONDS,
    "LOOP_SLEEP_SECONDS": LOOP_SLEEP_SECONDS, "EVAL_DELAY_SECONDS": EVAL_DELAY_SECONDS,
    "API_REFRESH_DELAY_SECONDS": API_REFRESH_DELAY_SECONDS, "API_REFRESH_SECONDS": API_REFRESH_SECONDS,
    "API_BAR_WAIT_SECONDS": API_BAR_WAIT_SECONDS, "CHECK_DHAN_KILL_SWITCH": CHECK_DHAN_KILL_SWITCH,
    "KILL_SWITCH_REFRESH_LEAD_SECONDS": KILL_SWITCH_REFRESH_LEAD_SECONDS, "CLIENT_ID": CLIENT_ID,
    "ACCESS_TOKEN": ACCESS_TOKEN, "TRADING_ENABLED_VAR": TRADING_ENABLED_VAR,
    "KILL_SWITCH_URL_VAR": KILL_SWITCH_URL_VAR, "DRY_RUN_VAR": DRY_RUN_VAR,
}

import csv
import io
import logging
import math
import time
from datetime import timedelta

import numpy as np
import requests

from data import day_int, fetch_bars, int_day, ist_from_epoch, minute_of, mhhmm, to_minute
from feed import REQ_QUOTE, LiveState
from rules import (STOCK_FEATS, StockState, day_groups, market_side, stock_candidates, stock_pick,
                   stock_pick_order, stock_size, stock_trade, summarize, summary_line, tick_round)
from runtime import Runtime, fmt, run_strategy

log = logging.getLogger("ofs.stocks")
OR_MINUTES = 15


class Stock:
    """One stock of the universe: its contract, the history its features need and today's history-API bars."""

    __slots__ = ("symbol", "contract", "state", "today", "api_ts", "loaded", "error", "row", "gaps", "refetched")

    def __init__(self, symbol, contract, cp, min_bars):
        self.symbol, self.contract = symbol, contract
        self.state = StockState(cp, min_bars)
        self.today = {}                # minute -> (o, h, l, c, v) of today's session from the history API
        self.api_ts = 0.0              # when the history API was read (its closed bars cover the day until then)
        self.loaded = False
        self.error = ""
        self.row = None                # features at the checkpoint
        self.gaps = 0                  # minutes after the history read the live feed may have missed
        self.refetched = False


class StockSelector(Runtime):
    def __init__(self, cfg):
        super().__init__(cfg, "NSE_EQ_INTRADAY")
        c = cfg
        self.cp = to_minute(c.CHECKPOINT_TIME)
        self.latest = to_minute(c.LATEST_SELECTION_TIME)
        if not self.session_start + 30 <= self.cp <= self.latest < self.squareoff:
            raise ValueError("need SESSION_START + 30 min <= CHECKPOINT_TIME <= LATEST_SELECTION_TIME < "
                             "SQUARE_OFF_TIME")
        # the feed keeps every 1-minute bar of the morning (the features need the whole session so far)
        self.live = LiveState(self.clock, keep_minutes=max(90, self.cp - self.session_start + 45))
        self.components = [str(x) for x in c.COMPONENTS]
        bad = [x for x in self.components if x not in STOCK_FEATS]
        if bad or not self.components:
            raise ValueError("COMPONENTS must be names from %s (got %r)" % (STOCK_FEATS, c.COMPONENTS))
        self.market_mode = str(c.MARKET_FILTER).lower()
        market_side([], self.market_mode)            # raises for an unknown mode
        self.pick_rule = str(c.PICK_RULE).lower()
        stock_pick_order([], [], self.pick_rule)     # raises for an unknown rule
        self.sides = [str(x).upper() for x in c.TRADE_SIDES]
        if not self.sides or any(s not in ("LONG", "SHORT") for s in self.sides):
            raise ValueError("TRADE_SIDES must be LONG and / or SHORT (got %r)" % c.TRADE_SIDES)
        self.stocks = []
        self.by_sid = {}
        self.universe_source = ""
        self.load_pos = 0
        self.history_done = False
        self.history_t0 = 0.0
        self.selected = False
        self.report = []               # end-of-day report lines about the selection
        self.counts = {"failed": 0, "refetched": 0, "picks_tried": 0}
        self.released = False

    # ------------------------------------------------------------------ setup
    def banner(self):
        c = self.cfg
        return ["Universe: %s; checkpoint %s (selection until %s); %d calendar days of 1-minute history a stock"
                % (c.UNIVERSE, c.CHECKPOINT_TIME, c.LATEST_SELECTION_TIME, int(c.HISTORY_CALENDAR_DAYS)),
                "Selection: score = mean cross-sectional z of %s; top %d a side, turnover >= Rs %.0f cr%s; pick: %s; "
                "market filter: %s; sides %s" % (
                    ", ".join(self.components), int(c.TOP_N), float(c.MIN_TURNOVER) / 1e7,
                    ", aligned (VWAP, CVD, since open)" if c.ALIGN else "", self.pick_rule, self.market_mode,
                    "/".join(self.sides)),
                "Trade: stop %.2f x daily ATR(14) (exchange order), %s, square-off %s; risk Rs %.0f a trade, at most "
                "Rs %.0f in a stock" % (float(c.STOP_ATR), "target %gR" % float(c.TARGET_R)
                                        if float(c.TARGET_R) > 0 else "no target", c.SQUARE_OFF_TIME,
                                        float(c.RISK_PER_TRADE), float(c.MAX_EXPOSURE_PER_STOCK))]

    def master_keep(self, df):
        nse = df["EXCH_ID"] == "NSE"
        eq = (df["SEGMENT"] == "E") & (df["INSTRUMENT"] == "EQUITY")
        fut = df["INSTRUMENT"] == "FUTSTK"
        return nse & (eq | fut)

    @staticmethod
    def download_list(urls):
        """Symbols of the NIFTY 500 list (the index provider's CSV), or [] when no URL answers."""
        for url in urls or []:
            host = str(url).split("/")[2] if "//" in str(url) else str(url)
            try:
                r = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0", "Accept": "text/csv,*/*"})
                if r.status_code != 200:
                    log.warning("NIFTY 500 list from %s: HTTP %s", host, r.status_code)
                    continue
                syms = []
                for row in csv.DictReader(io.StringIO(r.text)):
                    norm = {str(k or "").strip().lstrip("﻿").lower(): v for k, v in row.items()}
                    s = str(norm.get("symbol") or "").strip().upper()
                    if s:
                        syms.append(s)
                if len(syms) >= 400:
                    return syms, "NIFTY 500 list from %s" % host
                log.warning("NIFTY 500 list from %s has only %d symbols: not used", host, len(syms))
            except (requests.RequestException, csv.Error, ValueError, UnicodeError) as e:
                log.warning("NIFTY 500 list from %s failed: %s", host, type(e).__name__)
        return [], ""

    def universe_symbols(self):
        c = self.cfg
        mode = str(c.UNIVERSE).upper()
        if mode == "LIST":
            syms, src = list(c.UNIVERSE_SYMBOLS or []), "UNIVERSE_SYMBOLS"
        elif mode == "FNO":
            syms, src = self.master.fno_stocks(), "stocks with futures (instrument master)"
        elif mode == "NIFTY500":
            syms, src = self.download_list(c.UNIVERSE_URLS)
            if not syms:
                if str(c.UNIVERSE_FALLBACK).upper() == "LIST" and c.UNIVERSE_SYMBOLS:
                    syms, src = list(c.UNIVERSE_SYMBOLS), "UNIVERSE_SYMBOLS (NIFTY 500 list unavailable)"
                else:
                    syms, src = self.master.fno_stocks(), "stocks with futures (NIFTY 500 list unavailable)"
                log.warning("NIFTY 500 list unavailable: using %s", src)
        else:
            raise ValueError("UNIVERSE must be NIFTY500, FNO or LIST (got %r)" % c.UNIVERSE)
        excl = {str(s).strip().upper() for s in (c.EXCLUDE_SYMBOLS or [])}
        return sorted({str(s).strip().upper() for s in syms if str(s).strip()} - excl), src

    def setup_instruments(self):
        c = self.cfg
        syms, self.universe_source = self.universe_symbols()
        missing = []
        for s in syms:
            con = self.master.equity(s)
            if con is None:
                missing.append(s)
                continue
            st = Stock(s, con, self.cp, int(c.MIN_HISTORY_BARS))
            self.stocks.append(st)
            self.by_sid[con.security_id] = st
            self.live.register(con.security_id, con.segment, bars=True)
        log.info("Universe: %d stocks from %s%s", len(self.stocks), self.universe_source,
                 " (%d not in the instrument master: %s)" % (len(missing), ", ".join(missing[:10]) +
                                                             (" ..." if len(missing) > 10 else ""))
                 if missing else "")
        if not self.stocks:
            log.critical("No stock to trade: check UNIVERSE")
            return False
        if len(missing) > len(syms) // 4:
            # a top 5 out of a fraction of the list is not the strategy that was tested: better no trade
            log.critical("Only %d of %d listed stocks found in the instrument master: the selection would not be "
                         "the tested one. Stopping (please send this log).", len(self.stocks), len(syms))
            return False
        return True

    def subscriptions(self):
        return [(st.contract.segment, st.contract.security_id, REQ_QUOTE) for st in self.stocks]

    def warmup(self):
        n = len(self.stocks)
        log.info("1-minute history of %d stocks is read in the background (about %.0f min at %g calls/s); the "
                 "selection runs at %s", n, n / max(0.1, float(self.cfg.DATA_RATE_PER_SEC)) / 60.0,
                 float(self.cfg.DATA_RATE_PER_SEC), self.cfg.CHECKPOINT_TIME)
        return True

    # ---------------------------------------------------------------- history
    def load_stock(self, st, from_day, now_ts):
        bars, res = fetch_bars(self.broker, st.contract, from_day, self.today, now_ts)
        st.api_ts = now_ts
        if not bars and res is not None and not res.ok:
            st.error = res.short()
            self.counts["failed"] += 1
            return
        td = day_int(self.today)
        st.today = {}
        for d, m, o, h, l, cl, v in day_groups(bars, self.session_start, self.session_end):
            if d == td:
                st.today = {int(m[i]): (float(o[i]), float(h[i]), float(l[i]), float(cl[i]), float(v[i]))
                            for i in range(len(m))}
            elif d < td:
                st.state.add_day(m, o, h, l, cl, v)
        st.loaded = True

    def load_history(self, until_ts):
        """Read stocks' history until until_ts (slices, so positions are still managed between them)."""
        c = self.cfg
        if self.history_done:
            return
        if not self.history_t0:
            self.history_t0 = self.clock.ts()
        from_day = self.today - timedelta(days=int(c.HISTORY_CALENDAR_DAYS))
        while self.load_pos < len(self.stocks) and self.clock.ts() < until_ts and not self.stop_flag:
            st = self.stocks[self.load_pos]
            self.load_pos += 1
            self.load_stock(st, from_day, self.clock.ts())
            if self.load_pos % 50 == 0:
                log.info("History: %d of %d stocks read (%d failed)", self.load_pos, len(self.stocks),
                         self.counts["failed"])
        if self.load_pos >= len(self.stocks):
            self.history_done = True
            ready = sum(1 for st in self.stocks if st.loaded and st.state.atr() is not None
                        and st.state.sigma() is not None and st.state.prev_close is not None)
            log.info("History read: %d stocks, %d with enough history for the features, %d failed, %.0f s",
                     len(self.stocks), ready, self.counts["failed"], self.clock.ts() - self.history_t0)
            if self.counts["failed"]:
                bad = [st.symbol for st in self.stocks if st.error][:10]
                log.warning("History failed for %d stocks, e.g. %s", self.counts["failed"], ", ".join(bad))

    def refetch_today(self, st):
        now_ts = self.clock.ts()
        bars, res = fetch_bars(self.broker, st.contract, self.today, self.today, now_ts)
        st.refetched = True
        self.counts["refetched"] += 1
        if not bars and res is not None and not res.ok:
            log.warning("%s: today's bars not re-read (%s)", st.symbol, res.short())
            return
        td = day_int(self.today)
        st.today = {}
        for d, m, o, h, l, cl, v in day_groups(bars, self.session_start, self.session_end):
            if d == td:
                st.today = {int(m[i]): (float(o[i]), float(h[i]), float(l[i]), float(cl[i]), float(v[i]))
                            for i in range(len(m))}
        st.api_ts = now_ts

    # ------------------------------------------------------------ features
    def today_arrays(self, st, end_minute):
        """Today's 1-minute bars of a stock that end by end_minute: the history API's bars up to when it was
        read, the live feed's after that. Returns ((minute, o, h, l, c, v) numpy arrays or None, gaps) where gaps
        counts minutes after the history read that the feed did not cover (outage, no packets)."""
        bars = {m: b for m, b in st.today.items() if m < end_minute}
        m_api = int((st.api_ts - self.epoch_at(0)) // 60) if st.api_ts else 0
        sid = st.contract.security_id
        gaps = 0
        for m in range(max(self.session_start, m_api), end_minute):
            t0 = self.epoch_at(m)
            fb = self.live.complete_bar(sid, t0)
            if fb is not None and fb[4] > 0:
                bars[m] = (fb[0], fb[1], fb[2], fb[3], fb[4])
            elif m not in bars and not self.live.covered(sid, t0):
                gaps += 1
        if not bars:
            return None, gaps
        ms = sorted(bars)
        a = np.array([bars[m] for m in ms], dtype=float)
        return (np.array(ms, dtype=int), a[:, 0], a[:, 1], a[:, 2], a[:, 3], a[:, 4]), gaps

    def compute_row(self, st):
        st.row, st.gaps = None, 0
        if not st.loaded:
            return
        arr, st.gaps = self.today_arrays(st, self.cp)
        if arr is None:
            return
        m = arr[0]
        if len(m) < float(self.cfg.MIN_TODAY_BAR_SHARE) * (self.cp - self.session_start):
            return
        row = st.state.features(arr[0], arr[1], arr[2], arr[3], arr[4], arr[5], float("nan"), self.session_start,
                                OR_MINUTES)
        if row is not None:
            row["bars"] = len(m)
        st.row = row

    def candidates(self, rows):
        c = self.cfg
        return stock_candidates(rows, self.components, int(c.TOP_N), float(c.MIN_TURNOVER), bool(c.ALIGN), 0.0,
                                float(c.MAX_VWAP_ATR))

    @staticmethod
    def describe(st, score):
        r = st.row
        return ("%s %+.2f (vwap %+.2f ATR, cvd %+.3f, open %+.2f%%, slope %+.2f, rvol %s, Rs %.0f cr, close %.2f)"
                % (st.symbol, score, r["vwap_atr"], r["cvd_share"], 100 * r["ret_open"], r["slope30"],
                   fmt(r["rvol"]), r["turnover"] / 1e7, r["close"]))

    # ------------------------------------------------------------ selection
    def select_and_enter(self):
        c = self.cfg
        t0 = self.clock.ts()
        for st in self.stocks:
            self.compute_row(st)
        rows = [st.row for st in self.stocks]
        budget = int(c.REFETCH_LIMIT)
        bull, bear, _ = self.candidates(rows)
        for _round in range(3):
            need = [i for _, i in bull + bear if self.stocks[i].gaps > int(c.GAP_TOLERANCE_MINUTES)
                    and not self.stocks[i].refetched]
            if not need or budget <= 0:
                break
            log.info("Re-reading today's bars of %d top-%d stocks the feed did not fully cover: %s", len(need),
                     int(c.TOP_N), ", ".join(self.stocks[i].symbol for i in need[:budget]))
            for i in need[:budget]:
                self.refetch_today(self.stocks[i])
                self.compute_row(self.stocks[i])
                rows[i] = self.stocks[i].row
                budget -= 1
            bull, bear, _ = self.candidates(rows)
        allowed, breadth = market_side(rows, self.market_mode)
        n_rows = sum(1 for r in rows if r is not None)
        n_liquid = sum(1 for r in rows if r is not None and r["turnover"] >= float(c.MIN_TURNOVER))
        head = ("SELECTION at %s (bars to %s): %d stocks, %d with features, %d with turnover >= Rs %.0f cr | "
                "breadth (median move since open) %+.2f%% -> %s | %.1f s"
                % (ist_from_epoch(self.clock.ts()).strftime("%H:%M:%S"), mhhmm(self.cp), len(self.stocks), n_rows,
                   n_liquid, float(c.MIN_TURNOVER) / 1e7, 100 * breadth if math.isfinite(breadth) else float("nan"),
                   {None: "both sides", "LONG": "LONG side only", "SHORT": "SHORT side only",
                    "NONE": "no side (flat market)"}[allowed], self.clock.ts() - t0))
        log.info(head)
        self.report.append(head)
        for name, lst in (("BULLISH", bull), ("BEARISH", bear)):
            line = "%s TOP %d: %s" % (name, int(c.TOP_N), " | ".join(
                "%d) %s" % (k + 1, self.describe(self.stocks[i], s)) for k, (s, i) in enumerate(lst)) or "none")
            log.info(line)
            self.report.append(line)
        order = sorted(self.sides, key=lambda s: -(bull[0][0] if s == "LONG" and bull else
                                                   bear[0][0] if s == "SHORT" and bear else 0.0))
        for side in order:
            lst = bull if side == "LONG" else bear
            pick = stock_pick(rows, lst, self.pick_rule)
            if pick is None:
                line = "PICK %s: none (empty top %d)" % (side, int(c.TOP_N))
            else:
                line = "PICK %s: %s (%s)" % (side, self.stocks[pick].symbol, self.pick_rule)
                if allowed is not None and side != allowed:
                    line += " - not traded: market filter (breadth %+.2f%%)" % (100 * breadth)
            log.info(line)
            self.report.append(line)
            if pick is None or (allowed is not None and side != allowed):
                continue
            self.enter_side(side, lst, rows)

    def enter_side(self, side, lst, rows):
        c = self.cfg
        tried = 0
        for i in stock_pick_order(rows, lst, self.pick_rule):
            if tried > int(c.FALLBACK_PICKS):
                break
            block = self.entry_gate(self.clock.ts())
            if block:
                log.info("NO ENTRY %s: %s", side, block)
                self.report.append("NO ENTRY %s: %s" % (side, block))
                return None
            tried += 1
            self.counts["picks_tried"] += 1
            pos = self.enter_stock(self.stocks[i], side)
            if pos is not None:
                return pos
            if tried <= int(c.FALLBACK_PICKS):
                log.info("%s pick %s not entered: trying the next of the top %d", side, self.stocks[i].symbol,
                         int(c.TOP_N))
        return None

    def enter_stock(self, st, side):
        c = self.cfg
        atr = st.state.atr()
        tick = st.contract.tick_size or 0.05
        q = self.live.quote(st.contract.security_id)
        ref = q[0] if q is not None and q[0] and q[3] <= 30 else st.row["close"]
        qty, _ = stock_size(ref, side, atr, float(c.STOP_ATR), float(c.RISK_PER_TRADE),
                            float(c.MAX_EXPOSURE_PER_STOCK), tick)
        if qty < 1:
            log.info("NO ENTRY %s %s: not one share fits (ATR %.2f, price %.2f)", side, st.symbol, atr, ref)
            return None

        def plan(fill):
            _, stop = stock_size(fill, side, atr, float(c.STOP_ATR), float(c.RISK_PER_TRADE),
                                 float(c.MAX_EXPOSURE_PER_STOCK), tick)
            if stop is None:
                return None, None, "no stop distance"
            target = None
            if float(c.TARGET_R) > 0:
                d = float(c.TARGET_R) * abs(fill - stop)
                target = tick_round(fill + d if side == "LONG" else fill - d, tick, "nearest")
            return stop, target, "stop %.2f = %.2f x ATR %.2f%s; Rs %.0f at risk" % (
                stop, float(c.STOP_ATR), atr, ", target %.2f" % target if target else "",
                abs(fill - stop) * qty)

        why = "%s pick %s" % (side, self.describe(st, 0.0).split(" ", 2)[2])
        return self.open_position(st.symbol, st.contract, "BUY" if side == "LONG" else "SELL", qty, qty, plan, why,
                                  {"note": "%s pick" % side})

    def release_universe(self):
        """After the selection: stop streaming the stocks that are not held."""
        if self.released or self.feed is None:
            return
        self.released = True
        held = {p.contract.security_id for p in self.positions.values()}
        n = 0
        for st in self.stocks:
            if st.contract.security_id not in held:
                self.feed.unsubscribe(st.contract.segment, st.contract.security_id)
                n += 1
        log.info("Stopped streaming %d stocks that are not held", n)

    # --------------------------------------------------------------- minutes
    def on_minute(self, b):
        c = self.cfg
        m = minute_of(ist_from_epoch(b))
        if not self.history_done and not self.selected:
            slice_s = float(c.HISTORY_SECONDS_PER_MINUTE) if not self.positions else 10.0
            self.load_history(b + slice_s)
        if self.selected:
            if not self.positions and not self.stop_flag:
                log.info("Nothing more to do today (no open position): stopping early to save credits")
                self.stop_flag = True
            return
        if self.risk.entries > 0:
            self.selected = True
            self.report.append("Selection skipped: today's entries were already made before a restart")
            log.info(self.report[-1])
            return
        if m < self.cp:
            return
        if m > self.latest:
            self.selected = True
            self.report.append("No selection today: %s passed before the data was ready (history %d/%d read)"
                               % (c.LATEST_SELECTION_TIME, self.load_pos, len(self.stocks)))
            log.warning(self.report[-1])
            return
        if not self.history_done:
            log.info("Checkpoint %s reached; history still loading (%d/%d)", c.CHECKPOINT_TIME, self.load_pos,
                     len(self.stocks))
            return
        self.selected = True
        if m > self.cp:
            log.warning("Selection runs late at %s (features still use the bars to %s)", mhhmm(m), mhhmm(self.cp))
        self.select_and_enter()
        self.release_universe()

    # -------------------------------------------------------------- exits
    def exit_reason(self, pos, ts, ltp):
        if pos.target and ltp:
            if (pos.long and ltp >= pos.target) or (not pos.long and ltp <= pos.target):
                return "target %.2f" % pos.target
        return ""

    def adopt_plan(self, pos):
        c = self.cfg
        st = self.by_sid.get(pos.contract.security_id)
        atr = st.state.atr() if st is not None else None
        side = "LONG" if pos.long else "SHORT"
        tick = pos.contract.tick_size or 0.05
        if not pos.entry_price:
            return None, None
        if atr is None:
            d = pos.entry_price * float(c.ADOPT_STOP_PCT) / 100.0
            return tick_round(pos.entry_price - d if pos.long else pos.entry_price + d, tick,
                              "up" if pos.long else "down"), None
        _, stop = stock_size(pos.entry_price, side, atr, float(c.STOP_ATR), float(c.RISK_PER_TRADE),
                             float(c.MAX_EXPOSURE_PER_STOCK), tick)
        return stop, None

    def adopt_key(self, contract):
        return contract.symbol

    def health_extra(self):
        live = sum(1 for st in self.stocks if self.live.first_packet(st.contract.security_id))
        return "| history %d/%d | streaming data seen for %d stocks | selection %s" % (
            self.load_pos, len(self.stocks), live, "done" if self.selected else "pending")

    def eod_extra(self):
        out = list(self.report) or ["No selection today"]
        out.append("Universe %d stocks (%s); history failed %d; re-read at the checkpoint %d; picks tried %d"
                   % (len(self.stocks), self.universe_source, self.counts["failed"], self.counts["refetched"],
                      self.counts["picks_tried"]))
        return out

    # ---------------------------------------------------------------- replay
    def replay(self, days):
        """Two passes over Dhan's 1-minute history: features of every stock at the checkpoint of every session,
        then the selection of each session and the trade of its pick(s), re-reading the pick's session."""
        c = self.cfg
        n = max(1, min(int(days), 60))
        if not self.setup_instruments():
            return
        end = self.today if (self.cal.is_trading_day(self.today) and self.minute_now() >= self.session_end) \
            else self.cal.prev_trading_day(self.today)
        rdays = [end]
        while len(rdays) < n:
            rdays.append(self.cal.prev_trading_day(rdays[-1]))
        rdays.reverse()
        first = rdays[0] - timedelta(days=int(c.HISTORY_CALENDAR_DAYS))
        rset = {day_int(d) for d in rdays}
        need_bars = float(c.MIN_TODAY_BAR_SHARE) * (self.cp - self.session_start)
        log.info("REPLAY %d sessions %s..%s of %d stocks (%s): about %d history calls; universe = today's list "
                 "(survivorship bias)", n, rdays[0], rdays[-1], len(self.stocks), self.universe_source,
                 len(self.stocks) * (1 + (rdays[-1] - first).days // 86))
        feats = {}
        t0 = time.time()
        failed = 0
        now_ts = self.clock.ts()
        for k, st in enumerate(self.stocks):
            if self.stop_flag:
                return
            bars, res = fetch_bars(self.broker, st.contract, first, end, now_ts)
            if not bars:
                failed += 1
                continue
            state = StockState(self.cp, int(c.MIN_HISTORY_BARS))
            for d, m, o, h, l, cl, v in day_groups(bars, self.session_start, self.session_end):
                if d in rset:
                    sel = m + 1 <= self.cp
                    if sel.sum() >= need_bars:
                        row = state.features(m[sel], o[sel], h[sel], l[sel], cl[sel], v[sel], float("nan"),
                                             self.session_start, OR_MINUTES)
                        if row is not None:
                            feats.setdefault(d, [None] * len(self.stocks))[k] = row
                state.add_day(m, o, h, l, cl, v)
            if (k + 1) % 25 == 0:
                log.info("REPLAY features: %d of %d stocks (%.0f s)", k + 1, len(self.stocks), time.time() - t0)
        log.info("REPLAY features done: %d sessions with data, %d stocks without history", len(feats), failed)
        variants = [("as configured", self.market_mode, self.sides)]
        if self.market_mode != "off":
            variants.append(("MARKET_FILTER off (both picks)", "off", ["LONG", "SHORT"]))
        trades = {name: [] for name, _, _ in variants}
        cache = {}
        slip = float(c.REPLAY_SLIPPAGE_PCT) / 100.0
        for d in sorted(feats):
            rows = feats[d]
            bull, bear, _ = stock_candidates(rows, self.components, int(c.TOP_N), float(c.MIN_TURNOVER),
                                             bool(c.ALIGN), 0.0, float(c.MAX_VWAP_ATR))
            _, breadth = market_side(rows, "off")
            log.info("REPLAY DAY %s breadth %+.2f%% | bull: %s | bear: %s", int_day(d), 100 * breadth,
                     ", ".join("%s %+.2f" % (self.stocks[i].symbol, s) for s, i in bull) or "-",
                     ", ".join("%s %+.2f" % (self.stocks[i].symbol, s) for s, i in bear) or "-")
            for name, mode, sides in variants:
                allowed, _ = market_side(rows, mode)
                for side in sides:
                    if allowed is not None and side != allowed:
                        continue
                    i = stock_pick(rows, bull if side == "LONG" else bear, self.pick_rule)
                    if i is None:
                        continue
                    st = self.stocks[i]
                    key = (st.contract.security_id, d)
                    if key not in cache:
                        b2, _ = fetch_bars(self.broker, st.contract, int_day(d), int_day(d), now_ts)
                        g = day_groups(b2, self.session_start, self.session_end)
                        cache[key] = g[0] if g else None
                    day_bars = cache[key]
                    if day_bars is None:
                        continue
                    _, m, o, h, l, cl, _v = day_bars
                    t = stock_trade(m, o, h, l, cl, self.cp, side, rows[i]["atr_pct"] * rows[i]["close"],
                                    float(c.STOP_ATR), float(c.RISK_PER_TRADE), float(c.MAX_EXPOSURE_PER_STOCK), slip,
                                    self.squareoff, self.charges, float(c.TARGET_R), st.contract.tick_size or 0.05)
                    if t is None:
                        continue
                    t["day"], t["stock"] = d, st.symbol
                    trades[name].append(t)
                    log.info("REPLAY TRADE [%s] %s %s %s qty %d in %s @ %.2f stop %.2f out %s @ %.2f (%s) gross %+.0f "
                             "charges %.0f net %+.0f (%+.2fR)", name, int_day(d), side, st.symbol, t["qty"],
                             mhhmm(t["entry_min"]), t["entry"], t["stop"], mhhmm(t["exit_min"]), t["exit"],
                             t["reason"], t["gross"], t["charges"], t["net"], t["r"])
        for name, _, _ in variants:
            log.info("REPLAY RESULT [%s]: %s", name, summary_line(summarize(trades[name])))
            if trades[name]:
                for side in ("LONG", "SHORT"):
                    a = [t for t in trades[name] if t["side"] == side]
                    if a:
                        log.info("   %s: %s", side, summary_line(summarize(a)))
        log.info("REPLAY note: slippage %.3f%% a side, NSE intraday equity charges; stop fills at the stop price "
                 "(a gap through it at the open price); %d history calls", 100 * slip,
                 self.broker.calls.get("data", 0) if isinstance(self.broker.calls, dict) else -1)


def run(overrides=None):
    return run_strategy(StockSelector, _CONFIG, overrides)


if __name__ == "__main__":
    run()
