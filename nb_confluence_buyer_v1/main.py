# =============================================================================
# NB Confluence Buyer v1  -  Dhan Cloud strategy (Python 3.11, DhanHQ v2, dhanhq SDK)
#
# Buys 1 lot of the ATM CE (bullish) or ATM PE (bearish) on NIFTY / BANKNIFTY when
# the chosen signals (SIGNALS below) agree on the same closed 5-minute candle:
#   S1 futures OI buildup  S2 index close vs EMA9  S3 futures order flow  S4 Kronos AI
#   S5 VPIN flow toxicity (futures volume, buy/sell split per 1-minute bar)
# Optional scalp exits (SCALP_MODE): futures target / stop / time stop sized in ATR.
# Never sells options short. See README.md for setup, schedule and assumptions.
# =============================================================================

# ============================== CONFIG (edit here) ===========================
# Flat assignments only (safe to edit in the Dhan Cloud browser editor).

# --- run mode -----------------------------------------------------------------
DRY_RUN = False                    # True: log simulated fills, never send orders
TAG_PREFIX = "NBCB1"               # correlationId prefix of every order we place

# --- strategy variant -------------------------------------------------------------
STRATEGY_NAME = "NB Confluence Buyer v1"
SIGNALS = ["S1", "S2", "S3", "S4"]  # entry signals that must agree on the same candle:
                                    #   S1 futures OI, S2 index vs EMA9, S3 order flow, S4 Kronos,
                                    #   S5 VPIN. With S4 alone, Kronos picks the direction by itself.
EMA_EXIT_MODE = "close"            # exit when index closes against EMA9: close | cross | off

# --- instruments ----------------------------------------------------------------
UNDERLYINGS = ["NIFTY", "BANKNIFTY"]   # SYMBOL_NAME in Dhan's instrument master
TIE_BREAK_ORDER = ["NIFTY", "BANKNIFTY"]  # equal Kronos agreement -> first wins
LOTS = 1
OPTION_STRIKE_OFFSET = 0           # 0 = ATM; 1 = one strike in the money (CE: next lower strike, PE: next higher)
OPTION_MIN_DAYS_TO_EXPIRY = 1      # nearest expiry at least this many calendar days away (1: never the one
                                   #   expiring today)
FUT_ROLL_ON_EXPIRY_DAY = True      # on the monthly expiry day use next month's future
INSTRUMENT_MASTER_URL = "https://images.dhan.co/api-data/api-scrip-master-detailed.csv"

# --- session & timing (IST) -----------------------------------------------------
SESSION_START = "09:15"
SESSION_END = "15:30"
ENTRY_START = "09:30"              # new entries allowed from (candle close time)
ENTRY_END = "14:30"                # ... until (inclusive)
ENTRY_PAUSE = ""                   # e.g. "11:30-13:15": no new entries from 11:30 until 13:15 (lunch lull)
SQUARE_OFF_TIME = "15:15"
EOD_SUMMARY_TIME = "15:20"         # print the EOD report, then stop if flat
EVAL_DELAY_SECONDS = 1.5           # evaluate this long after each 5-min boundary (< 5 s)
RECONCILE_DELAY_SECONDS = 40       # refresh candles from the history API after each close
HISTORY_DAYS = 12                  # calendar days of warm-up history (>= 400 candles needed)
HISTORY_DAYS_MAX = 30
NO_DATA_CLOSED_AFTER = "09:25"     # no futures ticks and no candles by then -> market closed
NSE_HOLIDAYS = [
    "2026-01-15", "2026-01-26", "2026-03-03", "2026-03-26", "2026-03-31", "2026-04-03",
    "2026-04-14", "2026-05-01", "2026-05-28", "2026-06-26", "2026-09-14", "2026-10-02",
    "2026-10-20", "2026-11-10", "2026-11-24", "2026-12-25",
]                                  # verify against NSE's circular; add 2027 when published

# --- S1: futures open interest ----------------------------------------------------
OI_EMA_PERIOD = 9
OI_CROSS_LOOKBACK = 3

# --- S2: index price ---------------------------------------------------------------
PRICE_EMA_PERIOD = 9
PRICE_CROSS_LOOKBACK = 3
WHIPSAW_WINDOW = 6
WHIPSAW_MAX_CROSSES = 2

# --- S3: futures order flow -----------------------------------------------------------
DELTA_MIN_FRACTION = 0.10          # |delta| >= 10% of candle volume
IMBALANCE_BULL = 1.2               # bid/ask depth ratio >= 1.2 bullish
IMBALANCE_BEAR = 0.83              # <= 0.83 bearish
DEPTH_SOURCE = "auto"              # auto (20-level if streaming, else 5-level) | 20 | 5 | totals
DEPTH_IMBALANCE_METHOD = "ratio_of_means"   # or "mean_of_ratios"
DEPTH_SAMPLE_SECONDS = 1.0
MIN_DEPTH_SAMPLES = 60             # of ~300 per candle
MAX_FEED_GAP_SECONDS = 20          # order flow invalid if the futures feed was silent longer
USE_20_LEVEL_DEPTH = True
DEPTH20_MAX_FAILURES = 3

# --- S4: Kronos ----------------------------------------------------------------------
KRONOS_ENGINE = "auto"             # auto (torch if installed, else numpy) | torch | numpy
KRONOS_WEIGHTS_DIR = "weights"     # ./weights first (local runs), Hugging Face second
KRONOS_MODEL_REPO = "NeoQuasar/Kronos-small"
KRONOS_MODEL_REVISION = "901c26c1332695a2a8f243eb2f37243a37bea320"
KRONOS_MODEL_SHA256 = "b082dfcbd8e8c142a725c8bbb99781802f38fec81210e13479effb32b3c3e020"
KRONOS_TOKENIZER_REPO = "NeoQuasar/Kronos-Tokenizer-base"
KRONOS_TOKENIZER_REVISION = "0e0117387f39004a9016484a186a908917e22426"
KRONOS_TOKENIZER_SHA256 = "59d85f6af76a2c3b8240ea06cb21db4213b4eeca053f246b23e29cf832fc6bee"
KRONOS_LOOKBACK = 400
KRONOS_PRED_LEN = 3
KRONOS_PATHS = 10
KRONOS_SAMPLE_COUNT = 1
KRONOS_T = 1.0
KRONOS_TOP_P = 0.9
KRONOS_TOP_K = 0
KRONOS_MAX_CONTEXT = 512
KRONOS_CLIP = 5
KRONOS_MIN_AGREE = 7               # of KRONOS_PATHS
KRONOS_MIN_MEDIAN_MOVE_PCT = 0.10
KRONOS_TIMEOUT_SECONDS = 60
KRONOS_ERROR_DISABLES_DAY = True
KRONOS_TORCH_THREADS = 1
KRONOS_SEED = None

# --- S5: VPIN (flow toxicity on the futures' 1-minute bars) ------------------------------
VPIN_BUCKETS_PER_DAY = 50          # a volume bucket is about 1/50 of a session's futures volume
VPIN_WINDOW_BUCKETS = 25           # VPIN = sum |buy - sell| / volume over the last 25 buckets (~half a day)
VPIN_ADV_DAYS = 5                  # sessions averaged for today's bucket size
VPIN_SIGMA_BARS = 375              # 1-minute price changes behind the buy/sell split (one session)
VPIN_HISTORY_DAYS = 14             # calendar days of 1-minute futures history loaded at start
VPIN_CDF_MIN = 0.80                # trade only when VPIN is in its top 20% of the last ...
VPIN_CDF_BUCKETS = 500             # ... 500 buckets (about 10 sessions)
VPIN_MIN_HISTORY_BUCKETS = 100     # the percentile needs at least this many past buckets
VPIN_FLOW_BUCKETS = 5              # direction = net buy-sell volume of the last 5 buckets ...
VPIN_FLOW_MIN = 0.15               # ... at least 15% of their volume (+ CE, - PE)
VPIN_EXIT_ON_FLOW_FLIP = True      # with S5: exit when that net flow turns this far against the position
VPIN_VWAP_FILTER = False           # True: S5 buys CE only above the futures VWAP and PE only below (with the trend)
VPIN_OI_CONFIRM = False            # True: S5 also needs the futures OI up over the last 15 minutes (new positions)
VPIN_MAX_VWAP_ATR = 0.0            # >0: skip S5 when the futures are already this many ATR past VWAP its way
VPIN_MAX_COST_ATR = 0.0            # >0: skip S5 when the round-trip cost is more than this many ATR (quiet market)
VPIN_REPLAY_DAYS = 0               # >0: do not trade; replay S5 (with these settings) over the last N sessions of
                                   #     Dhan's 1-minute futures history, log each trade in futures points and a
                                   #     table of variations of the settings, then stop (max 45)
VPIN_REPLAY_OPTIONS = True         # with VPIN_REPLAY_DAYS: also price every replayed trade on its option (Dhan's
                                   #     expired-options and intraday option data) and compare strikes / expiries
VPIN_REPLAY_OPTION_CALLS = 1500    # at most this many option-data calls in one replay (about 1 s each)
VPIN_REPLAY_SLIPPAGE_PCT = 0.2     # replay: option slippage per side, % of premium (at least 2 ticks)

# --- risk ------------------------------------------------------------------------------
MAX_OPEN_POSITIONS = 1
MAX_ENTRIES_PER_DAY = 2
COOLDOWN_CANDLES_AFTER_EXIT = 1
DAILY_LOSS_CAP = 2000.0            # Rs: realised + open MTM + estimated charges
MAX_SPREAD_PCT = 1.0               # option (ask-bid) <= 1% of LTP
FUNDS_BUFFER_PCT = 5.0

# --- orders & stops ----------------------------------------------------------------------
ENTRY_FILL_TIMEOUT_SECONDS = 10
STOP_MODE = "SL_LIMIT"             # SL_LIMIT (exchange stop-limit order) | SUPER_ORDER
SL_PCT = 25.0                      # initial SL = min(25% of premium, budget/qty)
SL_MIN_PCT = 10.0                  # skip if that SL is tighter than 10% of premium
BREAKEVEN_TRIGGER_PCT = 20.0
TRAIL_START_PCT = 30.0
TRAIL_GAP_PCT = 15.0
TRAIL_STEP_PCT = 1.0               # modify only when SL rises >= 1% of entry premium
SL_LIMIT_BUFFER_PCT = 5.0          # stop-limit price this far below the trigger
SL_LIMIT_BUFFER_MIN_TICKS = 2
MIN_MODIFY_INTERVAL_SECONDS = 2.0
STOP_POLL_SECONDS = 2.0
POSITION_RECONCILE_SECONDS = 30
STOP_TRIGGER_GRACE_SECONDS = 3.0  # triggered stop-limit not filled after this -> chase the bid
EXIT_CHASE_SECONDS = 2.0
EXIT_MAX_ATTEMPTS = 8
SUPER_ORDER_TARGET_PCT = 300.0     # far target (no fixed target is wanted)

# --- scalp exits (on the futures price, sized in ATR of 5-minute futures candles) --------------------
SCALP_MODE = False                 # True: also exit at the futures target / stop / time limit below; the
                                   #   option's exchange stop-loss (SL_PCT) stays as the backstop
SCALP_ATR_PERIOD = 14              # ATR = mean true range of the last 14 five-minute futures candles
SCALP_TARGET_ATR = 1.5             # book the profit when the futures move 1.5 ATR in the trade's favour
SCALP_STOP_ATR = 1.0               # cut the loss when they move 1.0 ATR against it (reward : risk 1.5 : 1)
SCALP_TIME_STOP_MINUTES = 20       # exit after 20 minutes whatever the price (0 = off)
SCALP_BREAKEVEN_ATR = 0.0          # >0: move the futures stop to the entry price after this much profit
SCALP_BACKSTOP_BUFFER = 1.25       # scalp mode: when the loss budget only allows an exchange stop tighter than
                                   #   SL_MIN_PCT of premium, still trade if that stop is wider than the futures
                                   #   stop's expected premium move (option delta x SCALP_STOP_ATR x ATR) times
                                   #   this buffer, so the backstop sits beyond the real exit. 0 = off

# --- charges (estimates; Rs and %) ----------------------------------------------------------
BROKERAGE_PER_ORDER = 20.0
STT_SELL_PCT = 0.15                # options, on sell premium
TXN_PCT = 0.03503                  # NSE options transaction charge
SEBI_PCT = 0.0001
STAMP_BUY_PCT = 0.003
IPFT_PCT = 0.0005
GST_PCT = 18.0

# --- API & infrastructure ---------------------------------------------------------------------
HTTP_TIMEOUT_SECONDS = 8
ORDER_RATE_PER_SEC = 8             # Dhan: 10/s
DATA_RATE_PER_SEC = 1              # history/intraday calls per second (Dhan allows 5/s, but DH-904 was seen at 4/s)
NON_TRADING_RATE_PER_SEC = 15      # Dhan: 20/s
QUOTE_MIN_INTERVAL_SECONDS = 1.05  # Dhan: 1/s
OPTION_CHAIN_MIN_INTERVAL_SECONDS = 3.1   # Dhan: 1 per 3 s
WS_STALE_SECONDS = 20
LOOP_SLEEP_SECONDS = 0.25
CHECK_DHAN_KILL_SWITCH = True      # also respect the account kill switch in Dhan's web/app
KILL_SWITCH_REFRESH_LEAD_SECONDS = 15   # kill switches are refreshed this long before each candle close
USE_BROKER_PNL_EXIT_BACKSTOP = False   # account-wide Dhan P&L exit at -DAILY_LOSS_CAP (off: affects all trades)

# --- Dhan Cloud variables (substituted when the run starts; never hardcode secrets) -------
CLIENT_ID = "{{CLIENT_ID}}"
ACCESS_TOKEN = "{{ACCESS_TOKEN}}"
TRADING_ENABLED_VAR = "{{TRADING_ENABLED}}"     # Global Variable: "true" / "false"
KILL_SWITCH_URL_VAR = "{{KILL_SWITCH_URL}}"     # optional live kill switch (see README)
DRY_RUN_VAR = "{{DRY_RUN}}"                     # optional: "true" overrides DRY_RUN above
# ============================ END OF CONFIG ==================================
_CONFIG = {    # every CONFIG setting above, by name (tests check this list is complete)
    "DRY_RUN": DRY_RUN, "TAG_PREFIX": TAG_PREFIX, "STRATEGY_NAME": STRATEGY_NAME,
    "SIGNALS": SIGNALS, "EMA_EXIT_MODE": EMA_EXIT_MODE, "UNDERLYINGS": UNDERLYINGS,
    "TIE_BREAK_ORDER": TIE_BREAK_ORDER, "LOTS": LOTS, "OPTION_STRIKE_OFFSET": OPTION_STRIKE_OFFSET,
    "OPTION_MIN_DAYS_TO_EXPIRY": OPTION_MIN_DAYS_TO_EXPIRY, "FUT_ROLL_ON_EXPIRY_DAY": FUT_ROLL_ON_EXPIRY_DAY,
    "INSTRUMENT_MASTER_URL": INSTRUMENT_MASTER_URL, "SESSION_START": SESSION_START,
    "SESSION_END": SESSION_END, "ENTRY_START": ENTRY_START, "ENTRY_END": ENTRY_END, "ENTRY_PAUSE": ENTRY_PAUSE,
    "SQUARE_OFF_TIME": SQUARE_OFF_TIME, "EOD_SUMMARY_TIME": EOD_SUMMARY_TIME,
    "EVAL_DELAY_SECONDS": EVAL_DELAY_SECONDS, "RECONCILE_DELAY_SECONDS": RECONCILE_DELAY_SECONDS,
    "HISTORY_DAYS": HISTORY_DAYS, "HISTORY_DAYS_MAX": HISTORY_DAYS_MAX,
    "NO_DATA_CLOSED_AFTER": NO_DATA_CLOSED_AFTER, "NSE_HOLIDAYS": NSE_HOLIDAYS,
    "OI_EMA_PERIOD": OI_EMA_PERIOD, "OI_CROSS_LOOKBACK": OI_CROSS_LOOKBACK,
    "PRICE_EMA_PERIOD": PRICE_EMA_PERIOD, "PRICE_CROSS_LOOKBACK": PRICE_CROSS_LOOKBACK,
    "WHIPSAW_WINDOW": WHIPSAW_WINDOW, "WHIPSAW_MAX_CROSSES": WHIPSAW_MAX_CROSSES,
    "DELTA_MIN_FRACTION": DELTA_MIN_FRACTION, "IMBALANCE_BULL": IMBALANCE_BULL,
    "IMBALANCE_BEAR": IMBALANCE_BEAR, "DEPTH_SOURCE": DEPTH_SOURCE,
    "DEPTH_IMBALANCE_METHOD": DEPTH_IMBALANCE_METHOD, "DEPTH_SAMPLE_SECONDS": DEPTH_SAMPLE_SECONDS,
    "MIN_DEPTH_SAMPLES": MIN_DEPTH_SAMPLES, "MAX_FEED_GAP_SECONDS": MAX_FEED_GAP_SECONDS,
    "USE_20_LEVEL_DEPTH": USE_20_LEVEL_DEPTH, "DEPTH20_MAX_FAILURES": DEPTH20_MAX_FAILURES,
    "KRONOS_ENGINE": KRONOS_ENGINE, "KRONOS_WEIGHTS_DIR": KRONOS_WEIGHTS_DIR,
    "KRONOS_MODEL_REPO": KRONOS_MODEL_REPO, "KRONOS_MODEL_REVISION": KRONOS_MODEL_REVISION,
    "KRONOS_MODEL_SHA256": KRONOS_MODEL_SHA256, "KRONOS_TOKENIZER_REPO": KRONOS_TOKENIZER_REPO,
    "KRONOS_TOKENIZER_REVISION": KRONOS_TOKENIZER_REVISION,
    "KRONOS_TOKENIZER_SHA256": KRONOS_TOKENIZER_SHA256, "KRONOS_LOOKBACK": KRONOS_LOOKBACK,
    "KRONOS_PRED_LEN": KRONOS_PRED_LEN, "KRONOS_PATHS": KRONOS_PATHS,
    "KRONOS_SAMPLE_COUNT": KRONOS_SAMPLE_COUNT, "KRONOS_T": KRONOS_T, "KRONOS_TOP_P": KRONOS_TOP_P,
    "KRONOS_TOP_K": KRONOS_TOP_K, "KRONOS_MAX_CONTEXT": KRONOS_MAX_CONTEXT,
    "KRONOS_CLIP": KRONOS_CLIP, "KRONOS_MIN_AGREE": KRONOS_MIN_AGREE,
    "KRONOS_MIN_MEDIAN_MOVE_PCT": KRONOS_MIN_MEDIAN_MOVE_PCT,
    "KRONOS_TIMEOUT_SECONDS": KRONOS_TIMEOUT_SECONDS,
    "KRONOS_ERROR_DISABLES_DAY": KRONOS_ERROR_DISABLES_DAY,
    "KRONOS_TORCH_THREADS": KRONOS_TORCH_THREADS, "KRONOS_SEED": KRONOS_SEED,
    "VPIN_BUCKETS_PER_DAY": VPIN_BUCKETS_PER_DAY, "VPIN_WINDOW_BUCKETS": VPIN_WINDOW_BUCKETS,
    "VPIN_ADV_DAYS": VPIN_ADV_DAYS, "VPIN_SIGMA_BARS": VPIN_SIGMA_BARS, "VPIN_HISTORY_DAYS": VPIN_HISTORY_DAYS,
    "VPIN_CDF_MIN": VPIN_CDF_MIN, "VPIN_CDF_BUCKETS": VPIN_CDF_BUCKETS,
    "VPIN_MIN_HISTORY_BUCKETS": VPIN_MIN_HISTORY_BUCKETS, "VPIN_FLOW_BUCKETS": VPIN_FLOW_BUCKETS,
    "VPIN_FLOW_MIN": VPIN_FLOW_MIN, "VPIN_EXIT_ON_FLOW_FLIP": VPIN_EXIT_ON_FLOW_FLIP,
    "VPIN_VWAP_FILTER": VPIN_VWAP_FILTER, "VPIN_OI_CONFIRM": VPIN_OI_CONFIRM, "VPIN_MAX_VWAP_ATR": VPIN_MAX_VWAP_ATR,
    "VPIN_MAX_COST_ATR": VPIN_MAX_COST_ATR, "VPIN_REPLAY_DAYS": VPIN_REPLAY_DAYS,
    "VPIN_REPLAY_OPTIONS": VPIN_REPLAY_OPTIONS, "VPIN_REPLAY_OPTION_CALLS": VPIN_REPLAY_OPTION_CALLS,
    "VPIN_REPLAY_SLIPPAGE_PCT": VPIN_REPLAY_SLIPPAGE_PCT,
    "MAX_OPEN_POSITIONS": MAX_OPEN_POSITIONS, "MAX_ENTRIES_PER_DAY": MAX_ENTRIES_PER_DAY,
    "COOLDOWN_CANDLES_AFTER_EXIT": COOLDOWN_CANDLES_AFTER_EXIT, "DAILY_LOSS_CAP": DAILY_LOSS_CAP,
    "MAX_SPREAD_PCT": MAX_SPREAD_PCT, "FUNDS_BUFFER_PCT": FUNDS_BUFFER_PCT,
    "ENTRY_FILL_TIMEOUT_SECONDS": ENTRY_FILL_TIMEOUT_SECONDS, "STOP_MODE": STOP_MODE,
    "SL_PCT": SL_PCT, "SL_MIN_PCT": SL_MIN_PCT, "BREAKEVEN_TRIGGER_PCT": BREAKEVEN_TRIGGER_PCT,
    "TRAIL_START_PCT": TRAIL_START_PCT, "TRAIL_GAP_PCT": TRAIL_GAP_PCT,
    "TRAIL_STEP_PCT": TRAIL_STEP_PCT, "SL_LIMIT_BUFFER_PCT": SL_LIMIT_BUFFER_PCT,
    "SL_LIMIT_BUFFER_MIN_TICKS": SL_LIMIT_BUFFER_MIN_TICKS,
    "MIN_MODIFY_INTERVAL_SECONDS": MIN_MODIFY_INTERVAL_SECONDS,
    "STOP_POLL_SECONDS": STOP_POLL_SECONDS,
    "POSITION_RECONCILE_SECONDS": POSITION_RECONCILE_SECONDS,
    "STOP_TRIGGER_GRACE_SECONDS": STOP_TRIGGER_GRACE_SECONDS,
    "EXIT_CHASE_SECONDS": EXIT_CHASE_SECONDS, "EXIT_MAX_ATTEMPTS": EXIT_MAX_ATTEMPTS,
    "SUPER_ORDER_TARGET_PCT": SUPER_ORDER_TARGET_PCT, "SCALP_MODE": SCALP_MODE,
    "SCALP_ATR_PERIOD": SCALP_ATR_PERIOD, "SCALP_TARGET_ATR": SCALP_TARGET_ATR, "SCALP_STOP_ATR": SCALP_STOP_ATR,
    "SCALP_TIME_STOP_MINUTES": SCALP_TIME_STOP_MINUTES, "SCALP_BREAKEVEN_ATR": SCALP_BREAKEVEN_ATR,
    "SCALP_BACKSTOP_BUFFER": SCALP_BACKSTOP_BUFFER,
    "BROKERAGE_PER_ORDER": BROKERAGE_PER_ORDER,
    "STT_SELL_PCT": STT_SELL_PCT, "TXN_PCT": TXN_PCT, "SEBI_PCT": SEBI_PCT,
    "STAMP_BUY_PCT": STAMP_BUY_PCT, "IPFT_PCT": IPFT_PCT, "GST_PCT": GST_PCT,
    "HTTP_TIMEOUT_SECONDS": HTTP_TIMEOUT_SECONDS, "ORDER_RATE_PER_SEC": ORDER_RATE_PER_SEC,
    "DATA_RATE_PER_SEC": DATA_RATE_PER_SEC, "NON_TRADING_RATE_PER_SEC": NON_TRADING_RATE_PER_SEC,
    "QUOTE_MIN_INTERVAL_SECONDS": QUOTE_MIN_INTERVAL_SECONDS,
    "OPTION_CHAIN_MIN_INTERVAL_SECONDS": OPTION_CHAIN_MIN_INTERVAL_SECONDS,
    "WS_STALE_SECONDS": WS_STALE_SECONDS, "LOOP_SLEEP_SECONDS": LOOP_SLEEP_SECONDS,
    "CHECK_DHAN_KILL_SWITCH": CHECK_DHAN_KILL_SWITCH,
    "KILL_SWITCH_REFRESH_LEAD_SECONDS": KILL_SWITCH_REFRESH_LEAD_SECONDS,
    "USE_BROKER_PNL_EXIT_BACKSTOP": USE_BROKER_PNL_EXIT_BACKSTOP, "CLIENT_ID": CLIENT_ID,
    "ACCESS_TOKEN": ACCESS_TOKEN, "TRADING_ENABLED_VAR": TRADING_ENABLED_VAR,
    "KILL_SWITCH_URL_VAR": KILL_SWITCH_URL_VAR, "DRY_RUN_VAR": DRY_RUN_VAR,
}

import json
import logging
import math
import signal
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from types import SimpleNamespace

import numpy as np
import requests

import data as D
import signals as S
from broker import Broker
from feed import LiveState, MarketFeed, Depth20Feed, REQ_FULL, REQ_TICKER
from kronos_gate import KronosGate, GateResult
from orders import OrderManager, Position
from risk import ChargeModel, DayRisk, TradeRecord, pause_windows, scalp_exit, scalp_plan, trailing_stop
from vpin import (OptionReplay, ReplayRule, compute_vpin, cost_points, expiry_code_verdict, option_reasons,
                  option_stats, replay_grid_rules, replay_rule, replay_signals, replay_stats, s5_entry_filters,
                  s5_vpin, s5_vwap_filter, vp_hhmm, vpin_flow_against, vpin_states)

log = logging.getLogger("nbcb")
FALSE_WORDS = {"false", "0", "no", "off", "disable", "disabled", "stop", "n"}
TRUE_WORDS = {"true", "1", "yes", "on", "enable", "enabled", "y"}
EXIT_KINDS = ("scalp target", "scalp stop", "breakeven stop", "time stop", "flow exit", "signal exit", "stop-loss hit",
              "EOD square-off", "daily loss cap", "kill switch")


# ----------------------------------------------------------------------------- helpers
def resolve_var(raw):
    """Value of a Dhan Cloud variable placeholder, or None if it was not substituted / empty."""
    s = str(raw or "").strip()
    if not s or (s.startswith("{" + "{") and s.endswith("}" + "}")) or s.lower() in ("none", "null"):
        return None
    return s


def as_bool(raw):
    s = resolve_var(raw)
    if s is None:
        return None
    s = s.lower()
    if s in TRUE_WORDS:
        return True
    if s in FALSE_WORDS:
        return False
    return None


def build_config(overrides=None):
    """The CONFIG block above as an object (overrides: dict of the same names, for tests/local runs)."""
    cfg = dict(_CONFIG)
    unknown = sorted(set(overrides or {}) - set(cfg))
    if unknown:
        raise KeyError("unknown config override(s): %s" % ", ".join(unknown))
    cfg.update(overrides or {})
    return SimpleNamespace(**cfg)


class ISTFormatter(logging.Formatter):
    def formatTime(self, record, datefmt=None):
        return datetime.fromtimestamp(record.created, D.IST).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


def setup_logging():
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except Exception:
        pass
    root = logging.getLogger()
    for h in list(root.handlers):
        root.removeHandler(h)
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(ISTFormatter("%(asctime)s %(levelname)-7s %(name)s | %(message)s"))
    root.addHandler(h)
    root.setLevel(logging.INFO)
    for noisy in ("websockets", "urllib3", "requests"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def fmt(x, nd=2):
    if x is None:
        return "-"
    try:
        if isinstance(x, float) and math.isnan(x):
            return "nan"
        return ("%." + str(nd) + "f") % float(x)
    except (TypeError, ValueError):
        return str(x)


@dataclass
class UState:
    name: str
    spot: object
    fut: object
    spot_store: object
    fut_store: object
    expiry: object = None
    oi_from_api: bool = False
    counts: dict = field(default_factory=lambda: {"candles": 0, "s1+": 0, "s1-": 0, "s2+": 0, "s2-": 0,
                                                  "s3+": 0, "s3-": 0, "s5+": 0, "s5-": 0, "aligned": 0,
                                                  "kronos_run": 0, "kronos_pass": 0, "entries": 0})
    min_store: object = None          # 1-minute futures bars (VPIN)
    vpin: object = None               # last VpinResult
    atr: float = float("nan")         # ATR of 5-minute futures candles at the last candle (scalp exits)


@dataclass
class CandleEval:
    name: str
    s1: object
    s2: object
    s3: object
    direction: int = 0
    aligned: bool = False
    gate: object = None
    decision: str = "NO TRADE"
    skip: str = ""
    data_ok: bool = True
    s5: object = None
    atr: float = float("nan")


# ----------------------------------------------------------------------------- strategy
class Strategy:
    def __init__(self, cfg):
        self.cfg = cfg
        self.clock = D.Clock()
        self.cal = D.Calendar(cfg.NSE_HOLIDAYS, cfg.SESSION_START, cfg.SESSION_END)
        self.client_id = resolve_var(cfg.CLIENT_ID)
        self.token = resolve_var(cfg.ACCESS_TOKEN)
        dv = as_bool(cfg.DRY_RUN_VAR)
        self.dry = bool(cfg.DRY_RUN) if dv is None else dv
        self.var_trading = as_bool(cfg.TRADING_ENABLED_VAR)
        self.kill_url = resolve_var(cfg.KILL_SWITCH_URL_VAR)
        self.url_enabled = True
        self.dhan_ks_active = False
        self.ks_refreshed = 0.0
        self.live = LiveState(cfg, self.clock)
        self.broker = None
        self.master = None
        self.gate = None
        self.signals = [str(x).upper() for x in cfg.SIGNALS]
        unknown = set(self.signals) - {"S1", "S2", "S3", "S4", "S5"}
        if unknown or not self.signals:
            raise ValueError("SIGNALS must be a non-empty subset of S1, S2, S3, S4, S5 (got %r)" % (cfg.SIGNALS,))
        self.use_kronos = "S4" in self.signals
        self.use_vpin = "S5" in self.signals
        self.scalp = bool(cfg.SCALP_MODE)
        self.atr_filters = self.use_vpin and (float(cfg.VPIN_MAX_VWAP_ATR) > 0 or float(cfg.VPIN_MAX_COST_ATR) > 0)
        self.filters = self.atr_filters or (self.use_vpin and bool(cfg.VPIN_OI_CONFIRM))
        self.pauses = pause_windows(cfg.ENTRY_PAUSE)          # ValueError on a malformed ENTRY_PAUSE
        self.om = None
        self.u = {}
        self.position = None
        self.charges = ChargeModel(cfg)
        self.risk = DayRisk(cfg, self.charges)
        self.mfeed = None
        self.dfeed = None
        self.stop_flag = False
        self.today = self.clock.now().date()
        self.eod_done = False
        self.last_reconcile_b = 0
        self.last_pos_check = 0.0
        self.last_rest_quote = 0.0
        self.last_health = 0.0
        self.last_exit_try = 0.0
        self.closed_checked = False

    # ------------------------------------------------------------------ time
    def t(self, hhmm, d=None):
        return D.at(d or self.today, hhmm)

    def market_open(self):
        now = self.clock.now()
        return self.t(self.cfg.SESSION_START) <= now <= self.t(self.cfg.SESSION_END)

    # ----------------------------------------------------------------- start
    def start(self):
        c = self.cfg
        log.info("=" * 78)
        log.info("%s | %s | mode=%s | stop=%s | signals=%s | ema_exit=%s", c.STRATEGY_NAME, self.today,
                 "DRY_RUN (no orders)" if self.dry else "LIVE", c.STOP_MODE, "+".join(self.signals),
                 c.EMA_EXIT_MODE)
        log.info("Variables: TRADING_ENABLED=%s KILL_SWITCH_URL=%s DRY_RUN_VAR=%s CLIENT_ID=%s ACCESS_TOKEN=%s",
                 {None: "unset(->enabled)", True: "true", False: "false"}[self.var_trading],
                 "set" if self.kill_url else "unset", {None: "unset", True: "true", False: "false"}[
                     as_bool(c.DRY_RUN_VAR)], "set" if self.client_id else "MISSING",
                 "set" if self.token else "MISSING")
        log.info("Limits: loss cap Rs %.0f, max %d entries/day, %d open, entries %s-%s%s, square-off %s",
                 c.DAILY_LOSS_CAP, c.MAX_ENTRIES_PER_DAY, c.MAX_OPEN_POSITIONS, c.ENTRY_START, c.ENTRY_END,
                 self._pause_text(), c.SQUARE_OFF_TIME)
        log.info("Options: %s, nearest expiry at least %d day%s away", self._strike_text(),
                 max(1, int(c.OPTION_MIN_DAYS_TO_EXPIRY)), "" if max(1, int(c.OPTION_MIN_DAYS_TO_EXPIRY)) == 1 else "s")
        if self.use_vpin:
            log.info("VPIN: %d buckets/day, window %d buckets; trade when VPIN pct >= %.0f and net flow of the last "
                     "%d buckets >= %.2f either way%s%s; flow exit %s", c.VPIN_BUCKETS_PER_DAY, c.VPIN_WINDOW_BUCKETS,
                     c.VPIN_CDF_MIN * 100, c.VPIN_FLOW_BUCKETS, c.VPIN_FLOW_MIN,
                     ", CE only above the futures VWAP and PE only below" if c.VPIN_VWAP_FILTER else "",
                     self._filter_text(), "on" if c.VPIN_EXIT_ON_FLOW_FLIP else "off")
        if self.scalp:
            log.info("Scalp exits: %s; the option's exchange stop (%.0f%% of premium) stays as the backstop%s",
                     self._scalp_text(), c.SL_PCT,
                     " (tighter when the loss budget needs it, down to %g x the futures stop's expected premium move)"
                     % float(c.SCALP_BACKSTOP_BUFFER) if float(c.SCALP_BACKSTOP_BUFFER or 0) > 0 else "")
        if not self.cal.is_trading_day(self.today):
            log.info("Market closed today (weekend/NSE holiday). Nothing to do.")
            return False
        if self.clock.now() >= self.t(c.SESSION_END):
            log.info("Market already closed for the day. Nothing to do.")
            return False
        if not self.client_id or not self.token:
            log.critical("CLIENT_ID / ACCESS_TOKEN not available. On Dhan Cloud they are auto-synced Global "
                         "Variables; for local runs use tools/run_local.py. Stopping.")
            return False

        from dhanhq import DhanContext, dhanhq
        self.broker = Broker(dhanhq(DhanContext(self.client_id, self.token)), c)
        r = self.broker.fund_limits()
        if not r.ok:
            log.critical("Dhan API check failed: %s", r.short())
            if r.kind == "auth":
                return False
        else:
            log.info("Funds: available=%s", fmt(self._available(r.data)))
        skew = self.clock.calibrate(self.broker.last_http_date)
        if skew is not None:
            log.info("Clock vs Dhan server: %+.1fs%s", skew, " (corrected)" if self.clock.offset else "")

        self.master = D.InstrumentMaster(D.download_master(c.INSTRUMENT_MASTER_URL, c.UNDERLYINGS))
        for name in c.UNDERLYINGS:
            spot = self.master.spot(name)
            fut = self.master.futures(name, self.today, c.FUT_ROLL_ON_EXPIRY_DAY)
            self.u[name] = UState(name, spot, fut, D.CandleStore(name + "-spot"), D.CandleStore(name + "-fut"))
            log.info("%s: index id=%s | future %s id=%s lot=%d tick=%.2f expiry=%s", name, spot.security_id,
                     fut.symbol, fut.security_id, fut.lot_size, fut.tick_size, fut.expiry)

        if self.use_kronos:
            self.gate = KronosGate(c, self.cal)
            self.gate.load()
        else:
            log.info("Kronos not used by this variant (signals=%s)", "+".join(self.signals))

        self.om = OrderManager(self.broker, c, self.clock, self.live, self.dry, c.TAG_PREFIX)
        self.warmup()
        self.load_expiries()
        if not self.dry:
            self.rebuild_state()
        self.check_kill_switches(at_start=True)
        if c.USE_BROKER_PNL_EXIT_BACKSTOP and not self.dry:
            r = self.broker.set_pnl_exit(10 ** 7, float(c.DAILY_LOSS_CAP))
            log.info("Broker P&L-exit backstop at -%s: %s", c.DAILY_LOSS_CAP, r.short())
        self.start_feeds()
        return True

    def _pause_text(self):
        return " (paused %s)" % ", ".join("%s-%s" % w for w in self.pauses) if self.pauses else ""

    def _strike_text(self, offset=None):
        n = int(self.cfg.OPTION_STRIKE_OFFSET if offset is None else offset)
        return "ATM strike" if n == 0 else "%d strike%s in the money" % (n, "" if n == 1 else "s")

    def _filter_text(self):
        c, parts = self.cfg, []
        if c.VPIN_OI_CONFIRM:
            parts.append("futures OI up over 15 min")
        if float(c.VPIN_MAX_VWAP_ATR) > 0:
            parts.append("at most %g ATR past VWAP" % float(c.VPIN_MAX_VWAP_ATR))
        if float(c.VPIN_MAX_COST_ATR) > 0:
            parts.append("costs at most %g ATR" % float(c.VPIN_MAX_COST_ATR))
        return ", entry filters: " + ", ".join(parts) if parts else ""

    def _scalp_text(self):
        c = self.cfg

        def atr(x):
            return ("%.2f" % float(x)).rstrip("0").rstrip(".") + " ATR" if x and float(x) > 0 else "off"
        rr = ""
        if c.SCALP_TARGET_ATR and c.SCALP_STOP_ATR and float(c.SCALP_STOP_ATR) > 0:
            rr = " (reward : risk %.2g : 1)" % (float(c.SCALP_TARGET_ATR) / float(c.SCALP_STOP_ATR))
        return ("futures target %s, stop %s%s, time stop %s, breakeven %s | ATR(%d) of 5-minute futures candles"
                % (atr(c.SCALP_TARGET_ATR), atr(c.SCALP_STOP_ATR), rr,
                   "%g min" % float(c.SCALP_TIME_STOP_MINUTES) if float(c.SCALP_TIME_STOP_MINUTES) > 0 else "off",
                   atr(c.SCALP_BREAKEVEN_ATR), int(c.SCALP_ATR_PERIOD)))

    @staticmethod
    def _available(funds):
        if not isinstance(funds, dict):
            return None
        for k in ("availabelBalance", "availableBalance", "available_balance"):
            if k in funds:
                try:
                    return float(funds[k])
                except (TypeError, ValueError):
                    return None
        return None

    # ---------------------------------------------------------------- warm-up
    def warmup(self):
        c = self.cfg
        for us in self.u.values():
            for days in (c.HISTORY_DAYS, c.HISTORY_DAYS_MAX):
                df, r = D.fetch_history(self.broker, us.fut, "FUTIDX", days, self.today, self.clock.ts(), oi=True)
                if df is not None:
                    us.fut_store.merge_api(df)
                if len(us.fut_store) >= c.KRONOS_LOOKBACK:
                    break
            recent = us.fut_store.tail(30)
            us.oi_from_api = bool(len(recent)) and bool((recent["oi"].fillna(0) > 0).mean() > 0.9)
            df, r = D.fetch_history(self.broker, us.spot, "INDEX", c.HISTORY_DAYS, self.today, self.clock.ts(),
                                    oi=False)
            if df is not None:
                us.spot_store.merge_api(df)
            last = us.fut_store.last_start()
            log.info("%s warm-up: futures %d candles (OI from history API: %s), index %d candles, last %s",
                     us.name, len(us.fut_store), "yes" if us.oi_from_api else "NO -> live snapshots",
                     len(us.spot_store), D.ist_from_epoch(last) if last else "-")
            if self.use_kronos and len(us.fut_store) < c.KRONOS_LOOKBACK:
                log.warning("%s: only %d futures candles (< %d): Kronos will skip until enough history",
                            us.name, len(us.fut_store), c.KRONOS_LOOKBACK)
            if self.use_vpin:
                self.vpin_warmup(us)

    def vpin_warmup(self, us):
        c = self.cfg
        if us.min_store is None:
            us.min_store = D.CandleStore(us.name + "-fut1m", max_rows=12000)
        df, r = D.fetch_history(self.broker, us.fut, "FUTIDX", c.VPIN_HISTORY_DAYS, self.today, self.clock.ts(),
                                oi=False, interval=1)
        if df is not None:
            us.min_store.merge_api(df)
        else:
            log.warning("%s VPIN: 1-minute futures history unavailable (%s); S5 waits for enough data", us.name,
                        r.short() if r is not None else "-")
        us.vpin = v = self.vpin_now(us, self.clock.ts())
        log.info("%s VPIN warm-up: %d one-minute futures bars, %d sessions, bucket %s (recent daily volume / %d), "
                 "VPIN %s pct %s | %s", us.name, v.bars, v.sessions, fmt(v.bucket_size, 0), c.VPIN_BUCKETS_PER_DAY,
                 fmt(v.vpin, 3), fmt(v.cdf * 100, 0), v.reason)

    def vpin_now(self, us, upto):
        c = self.cfg
        return compute_vpin(us.min_store.df if us.min_store is not None else None, upto, None,
                            c.VPIN_BUCKETS_PER_DAY, c.VPIN_WINDOW_BUCKETS, c.VPIN_ADV_DAYS, c.VPIN_SIGMA_BARS,
                            c.VPIN_CDF_BUCKETS, c.VPIN_FLOW_BUCKETS, c.VPIN_MIN_HISTORY_BUCKETS)

    # ------------------------------------------------------------------ VPIN replay
    def replay_rule_from_config(self):
        """The trading rule the replay applies: these settings (S5 thresholds, VWAP filter, pause, scalp exits,
        entry filters)."""
        c = self.cfg
        on = self.scalp
        return ReplayRule("your settings", float(c.VPIN_CDF_MIN), float(c.VPIN_FLOW_MIN), bool(c.VPIN_VWAP_FILTER),
                          tuple(self.pauses), float(c.SCALP_TARGET_ATR) if on else 0.0,
                          float(c.SCALP_STOP_ATR) if on else 0.0, float(c.SCALP_TIME_STOP_MINUTES) if on else 0,
                          float(c.SCALP_BREAKEVEN_ATR) if on else 0.0, bool(c.VPIN_EXIT_ON_FLOW_FLIP),
                          float(c.VPIN_MAX_VWAP_ATR), bool(c.VPIN_OI_CONFIRM), float(c.VPIN_MAX_COST_ATR))

    def replay_vpin(self):
        """VPIN_REPLAY_DAYS > 0: replay S5 with these settings over recent sessions of Dhan's 1-minute futures
        history (no feed, no orders), log each trade, a summary and a table of variations, price the trades on the
        options themselves (VPIN_REPLAY_OPTIONS), then stop."""
        c = self.cfg
        n = max(1, min(45, int(c.VPIN_REPLAY_DAYS)))
        base = self.replay_rule_from_config()
        off, md = int(c.OPTION_STRIKE_OFFSET), max(1, int(c.OPTION_MIN_DAYS_TO_EXPIRY))
        log.info("=" * 78)
        log.info("%s | VPIN REPLAY of the last %d sessions | %s | no orders, no live feed", c.STRATEGY_NAME, n,
                 self.today)
        log.info("Rules: entries %s-%s%s, max %d a day, %d candle cooldown, VPIN pct >= %.0f and net flow of the "
                 "last %d buckets >= %.2f%s%s, flow exit %s, %s, square-off %s", c.ENTRY_START, c.ENTRY_END,
                 self._pause_text(), c.MAX_ENTRIES_PER_DAY, c.COOLDOWN_CANDLES_AFTER_EXIT, c.VPIN_CDF_MIN * 100,
                 c.VPIN_FLOW_BUCKETS, c.VPIN_FLOW_MIN, ", VWAP filter" if base.vwap_filter else "",
                 self._filter_text(), "on" if c.VPIN_EXIT_ON_FLOW_FLIP else "off",
                 "scalp exits: " + self._scalp_text() if self.scalp else "no scalp exits", c.SQUARE_OFF_TIME)
        if c.VPIN_REPLAY_OPTIONS:
            log.info("Options: %s, nearest expiry at least %d day%s away; every trade is also priced on that option "
                     "(slippage %.2f%% of premium a side, at most %d option-data calls)", self._strike_text(), md,
                     "" if md == 1 else "s", float(c.VPIN_REPLAY_SLIPPAGE_PCT), int(c.VPIN_REPLAY_OPTION_CALLS))
        if not self.client_id or not self.token:
            log.critical("CLIENT_ID / ACCESS_TOKEN not available. Stopping.")
            return False
        from dhanhq import DhanContext, dhanhq
        self.broker = Broker(dhanhq(DhanContext(self.client_id, self.token)), c)
        self.master = D.InstrumentMaster(D.download_master(c.INSTRUMENT_MASTER_URL, c.UNDERLYINGS))
        days_back = min(89, int(c.VPIN_HISTORY_DAYS) + int(math.ceil(n * 7 / 5.0)) + 4)
        kw = dict(buckets_per_day=c.VPIN_BUCKETS_PER_DAY, window=c.VPIN_WINDOW_BUCKETS, adv_days=c.VPIN_ADV_DAYS,
                  sigma_bars=c.VPIN_SIGMA_BARS, cdf_buckets=c.VPIN_CDF_BUCKETS, flow_buckets=c.VPIN_FLOW_BUCKETS,
                  min_history=c.VPIN_MIN_HISTORY_BUCKETS)
        session = (c.ENTRY_START, c.ENTRY_END, c.SQUARE_OFF_TIME, c.COOLDOWN_CANDLES_AFTER_EXIT, c.MAX_ENTRIES_PER_DAY)
        charges = ChargeModel(c)
        for name in c.UNDERLYINGS:
            fut = self.master.futures(name, self.today, c.FUT_ROLL_ON_EXPIRY_DAY)
            df, r = D.fetch_history(self.broker, fut, "FUTIDX", days_back, self.today, self.clock.ts(), oi=True,
                                    interval=1)
            if df is None or not len(df):
                log.error("REPLAY %s: no 1-minute futures history (%s)", name, r.short() if r is not None else "-")
                continue
            t0 = time.time()
            qty = fut.lot_size * int(c.LOTS)
            per = charges.round_trip(100.0 * qty, 100.0 * qty)
            price = float(df["close"].iloc[-1])
            cost = cost_points(per, qty, price)
            rd = vpin_states(df, n, int(c.SCALP_ATR_PERIOD), **kw)
            trades = replay_rule(rd, base, *session, cost=cost)
            sigs = replay_signals(rd, base, c.ENTRY_START, c.ENTRY_END, cost=cost)
            days = rd.replay_days
            label = [D.ist_from_epoch(d * 86400).strftime("%Y-%m-%d") for d in days]
            log.info("REPLAY %s %s: %d one-minute bars, sessions %s .. %s (%d), computed in %.1fs", name, fut.symbol,
                     len(df), label[0] if label else "-", label[-1] if label else "-", len(days), time.time() - t0)
            opt = self.option_replay(name, rd, qty, charges) if c.VPIN_REPLAY_OPTIONS else None
            fills = opt.price_all(trades, off, md) if opt is not None else [(None, "")] * len(trades)
            at_entry = {sg[0]: sg for sg in sigs}
            for t, (f, why) in zip(trades, fills):
                sg = at_entry.get(t.entry_ts)
                log.info("REPLAY %s %s %s in %s @ %.2f -> out %s @ %.2f (%s) | %+.1f pts | at entry VPIN pct %s flow %s%s%s",
                         name, D.ist_from_epoch(t.entry_ts).strftime("%Y-%m-%d"), "CE" if t.direction > 0 else "PE",
                         vp_hhmm(t.entry_ts), t.entry, vp_hhmm(t.exit_ts), t.exit, t.reason, t.points,
                         fmt(sg[2] * 100, 0) if sg else "-", fmt(sg[3]) if sg else "-",
                         " ATR %.2f" % t.plan.atr if t.plan is not None and math.isfinite(t.plan.atr) else "",
                         self._fill_text(f, why) if opt is not None else "")
            pts = [t.points for t in trades]
            if pts:
                won = sum(1 for x in pts if x > 0)
                gross = 0.5 * sum(pts) * qty
                log.info("REPLAY %s result: %d trade%s, %d won (%.0f%%), net %+.1f futures pts (avg %+.1f, best %+.1f, "
                         "worst %+.1f)", name, len(pts), "" if len(pts) == 1 else "s", won, 100.0 * won / len(pts),
                         sum(pts), sum(pts) / len(pts), max(pts), min(pts))
                log.info("REPLAY %s rough option P&L: %+.1f pts x 0.5 delta x %d qty = Rs %+.0f before option decay, "
                         "less est. charges Rs %.0f (Rs %.0f a trade) = Rs %+.0f", name, sum(pts), qty, gross,
                         per * len(pts), per, gross - per * len(pts))
                if opt is not None:
                    self.log_option_result(name, trades, fills, days, qty)
            else:
                log.info("REPLAY %s result: no trades", name)
            parts = []
            for h in (15, 30, 60):
                mv = [sg[4][h] for sg in sigs if math.isfinite(sg[4].get(h, float("nan")))]
                if mv:
                    parts.append("%d min avg %+.1f pts (right %.0f%%)" % (
                        h, sum(mv) / len(mv), 100.0 * sum(1 for x in mv if x > 0) / len(mv)))
            log.info("REPLAY %s signals: %d in the entry window (CE %d / PE %d)%s", name, len(sigs),
                     sum(1 for sg in sigs if sg[1] > 0), sum(1 for sg in sigs if sg[1] < 0),
                     "; futures move in the signal's direction after " + ", ".join(parts) if parts else "")
            rows = self.replay_grid(name, rd, base, trades, session, cost, per, qty, price)
            if opt is not None:
                if trades:
                    self.replay_contracts(name, opt, trades, fills, days)
                if rows:
                    self.replay_optgrid(name, opt, rows, fills, days)
                self.log_option_checks(name, opt)
                if opt.calls:
                    log.info("OPTIONS %s: %d option-data call%s", name, opt.calls, "" if opt.calls == 1 else "s")
        log.info("REPLAY done. The option's own stop-loss, breakeven and trailing are not simulated (the futures "
                 "exits decide). Set VPIN_REPLAY_DAYS = 0 to trade.")
        return True

    def replay_grid(self, name, rd, base, base_trades, session, cost, charges_per_trade, qty, price):
        """One table row per variation of the settings (each changes one thing), net of `cost` futures points a
        trade. Returns [(rule, trades, stats)] (empty when no row has a trade)."""
        slip = cost - charges_per_trade / (0.5 * qty)
        days = rd.replay_days
        log.info("GRID %s: %d sessions; net of %.1f futures pts a trade (charges Rs %.0f / (0.5 delta x %d qty) = %.1f, "
                 "+ %.1f slippage); each row changes one setting from yours", name, len(days), cost, charges_per_trade,
                 qty, cost - slip, slip)

        def sg(x, nd=1):
            return "-" if x is None or not math.isfinite(x) else ("%+." + str(nd) + "f") % x

        rows = []
        for rule in replay_grid_rules(base):
            tr = base_trades if rule is base else replay_rule(rd, rule, *session, cost=cost)
            rows.append((rule, tr, replay_stats(tr, cost, days)))
        if not any(st["n"] for _, _, st in rows):
            log.info("GRID %s: no trades under any of the %d variations", name, len(rows))
            return []
        log.info("GRID %s | %-40s | trades | win%% | avg win | avg loss |  RR  | net/trade (SE) | net pts | 1st half | "
                 "2nd half", name, "rule")
        mine = rows[0][2]
        for rule, _, st in rows:
            log.info("GRID %s | %-40s | %6d | %4s | %7s | %8s | %4s | %14s | %7s | %8s | %8s", name, rule.name, st["n"],
                     "-" if not st["n"] else "%.0f" % (100.0 * st["win"]), sg(st["avg_win"]), sg(st["avg_loss"]),
                     "-" if not math.isfinite(st["rr"]) else "%.2f" % st["rr"],
                     "%s (%s)" % (sg(st["exp"]), "-" if not math.isfinite(st["se"]) else "%.1f" % st["se"]),
                     sg(st["total"]), sg(st["half1"]), sg(st["half2"]))
        if mine["n"]:
            log.info("GRID %s: your settings = %+.1f pts = about Rs %+.0f over %d sessions after costs (0.5 delta x %d "
                     "qty), before option decay. A row is only better if it wins in both halves and by more than a "
                     "few SE.", name, mine["total"], mine["total"] * 0.5 * qty, len(days), qty)
        return rows

    # -------------------------------------------------------- replay on option prices
    def option_replay(self, name, rd, qty, charges):
        """An OptionReplay for one underlying's replayed days (None, logged, when it cannot be set up)."""
        c = self.cfg
        listed = self.master.option_expiries(name)
        if not rd.replay_days or not listed:
            log.warning("OPTIONS %s: no %s; trades are not priced on options", name,
                        "replayed sessions" if listed else "listed option expiries in the instrument master")
            return None
        spot_c = self.master.spot(name)
        first = D.ist_from_epoch(rd.replay_days[0] * 86400).date()
        flag, expiries = D.replay_expiries(listed, first, self.cal)
        step = D.strike_step(self.master.option_strikes(name, listed[0], "CE"))
        days_back = max(0, (self.today - first).days)

        def why_not(r):
            return "API %s %s" % (r.kind, r.code) if r is not None else "API error"

        def rolling(day, flag_, code, strike, side):
            r = self.broker.rolling_option(spot_c.security_id, flag_, code, strike, "CALL" if side == "CE" else "PUT",
                                           day.isoformat(), (day + timedelta(days=1)).isoformat())
            if not r.ok:
                return None, why_not(r)
            return D.parse_rolling(r.data, side), "no bars"

        def listed_bars(expiry, strike, side):
            con = self.master.option(name, expiry, strike, side)
            if con is None:
                return None, "contract not in the instrument master"
            df, r = D.fetch_history(self.broker, con, "OPTIDX", days_back, self.today, self.clock.ts(), oi=False,
                                    interval=1)
            return (D.bars_dict(df, strike), "no bars") if df is not None else (None, why_not(r))

        def index_bars():
            df, r = D.fetch_history(self.broker, spot_c, "INDEX", days_back, self.today, self.clock.ts(), oi=False,
                                    interval=1)
            return (D.bars_dict(df), "no bars") if df is not None else (None, why_not(r))

        def progress(calls):
            log.info("OPTIONS %s: %d option-data calls so far", name, calls)

        past = [str(e) for e in expiries if e < self.today]
        log.info("OPTIONS %s: %s expiries, strikes every %g; past expiries assumed: %s; listed: %s", name, flag, step,
                 ", ".join(past) if past else "none needed", ", ".join(str(e) for e in listed[:4]))
        return OptionReplay(rd, expiries, flag, step, self.today, qty, rolling, listed_bars, index_bars,
                            lambda expiry, side: self.master.option_strikes(name, expiry, side), charges.round_trip,
                            float(c.VPIN_REPLAY_SLIPPAGE_PCT), 0.05,
                            max(1, int(c.VPIN_REPLAY_OPTION_CALLS) // max(1, len(c.UNDERLYINGS))), progress)

    @staticmethod
    def _fill_text(f, why):
        if f is None:
            return " | option not priced (%s)" % (why or "-")
        return " | option %s %g %s: %.2f -> %.2f, Rs %+.0f after Rs %.0f charges" % (
            f.side, f.strike, f.expiry, f.entry, f.exit, f.net, f.charges)

    @staticmethod
    def _rs(x):
        return "-" if x is None or not math.isfinite(x) else "%+.0f" % x

    @staticmethod
    def _rs_or_none(x):
        return "none" if x is None or not math.isfinite(x) else "Rs %+.0f" % x

    def log_option_result(self, name, trades, fills, days, qty):
        st = option_stats(trades, fills, days)
        why = option_reasons(fills)
        log.info("REPLAY %s options: %d of %d trades priced on the option%s", name, st["n"], len(trades),
                 " (not priced: %s)" % ", ".join("%s %d" % (w, k) for w, k in sorted(why.items(), key=lambda x: -x[1]))
                 if why else "")
        if not st["n"]:
            return
        got = [(t, f) for t, (f, _) in zip(trades, fills) if f is not None]
        prem = sum(f.entry for _, f in got) / len(got)
        log.info("REPLAY %s options: %d won (%.0f%%) after charges and slippage, net Rs %s = Rs %s a trade (SE %.0f); "
                 "avg win %s, avg loss %s, RR %s; average premium paid %.2f", name,
                 int(round(st["win"] * st["n"])), 100.0 * st["win"], self._rs(st["total"]), self._rs(st["exp"]),
                 st["se"] if math.isfinite(st["se"]) else 0.0, self._rs_or_none(st["avg_win"]),
                 self._rs_or_none(st["avg_loss"]),
                 "-" if not math.isfinite(st["rr"]) else "%.2f" % st["rr"], prem)
        est = sum(0.5 * t.points * f.qty - f.charges for t, f in got)
        log.info("REPLAY %s options vs the futures estimate of the same %d trades (0.5 delta, same charges): Rs %s vs "
                 "Rs %s; the difference (time decay, the option's real delta, slippage) is Rs %s = Rs %s a trade",
                 name, len(got), self._rs(st["total"]), self._rs(est), self._rs(st["total"] - est),
                 self._rs((st["total"] - est) / len(got)))

    def replay_contracts(self, name, opt, trades, fills, days):
        """The same trades on other strikes / expiries: what the option choice costs or saves."""
        c = self.cfg
        off, md = int(c.OPTION_STRIKE_OFFSET), max(1, int(c.OPTION_MIN_DAYS_TO_EXPIRY))

        def label(o, m):
            return "%s, expiry >= %d day%s" % ("ATM" if o == 0 else "%d ITM" % o, m, "" if m == 1 else "s")

        rows, seen = [("yours: " + label(off, md), fills)], {(off, md)}
        for o, m in ((0, md), (1, md), (2, md), (off, 3), (off, 7)):
            if (o, m) not in seen:
                seen.add((o, m))
                rows.append((label(o, m), opt.price_all(trades, o, m)))
        log.info("CONTRACT %s | %-30s | priced | win%% | avg win | avg loss |  RR  | Rs/trade (SE) |  net Rs | premium",
                 name, "option bought")
        for lab, fl in rows:
            st = option_stats(trades, fl, days)
            got = [f for f, _ in fl if f is not None]
            log.info("CONTRACT %s | %-30s | %6s | %4s | %7s | %8s | %4s | %13s | %7s | %7s", name, lab,
                     "%d/%d" % (st["n"], len(trades)), "-" if not st["n"] else "%.0f" % (100.0 * st["win"]),
                     self._rs(st["avg_win"]), self._rs(st["avg_loss"]),
                     "-" if not math.isfinite(st["rr"]) else "%.2f" % st["rr"],
                     "%s (%s)" % (self._rs(st["exp"]), "-" if not math.isfinite(st["se"]) else "%.0f" % st["se"]),
                     self._rs(st["total"]), "%.1f" % (sum(f.entry for f in got) / len(got)) if got else "-")
        why = ["%s: %s" % (lab, ", ".join("%s %d" % (w, k) for w, k in sorted(r.items(), key=lambda x: -x[1])))
               for lab, r in ((lab, option_reasons(fl)) for lab, fl in rows) if r]
        if why:
            log.info("CONTRACT %s not priced: %s", name, "; ".join(why))
        log.info("CONTRACT %s: the same trades and exit times, only the option differs. In the money: more delta and "
                 "less time value to lose, but a bigger premium at risk. A later expiry: slower decay, but less gamma. "
                 "Either can have a wider spread. Compare rows with about the same number priced.", name)

    def replay_optgrid(self, name, opt, rows, base_fills, days):
        """The GRID rows again, in rupees on the option you trade (after charges and slippage)."""
        c = self.cfg
        off, md = int(c.OPTION_STRIKE_OFFSET), max(1, int(c.OPTION_MIN_DAYS_TO_EXPIRY))
        log.info("OPTGRID %s | %-40s | priced | win%% | avg win | avg loss |  RR  | Rs/trade (SE) |  net Rs | 1st half | "
                 "2nd half", name, "rule")
        for k, (rule, tr, _) in enumerate(rows):
            fl = base_fills if k == 0 else opt.price_all(tr, off, md)
            st = option_stats(tr, fl, days)
            log.info("OPTGRID %s | %-40s | %6s | %4s | %7s | %8s | %4s | %13s | %7s | %8s | %8s", name, rule.name,
                     "%d/%d" % (st["n"], len(tr)), "-" if not st["n"] else "%.0f" % (100.0 * st["win"]),
                     self._rs(st["avg_win"]), self._rs(st["avg_loss"]),
                     "-" if not math.isfinite(st["rr"]) else "%.2f" % st["rr"],
                     "%s (%s)" % (self._rs(st["exp"]), "-" if not math.isfinite(st["se"]) else "%.0f" % st["se"]),
                     self._rs(st["total"]), self._rs(st["half1"]), self._rs(st["half2"]))
        log.info("OPTGRID %s: rupees on %s, expiry >= %d day%s, after charges and slippage; trust a row only when "
                 "nearly all its trades are priced and it wins in both halves.", name, self._strike_text(), md,
                 "" if md == 1 else "s")

    def log_option_checks(self, name, opt):
        for day, code, side, ts, strike, prem, iv, spot, exp, days in opt.checks:
            left = (D.epoch_from_ist(D.at(exp, "15:30")) - ts) / 86400.0
            log.info("OPTCHECK %s %s %s %s expiry %d at %s: strike %g, premium %.2f, IV %.1f%%, spot %.2f -> about "
                     "%.1f days to expiry implied; assumed %s (%.1f days)", name, day, opt.flag, side, code, vp_hhmm(ts),
                     strike, prem, iv, spot, days, exp, left)
        med, n, ok = expiry_code_verdict(opt.checks, opt.flag)
        if not n:
            return
        if ok:
            log.info("OPTCHECK %s: implied minus assumed days to expiry, median %+.1f over %d check%s: the expiry codes "
                     "look right (weekends and holidays count, so a day or two either way is normal).", name, med, n,
                     "" if n == 1 else "s")
        else:
            log.warning("OPTCHECK %s: the option prices imply about %.0f days %s expiry than the contracts assumed "
                        "(median over %d check%s). Dhan's expiry codes do not match the replay's mapping (1 = the "
                        "nearest expiry), so the option results above are for other contracts: do not use them, and "
                        "send this log.", name, abs(med), "further from" if med > 0 else "nearer to", n,
                        "" if n == 1 else "s")

    def load_expiries(self):
        md = max(1, int(self.cfg.OPTION_MIN_DAYS_TO_EXPIRY))
        for us in self.u.values():
            r = self.broker.expiry_list(us.spot.security_id, "IDX_I")
            if r.ok:
                us.expiry = D.choose_expiry(r.data, self.today, md)
                if us.expiry is None:
                    log.warning("%s option expiry: none at least %d day%s away (listed: %s)", us.name, md,
                                "" if md == 1 else "s", ", ".join(str(x)[:10] for x in list(r.data or [])[:4]) or "none")
                    continue
            log.info("%s option expiry: %s %s", us.name, us.expiry, "" if r.ok else r.short())

    # --------------------------------------------------------- restart rebuild
    def rebuild_state(self):
        c = self.cfg
        r = self.broker.order_list()
        if not r.ok:
            log.error("Order book unavailable for state rebuild: %s", r.short())
            return
        orders = r.data or []
        ours = [o for o in orders if str(o.get("correlationId") or "").startswith(c.TAG_PREFIX + "-")]

        def kind(o):
            parts = str(o.get("correlationId")).split("-")
            return parts[1][:1] if len(parts) > 1 and parts[1] else ""

        def num(o):
            parts = str(o.get("correlationId")).split("-")
            try:
                return int(parts[1][1:])
            except (IndexError, ValueError):
                return 0

        def filled(o):
            try:
                return int(float(o.get("filledQty") or 0))
            except (TypeError, ValueError):
                return 0

        entries = [o for o in ours if kind(o) == "E" and o.get("transactionType") == "BUY" and filled(o) > 0]
        self.risk.entries = len({num(o) for o in entries})
        sids = {str(o.get("securityId")) for o in entries}
        for o in ours:
            if filled(o) > 0:
                tv = filled(o) * float(o.get("averageTradedPrice") or 0)
                self.risk.charges += self.charges.order(str(o.get("transactionType")), tv)
        for o in orders:
            if str(o.get("securityId")) in sids and o.get("transactionType") == "SELL" and filled(o) > 0:
                ts = self._order_ts(o)
                if ts:
                    self.risk.last_exit_ts = max(self.risk.last_exit_ts, ts)
        pr = self.broker.positions()
        if not pr.ok:
            log.error("Positions unavailable for state rebuild: %s", pr.short())
            return
        open_pos = []
        for p in pr.data or []:
            sid = str(p.get("securityId"))
            if sid not in sids:
                continue
            try:
                self.risk.realized_gross += float(p.get("realizedProfit") or 0)
            except (TypeError, ValueError):
                pass
            if int(float(p.get("netQty") or 0)) > 0:
                open_pos.append(p)
        log.info("REBUILD: entries today=%d, realised gross=%.2f, est. charges=%.2f, last exit=%s, open=%d",
                 self.risk.entries, self.risk.realized_gross, self.risk.charges,
                 D.ist_from_epoch(self.risk.last_exit_ts) if self.risk.last_exit_ts else "-", len(open_pos))
        if open_pos:
            self.adopt_position(open_pos[0], ours, num)
        if self.risk.loss_cap_hit():
            self.risk.halt("daily loss cap already reached before restart")

    @staticmethod
    def _order_ts(o):
        for k in ("exchangeTime", "updateTime", "createTime"):
            s = str(o.get(k) or "")
            try:
                return D.epoch_from_ist(datetime.strptime(s[:19], "%Y-%m-%d %H:%M:%S"))
            except ValueError:
                continue
        return 0.0

    def adopt_position(self, p, ours, num):
        c = self.cfg
        sid = str(p.get("securityId"))
        contract = self.master.by_security(sid)
        if contract is None or contract.option_type not in ("CE", "PE"):
            log.error("Open position %s is not a known index option; not adopting", sid)
            return
        qty = int(float(p.get("netQty")))
        entry = float(p.get("buyAvg") or p.get("costPrice") or 0)
        mine = [o for o in ours if str(o.get("securityId")) == sid]
        no = max([num(o) for o in mine] or [self.risk.entries or 1])
        buys = [self._order_ts(o) for o in mine if o.get("transactionType") == "BUY"]
        pos = Position(no, contract.underlying, 1 if contract.option_type == "CE" else -1, contract, qty, entry,
                       max(buys) if buys and max(buys) else self.clock.ts(), high_water=entry, adopted=True)
        if self._adopt_super_order(pos, sid):
            self.position = pos
            return
        live_sl = [o for o in mine if o.get("transactionType") == "SELL" and o.get("orderStatus") in
                   ("PENDING", "TRIGGERED", "TRANSIT", "PART_TRADED")
                   and o.get("orderType") in ("STOP_LOSS", "STOP_LOSS_MARKET")]
        if live_sl:
            o = sorted(live_sl, key=self._order_ts)[-1]
            pos.sl_order_id = str(o.get("orderId"))
            pos.sl_trigger = float(o.get("triggerPrice") or 0)
            pos.sl_limit = float(o.get("price") or 0)
            pos.be_done = pos.sl_trigger >= entry
            log.info("ADOPTED %s qty=%d entry=%.2f with live stop %s trigger=%.2f", contract.symbol, qty, entry,
                     pos.sl_order_id, pos.sl_trigger)
        else:
            trig, dist, note = self.risk.initial_stop(entry, qty, contract.tick_size)
            if trig is None:
                trig = D.round_tick(entry * (1 - c.SL_MIN_PCT / 100.0), contract.tick_size, "up")
            pos.sl_trigger = trig
            res = self.om.place_stop(pos)
            log.warning("ADOPTED %s qty=%d entry=%.2f without a live stop -> placed stop %.2f: %s",
                        contract.symbol, qty, entry, trig, res)
            if res != "OK":
                self.position = pos
                self.close_position("no exchange stop possible after restart (%s)" % res)
                return
        self.position = pos

    def _adopt_super_order(self, pos, sid):
        """In SUPER_ORDER mode the stop is a Super Order leg: adopt it instead of adding a second stop."""
        if str(self.cfg.STOP_MODE).upper() != "SUPER_ORDER":
            return False
        r = self.broker.super_order_list()
        if not r.ok or not isinstance(r.data, list):
            return False
        for so in r.data:
            if str(so.get("securityId")) != sid or \
                    not str(so.get("correlationId") or "").startswith(self.cfg.TAG_PREFIX + "-"):
                continue
            legs = {leg.get("legName"): leg for leg in (so.get("legDetails") or [])}
            sl = legs.get("STOP_LOSS_LEG") or {}
            if sl.get("orderStatus") in ("PENDING", "TRIGGERED", "TRANSIT", "PART_TRADED"):
                pos.mode = "SUPER_ORDER"
                pos.entry_order_id = pos.sl_order_id = str(so.get("orderId"))
                pos.sl_trigger = pos.sl_limit = float(sl.get("price") or sl.get("triggerPrice") or 0)
                pos.be_done = pos.sl_trigger >= pos.entry_price
                log.info("ADOPTED %s qty=%d entry=%.2f with Super Order %s stop leg %.2f", pos.contract.symbol,
                         pos.qty, pos.entry_price, pos.sl_order_id, pos.sl_trigger)
                return True
        return False

    # ------------------------------------------------------------------ feeds
    def start_feeds(self):
        c = self.cfg
        for us in self.u.values():
            self.live.register(us.fut.security_id, "NSE_FNO", flow=True)
            self.live.register(us.spot.security_id, "IDX_I", flow=False)
        self.mfeed = MarketFeed(self.client_id, self.token, self.live, c, self.market_open)
        for us in self.u.values():
            self.mfeed.subscribe("NSE_FNO", us.fut.security_id, REQ_FULL)
            self.mfeed.subscribe("IDX_I", us.spot.security_id, REQ_TICKER)
        if self.position is not None:
            self.subscribe_option(self.position.contract)
        self.mfeed.start()
        if c.USE_20_LEVEL_DEPTH:
            self.dfeed = Depth20Feed(self.client_id, self.token, self.live, c, self.market_open)
            for us in self.u.values():
                self.dfeed.subscribe("NSE_FNO", us.fut.security_id, 23)
            self.dfeed.start()
        self.live.start_sampler()

    def subscribe_option(self, contract):
        self.live.register(contract.security_id, "NSE_FNO", flow=False)
        if self.mfeed is not None:
            self.mfeed.subscribe("NSE_FNO", contract.security_id, REQ_FULL)

    # ------------------------------------------------------------------- loop
    def loop(self):
        c = self.cfg
        nb = (math.floor(self.clock.ts() / 300.0) + 1) * 300
        while not self.stop_flag:
            ts = self.clock.ts()
            now = self.clock.now()
            try:
                if self.position is not None:
                    self.manage_position(ts, now)
                if nb - c.KILL_SWITCH_REFRESH_LEAD_SECONDS <= ts < nb and self.ks_refreshed < nb - 300:
                    self.refresh_kill_switches()
                if ts >= nb + c.EVAL_DELAY_SECONDS:
                    b, nb = nb, (math.floor(ts / 300.0) + 1) * 300
                    if ts - b < 60:
                        self.on_candle(b)
                    else:
                        log.warning("Skipped stale candle boundary %s", D.ist_from_epoch(b))
                self.periodic(ts, now)
            except Exception as e:
                log.exception("Loop error (continuing): %s", e)
                time.sleep(1.0)
            if now >= self.t(c.EOD_SUMMARY_TIME) and not self.eod_done and self.position is None:
                self.eod_summary()
                break
            if now >= self.t(c.SESSION_END):
                break
            time.sleep(c.LOOP_SLEEP_SECONDS)
        if not self.eod_done:
            self.eod_summary()

    def periodic(self, ts, now):
        c = self.cfg
        if self.last_reconcile_b and ts >= self.last_reconcile_b + c.RECONCILE_DELAY_SECONDS:
            b = self.last_reconcile_b
            self.last_reconcile_b = 0
            if self.position is None or self.position.status == "OPEN":
                self.reconcile_history(b)
        if ts - self.last_health >= 300:
            self.last_health = ts
            parts = []
            for us in self.u.values():
                sf = self.live.snapshot(us.fut.security_id) or {}
                ss = self.live.snapshot(us.spot.security_id) or {}
                parts.append("%s fut pk=%s spot pk=%s" % (us.name, sf.get("packets"), ss.get("packets")))
            log.info("HEALTH feed=%s depth20=%s ltt_offset=%s | %s | api calls %s",
                     "up" if self.live.feed_connected else "DOWN", "on" if self.live.depth20_ok else "off(5-level)",
                     self.live.ltt_offset, "; ".join(parts), self.broker.calls if self.broker else {})
        if not self.closed_checked and now >= self.t(c.NO_DATA_CLOSED_AFTER):
            self.closed_checked = True
            got = any((self.live.snapshot(us.fut.security_id) or {}).get("packets") for us in self.u.values())
            todays = any(len(us.fut_store.today_rows(self.today)) for us in self.u.values())
            if not got and not todays:
                log.warning("No futures ticks and no candles by %s: treating the market as closed today.",
                            c.NO_DATA_CLOSED_AFTER)
                self.stop_flag = True
        if self.live.fatal and not self.risk.halted:
            self.risk.halt("market feed fatal disconnect %s" % self.live.fatal)
        if self.broker is not None and self.broker.auth_failed and not self.risk.halted:
            self.risk.halt("Dhan authentication failed (token expired?)")

    # ------------------------------------------------------------- per candle
    def on_candle(self, b):
        c = self.cfg
        start = b - 300
        bt = D.ist_from_epoch(b)
        if bt <= self.t(c.SESSION_START) or bt > self.t(c.SESSION_END):
            return
        t0 = time.time()
        evals = {name: self.evaluate(us, start) for name, us in self.u.items()}

        # exit rule on the open position's index
        if self.position is not None and self.position.status == "OPEN":
            us = self.u.get(self.position.underlying)
            ev = evals.get(self.position.underlying)
            if us is not None and ev is not None and ev.data_ok:
                hit, e9 = S.ema_exit(us.spot_store.closes(), self.position.direction, c.PRICE_EMA_PERIOD,
                                     c.EMA_EXIT_MODE)
                if hit:
                    self.close_position("signal exit: %s closed %s EMA9 %.2f" % (
                        us.name, "below" if self.position.direction > 0 else "above", e9))
                elif self.use_vpin and c.VPIN_EXIT_ON_FLOW_FLIP and vpin_flow_against(
                        us.vpin, self.position.direction, c.VPIN_FLOW_MIN):
                    self.close_position("flow exit: %s net flow %+.2f over the last %d VPIN buckets" % (
                        us.name, us.vpin.flow, c.VPIN_FLOW_BUCKETS))

        enabled, why = self.check_kill_switches()
        if not enabled and self.position is not None:
            self.close_position("kill switch: %s" % why)

        block = self.risk.entry_block_reason(b, bt.strftime("%H:%M"), 1 if self.position is not None else 0)
        if not block and not enabled:
            block = "kill switch: %s" % why
        if not block and self.use_kronos and (self.gate is None or not self.gate.ready):
            block = "Kronos unavailable: %s" % (self.gate.error if self.gate else "not loaded")
        if not block and self.broker.auth_failed:
            block = "Dhan auth failed"

        cands = [ev for ev in evals.values() if ev.aligned]
        sigs = [s for s in self.signals if s != "S4"]
        for ev in evals.values():
            if not ev.aligned:
                ev.decision = "NO TRADE"
                ev.skip = ev.skip or ("%s no signal" % sigs[0] if len(sigs) == 1 else
                                      "%s not aligned" % "+".join(sigs))
        winner = None
        passed = []
        if cands:
            if block:
                for ev in cands:
                    ev.decision, ev.skip = "SKIP", block
            elif not self.use_kronos:
                for ev in cands:
                    ev.gate = None
                passed = list(cands)
            if not block and self.use_kronos:
                for ev in cands:
                    us = self.u[ev.name]
                    us.counts["kronos_run"] += 1
                    if ev.direction == 0:            # Kronos-only variant: Kronos picks the side
                        ev.direction, ev.gate = self.gate.evaluate_either(us.fut_store)
                    else:
                        ev.gate = self.gate.evaluate(us.fut_store, ev.direction)
                    if ev.gate.passed:
                        us.counts["kronos_pass"] += 1
                    else:
                        ev.decision, ev.skip = "SKIP", "Kronos: %s" % ev.gate.reason
                passed = [ev for ev in cands if ev.gate is not None and ev.gate.passed]
            if not block and passed:
                order = {n: i for i, n in enumerate(c.TIE_BREAK_ORDER)}
                passed.sort(key=lambda e: (-(e.gate.agree if e.gate is not None else 0), -self._vpin_pct(e),
                                           order.get(e.name, 99)))
                winner = passed[0]
                for ev in passed[1:]:
                    if winner.gate is not None:
                        why = "other index won (Kronos %s vs %s)" % (ev.gate.votes(), winner.gate.votes())
                    elif self.use_vpin:
                        why = "other index won (VPIN pct %.0f vs %.0f)" % (self._vpin_pct(ev), self._vpin_pct(winner))
                    else:
                        why = "other index won (tie-break order)"
                    ev.decision, ev.skip = "SKIP", why
        if winner is not None:
            ok, note = self.try_enter(winner)
            winner.decision = ("ENTER %s" % ("CE" if winner.direction > 0 else "PE")) if ok else "SKIP"
            winner.skip = "" if ok else note
        for ev in evals.values():
            self.log_candle(bt, ev)
        log.info("candle %s processed in %.2fs", bt.strftime("%H:%M"), time.time() - t0)
        self.last_reconcile_b = b

    def evaluate(self, us, start):
        c = self.cfg
        us.counts["candles"] += 1
        fut = self.live.close_candle(us.fut.security_id, start)
        spot = self.live.close_candle(us.spot.security_id, start)
        ev = CandleEval(us.name, S.Signal(), S.Signal(), S.Signal())
        ev.s5 = S.Signal()
        # candles built from ticks (official history replaces them ~40 s later)
        if spot and spot.get("present"):
            us.spot_store.upsert(start, spot["open"], spot["high"], spot["low"], spot["close"], 0, None, "tick")
        oi = (fut or {}).get("oi") or None
        if fut and fut.get("present"):
            if not oi:
                oi = self._quote_oi(us)      # OI snapshot from Market Quote at the close
            us.fut_store.upsert(start, fut["open"], fut["high"], fut["low"], fut["close"], fut["volume"], oi, "tick")
        if self.use_vpin and us.min_store is not None:      # 1-minute bars of this candle (and late ticks of the last)
            for m in self.live.minute_bars(us.fut.security_id, start - 300, start + 300):
                us.min_store.upsert(m["start"], m["open"], m["high"], m["low"], m["close"], m["volume"], None, "tick")
        if self._missing(us, start):         # feed gap / late start: fill older gaps from history
            self.reconcile_history(start, quick=True, only=us)
        if not us.spot_store.has(start) or not us.fut_store.has(start):
            ev.data_ok = False
            ev.skip = "candle data unavailable"
            return ev
        if self._missing(us, start):
            ev.data_ok = False
            ev.skip = "history gap before this candle"
            return ev
        fclose = us.fut_store.closes()
        ev.s1 = S.s1_oi(fclose, us.fut_store.ois(), c.OI_EMA_PERIOD, c.OI_CROSS_LOOKBACK)
        ev.s2 = S.s2_price(us.spot_store.closes(), c.PRICE_EMA_PERIOD, c.PRICE_CROSS_LOOKBACK, c.WHIPSAW_WINDOW,
                           c.WHIPSAW_MAX_CROSSES)
        vwap = (fut or {}).get("atp") or D.session_vwap(us.fut_store, self.today)
        ev.s3 = S.s3_orderflow(fut, float(fclose[-1]), vwap, c.DELTA_MIN_FRACTION, c.IMBALANCE_BULL,
                               c.IMBALANCE_BEAR, c.MAX_FEED_GAP_SECONDS, c.MIN_DEPTH_SAMPLES)
        if self.scalp or self.atr_filters:
            us.atr = ev.atr = self._atr(us)
        if self.use_vpin:
            us.vpin = self.vpin_now(us, start + 300)
            ev.s5 = s5_vpin(us.vpin, c.VPIN_CDF_MIN, c.VPIN_FLOW_MIN)
            if c.VPIN_VWAP_FILTER:
                ev.s5 = s5_vwap_filter(ev.s5, float(fclose[-1]), vwap)
            if self.filters:
                qty = us.fut.lot_size * int(c.LOTS)
                cost = cost_points(self.charges.round_trip(100.0 * qty, 100.0 * qty), max(1, qty), float(fclose[-1]))
                ev.s5 = s5_entry_filters(ev.s5, float(fclose[-1]), vwap, ev.atr, self._oi_at(us, start),
                                         self._oi_at(us, start - 900), cost, float(c.VPIN_MAX_VWAP_ATR),
                                         bool(c.VPIN_OI_CONFIRM), float(c.VPIN_MAX_COST_ATR))
        for key, sig in (("s1", ev.s1), ("s2", ev.s2), ("s3", ev.s3), ("s5", ev.s5)):
            if sig.direction > 0:
                us.counts[key + "+"] += 1
            elif sig.direction < 0:
                us.counts[key + "-"] += 1
        need = [sig for key, sig in (("S1", ev.s1), ("S2", ev.s2), ("S3", ev.s3), ("S5", ev.s5))
                if key in self.signals]
        if need:
            d = need[0].direction
            ev.aligned = d != 0 and all(sig.direction == d for sig in need)
            ev.direction = d if ev.aligned else 0
        else:                                    # Kronos only: every complete candle is a candidate
            ev.aligned, ev.direction = True, 0
        if ev.aligned:
            us.counts["aligned"] += 1
        return ev

    @staticmethod
    def _oi_at(us, start):
        """Futures OI of the 5-minute candle that starts at `start` (its close), NaN if unknown."""
        if not us.fut_store.has(start):
            return float("nan")
        try:
            v = float(us.fut_store.df.at[int(start), "oi"])
        except (TypeError, ValueError, KeyError):
            return float("nan")
        return v if math.isfinite(v) and v > 0 else float("nan")

    def _atr(self, us):
        """ATR(SCALP_ATR_PERIOD) of the futures' 5-minute candles, the last one included."""
        df = us.fut_store.df
        if df is None or not len(df):
            return float("nan")
        a = S.candle_atr(df.index.to_numpy(dtype=np.int64), df["high"].to_numpy(dtype=float),
                         df["low"].to_numpy(dtype=float), df["close"].to_numpy(dtype=float), self.cfg.SCALP_ATR_PERIOD)
        return float(a[-1]) if len(a) else float("nan")

    @staticmethod
    def _vpin_pct(ev):
        cdf = (ev.s5.values if ev.s5 is not None else {}).get("cdf")
        return cdf * 100.0 if cdf is not None and math.isfinite(cdf) else 0.0

    def _needs_prev(self, start):
        return D.ist_from_epoch(start).time() > D.parse_hhmm(self.cfg.SESSION_START)

    def _missing(self, us, start):
        """True if this candle, or the one before it (except at the session open), is not in a store."""
        for store in (us.spot_store, us.fut_store):
            if not store.has(start) or (self._needs_prev(start) and not store.has(start - 300)):
                return True
        return False

    def _quote_oi(self, us):
        r = self.broker.quote("NSE_FNO", [us.fut.security_id])
        if r.ok and us.fut.security_id in (r.data or {}):
            try:
                return float(r.data[us.fut.security_id].get("oi") or 0) or None
            except (TypeError, ValueError):
                return None
        return None

    def reconcile_history(self, b, quick=False, only=None):
        """Replace tick-built candles with the official ones from the history API (candles before `b`)."""
        for us in ([only] if only is not None else list(self.u.values())):
            for contract, store, instr, oi in ((us.fut, us.fut_store, "FUTIDX", True),
                                               (us.spot, us.spot_store, "INDEX", False)):
                df, r = D.fetch_history(self.broker, contract, instr, 1 if quick else 3, self.today,
                                        self.clock.ts(), oi=oi)
                if df is not None and len(df):
                    store.merge_api(df[df.index < b])
                elif r is not None and not r.ok:
                    log.warning("history refresh %s: %s", contract.symbol, r.short())
            if self.use_vpin and not quick and us.min_store is not None:
                df, r = D.fetch_history(self.broker, us.fut, "FUTIDX", 0, self.today, self.clock.ts(), oi=False,
                                        interval=1)
                if df is not None and len(df):
                    us.min_store.merge_api(df[df.index < b])
                elif r is not None and not r.ok:
                    log.warning("history refresh %s 1-minute: %s", us.fut.symbol, r.short())

    def log_candle(self, bt, ev):
        s1, s2, s3 = ev.s1.values, ev.s2.values, ev.s3.values
        g = ev.gate
        vp = ""
        if self.use_vpin and ev.s5 is not None:
            v = ev.s5.values
            cdf = v.get("cdf")
            vp = " | VPIN=%s pct=%s flow=%s S5=%+d(%s)" % (
                fmt(v.get("vpin"), 3), fmt(cdf * 100 if cdf is not None else None, 0), fmt(v.get("flow")),
                ev.s5.direction, ev.s5.reason)
        if self.scalp or self.atr_filters:
            vp += " | ATR=%s" % fmt(ev.atr)
        log.info("CANDLE %s %-9s | OI=%s OI_EMA=%s S1=%+d(%s) | close=%s EMA9=%s S2=%+d(%s) | delta=%s vol=%s "
                 "imb=%s[%s] VWAP=%s fut=%s S3=%+d(%s)%s | KRONOS votes=%s median=%s%% (%ss) | DECISION=%s | skip=%s",
                 bt.strftime("%H:%M"), ev.name, fmt(s1.get("oi"), 0), fmt(s1.get("oi_ema"), 0), ev.s1.direction,
                 ev.s1.reason, fmt(s2.get("close")), fmt(s2.get("ema9")), ev.s2.direction, ev.s2.reason,
                 fmt(s3.get("delta"), 0), fmt(s3.get("volume"), 0), fmt(s3.get("imbalance"), 3),
                 s3.get("depth_src") or "-", fmt(s3.get("vwap")), fmt(s3.get("fut_close")), ev.s3.direction,
                 ev.s3.reason, vp, g.votes() if g else "-", fmt(g.median_move_pct, 3) if g and g.ran else "-",
                 fmt(g.elapsed, 1) if g else "-", ev.decision, ev.skip or "-")

    # ------------------------------------------------------------------ entry
    def _scalp_backstop_need(self, us, leg):
        """Scalp mode: the option premium the futures stop is expected to cost (delta x SCALP_STOP_ATR x ATR),
        times SCALP_BACKSTOP_BUFFER; an exchange stop at least this wide sits beyond the real exit. None when
        not in scalp mode or it is switched off. Delta from the option chain's greeks, else an estimate."""
        c = self.cfg
        buf = float(c.SCALP_BACKSTOP_BUFFER or 0)
        if not self.scalp or buf <= 0 or not us.atr > 0 or not float(c.SCALP_STOP_ATR or 0) > 0:
            return None
        delta = None
        g = (leg or {}).get("greeks") if isinstance(leg, dict) else None
        if isinstance(g, dict):
            try:
                delta = abs(float(g.get("delta")))
            except (TypeError, ValueError):
                delta = None
        if not delta or not 0.02 <= delta <= 1.0:
            delta = min(0.5 + 0.1 * max(int(c.OPTION_STRIKE_OFFSET), 0), 0.9)
        return delta * float(c.SCALP_STOP_ATR) * float(us.atr) * buf

    def try_enter(self, ev):
        c = self.cfg
        us = self.u[ev.name]
        side = "CE" if ev.direction > 0 else "PE"
        if self.scalp and not us.atr > 0:
            return False, "scalp: no ATR(%d) of the futures candles" % int(c.SCALP_ATR_PERIOD)
        if us.expiry is None:
            self.load_expiries()
            if us.expiry is None:
                return False, "no option expiry available"
        r = self.broker.option_chain(us.spot.security_id, "IDX_I", us.expiry.isoformat())
        if not r.ok:
            return False, "option chain: %s" % r.short()
        pick = D.pick_strike(r.data, side, c.OPTION_STRIKE_OFFSET)
        if pick is None:
            return False, "option chain empty" if D.pick_atm(r.data) is None else \
                "option chain has no strike %d in the money" % int(c.OPTION_STRIKE_OFFSET)
        spot, strike, leg = pick
        sid = str(leg.get("security_id") or "")
        contract = self.master.by_security(sid) if sid else None
        if contract is None:
            contract = self.master.option(us.name, us.expiry, strike, side)
        if contract is None or contract.option_type != side or contract.expiry != us.expiry \
                or abs(contract.strike - strike) > 1e-6 or contract.underlying != us.name:
            return False, "%s %s %s not matched in instrument master (chain id %s)" % (
                "ATM" if not int(c.OPTION_STRIKE_OFFSET) else "%d ITM" % int(c.OPTION_STRIKE_OFFSET), strike, side, sid)
        qty = contract.lot_size * int(c.LOTS)
        if qty <= 0:
            return False, "lot size missing"
        ltp, bid, ask = self.om.quote(contract, max_age=1.0)
        if not ltp or not bid or not ask or ask <= 0:
            return False, "no live quote for %s" % contract.symbol
        spread_pct = (ask - bid) / ltp * 100.0
        if spread_pct > c.MAX_SPREAD_PCT:
            return False, "spread %.2f%% > %.2f%% (bid %.2f ask %.2f)" % (spread_pct, c.MAX_SPREAD_PCT, bid, ask)
        est_rt = self.charges.round_trip(ask * qty, ask * qty)
        sl_floor = self._scalp_backstop_need(us, leg)
        trig, dist, note = self.risk.initial_stop(ask, qty, contract.tick_size, est_rt, min_dist=sl_floor)
        if trig is None:
            return False, note
        fr = self.broker.fund_limits()
        avail = self._available(fr.data) if fr.ok else None
        need = ask * qty * (1 + c.FUNDS_BUFFER_PCT / 100.0) + est_rt
        net = self.om.net_qty(contract.security_id, any_product=True, read_in_dry_run=True)
        problem = ""
        if avail is None:
            problem = "funds unavailable: %s" % (fr.short() if not fr.ok else "no balance field")
        elif avail < need:
            problem = "insufficient funds %.0f < %.0f" % (avail, need)
        elif net is None:
            problem = "positions unavailable"
        elif net != 0:
            problem = "existing position in %s (net %d)" % (contract.symbol, net)
        if problem:
            if not self.dry:
                return False, problem
            log.info("[DRY_RUN] pre-entry check would block a live entry (%s); simulating anyway", problem)
        log.info("ENTRY %s %s %s strike=%s spot=%.2f ltp=%.2f bid=%.2f ask=%.2f spread=%.2f%% qty=%d plan:%s",
                 ev.name, side, contract.symbol, strike, spot, ltp, bid, ask, spread_pct, qty, note)
        self.subscribe_option(contract)
        no = self.risk.entries + 1

        def sl_fn(px):
            t2, _, n2 = self.risk.initial_stop(px, qty, contract.tick_size, self.charges.round_trip(px * qty, px * qty),
                                               min_dist=sl_floor)
            return t2, n2

        pos, note = self.om.enter(no, ev.name, ev.direction, contract, ask, qty, sl_fn)
        if pos is None:
            return False, note
        self.risk.entries += 1
        us.counts["entries"] += 1
        self.risk.charges += self.charges.order("BUY", pos.entry_price * pos.qty)
        self.position = pos
        trig, dist, snote = self.risk.initial_stop(pos.entry_price, pos.qty, contract.tick_size,
                                                    self.charges.order("SELL", pos.entry_price * pos.qty),
                                                    min_dist=sl_floor)
        if trig is None:
            log.error("Stop not computable after fill (%s): exiting immediately", snote)
            self.close_position("risk budget exhausted after fill")
            return False, snote
        pos.sl_trigger = trig
        res = self.om.place_stop(pos)
        if res != "OK":
            self.close_position("exchange stop-loss %s" % res)
            return False, "stop %s" % res
        log.info("POSITION OPEN #%d %s %s qty=%d entry=%.2f SL=%.2f (limit %.2f) %s", pos.no, ev.name,
                 contract.symbol, pos.qty, pos.entry_price, pos.sl_trigger, pos.sl_limit, snote)
        if self.scalp and not self.scalp_start(pos, us):
            log.warning("SCALP #%d: no fresh futures price yet; the levels are set as soon as one arrives (the "
                        "exchange stop protects the position meanwhile)", pos.no)
        return True, "filled @ %.2f" % pos.entry_price

    # ------------------------------------------------------------- management
    def manage_position(self, ts, now):
        c = self.cfg
        pos = self.position
        if pos.status == "EXITING":
            if ts - self.last_exit_try >= 10:
                self.close_position(pos.exit_reason or "retry exit")
            return
        q = self.live.quote(pos.contract.security_id)
        ltp = bid = None
        if q is not None and q[3] <= 5:
            ltp, bid = q[0], q[1]
        elif ts - self.last_rest_quote >= 3:
            self.last_rest_quote = ts
            ltp, bid, _ = self.om.quote(pos.contract)
        if ltp:
            pos.high_water = max(pos.high_water, ltp)
        near_stop = ltp is not None and ltp <= pos.sl_trigger * 1.02
        if ts - pos.last_poll_ts >= (0.5 if near_stop else c.STOP_POLL_SECONDS):
            pos.last_poll_ts = ts
            st = self.om.poll_stop(pos)
            if st == "STOPPED":
                self.on_closed(pos, "stop-loss hit")
                return
            if st == "TRIGGERED":
                if not pos.triggered_ts:
                    pos.triggered_ts = ts
                    log.warning("Stop %s triggered (ltp %s, limit %.2f): waiting %ss for the fill",
                                pos.sl_order_id, fmt(ltp), pos.sl_limit, c.STOP_TRIGGER_GRACE_SECONDS)
                elif ts - pos.triggered_ts >= c.STOP_TRIGGER_GRACE_SECONDS:
                    self.close_position("stop triggered but its limit %.2f did not fill" % pos.sl_limit)
                    return
            else:
                pos.triggered_ts = 0.0
            if st == "MISSING":
                net = self.om.net_qty(pos.contract.security_id)
                if net is not None and net <= 0:
                    self.on_closed(pos, "position closed outside the strategy")
                    return
                log.error("Stop order missing while position open: re-placing")
                res = self.om.place_stop(pos)
                if res != "OK":
                    self.close_position("stop could not be re-placed (%s)" % res)
                    return
        if now >= self.t(c.SQUARE_OFF_TIME):
            self.close_position("EOD square-off %s" % c.SQUARE_OFF_TIME)
            return
        if self.scalp:
            why = self.scalp_check(pos, ts)
            if why:
                self.close_position(why)
                return
        if ltp:
            mtm = (ltp - pos.entry_price) * pos.qty
            if self.risk.loss_cap_hit(mtm, self.charges.order("SELL", ltp * pos.qty)):
                self.risk.halt("daily loss cap Rs %.0f hit (realised %.0f, open MTM %.0f)" % (
                    c.DAILY_LOSS_CAP, self.risk.realized_net(), mtm))
                self.close_position("daily loss cap")
                return
            new_sl, be, note = trailing_stop(pos.entry_price, pos.high_water, ltp, pos.sl_trigger, pos.be_done, c,
                                             pos.tick)
            if new_sl is None or new_sl <= pos.sl_trigger:
                pos.be_done = be
            elif ts - pos.last_modify_ts >= c.MIN_MODIFY_INTERVAL_SECONDS:
                pos.last_modify_ts = ts
                old = pos.sl_trigger
                if self.om.modify_stop(pos, new_sl):
                    pos.be_done = be
                    log.info("SL %.2f -> %.2f (%s) ltp=%.2f high=%.2f", old, new_sl, note, ltp, pos.high_water)
        if not self.dry and ts - self.last_pos_check >= c.POSITION_RECONCILE_SECONDS:
            self.last_pos_check = ts
            net = self.om.net_qty(pos.contract.security_id)
            if net is not None and net <= 0 and self.position is pos:
                st = self.om.poll_stop(pos)
                self.on_closed(pos, "stop-loss hit" if st == "STOPPED" else "position closed outside the strategy")

    # ------------------------------------------------------------ scalp exits
    def scalp_start(self, pos, us):
        """Set the trade's futures target / stop / time stop (SCALP_MODE) from a fresh futures price.
        Returns False (manage_position retries) while there is no fresh price or no ATR."""
        c = self.cfg
        q = self.live.quote(us.fut.security_id)
        if q is None or not q[0] or q[3] > 5:
            return False
        atr = us.atr if us.atr > 0 else self._atr(us)
        if not atr > 0:
            return False
        pos.scalp = p = scalp_plan(pos.direction, q[0], atr, pos.entry_ts, c.SCALP_TARGET_ATR, c.SCALP_STOP_ATR,
                                   c.SCALP_TIME_STOP_MINUTES, c.SCALP_BREAKEVEN_ATR)
        log.info("SCALP PLAN #%d %s %s: futures %.2f, ATR(%d) %.2f -> target %s, stop %s, time stop %s%s%s", pos.no,
                 us.name, pos.side, p.entry, int(c.SCALP_ATR_PERIOD), atr, fmt(p.target), fmt(p.stop),
                 D.ist_from_epoch(p.deadline).strftime("%H:%M:%S") if p.deadline else "off",
                 ", breakeven at %.2f" % p.be_trigger if math.isfinite(p.be_trigger) else "",
                 " (adopted after a restart: levels from the futures price now)" if pos.adopted else "")
        return True

    def scalp_check(self, pos, ts):
        """Exit reason from the scalp plan ('' = hold), on every loop pass, with the futures LTP."""
        c = self.cfg
        us = self.u.get(pos.underlying)
        if us is None:
            return ""
        if pos.scalp is None and not self.scalp_start(pos, us):
            mins = float(c.SCALP_TIME_STOP_MINUTES)
            if mins > 0 and ts >= pos.entry_ts + 60.0 * mins:
                return "time stop: %g min (no futures price for the scalp levels)" % mins
            return ""
        p = pos.scalp
        q = self.live.quote(us.fut.security_id)
        px = float(q[0]) if q is not None and q[0] and q[3] <= 5 else float("nan")
        be_before = p.be_done
        kind, level = scalp_exit(p, px, ts)
        if p.be_done and not be_before:
            log.info("SCALP #%d breakeven: %s futures %.2f reached %.2f -> futures stop moved to the entry %.2f",
                     pos.no, us.name, px, p.be_trigger, p.stop)
        moved = "%+.1f pts" % (p.direction * (px - p.entry)) if math.isfinite(px) else "price stale"
        if kind == "target":
            return "scalp target: %s futures %.2f reached %.2f (%s)" % (us.name, px, level, moved)
        if kind == "stop" and p.be_done:
            return "breakeven stop: %s futures %.2f back at the entry %.2f" % (us.name, px, level)
        if kind == "stop":
            return "scalp stop: %s futures %.2f crossed %.2f (%s)" % (us.name, px, level, moved)
        if kind == "time":
            return "time stop: %g min (%s futures %s)" % (float(c.SCALP_TIME_STOP_MINUTES), us.name, moved)
        return ""

    def close_position(self, reason):
        pos = self.position
        if pos is None:
            return
        self.last_exit_try = self.clock.ts()
        ok = self.om.exit(pos, reason)
        if ok:
            self.on_closed(pos, reason)
        else:
            pos.status = "EXITING"
            pos.exit_reason = reason
            log.critical("EXIT FAILED for %s (%s): retrying every 10s; exchange stop stays as protection",
                         pos.contract.symbol, reason)

    def on_closed(self, pos, reason):
        if self.position is not pos:
            return
        self.om.cancel_stop(pos)
        px = pos.exit_price
        if not px:
            ltp, bid, _ = self.om.quote(pos.contract)
            px = bid or ltp or pos.sl_trigger
        gross = (px - pos.entry_price) * pos.qty
        ch_exit = self.charges.order("SELL", px * pos.qty)
        ch_entry = self.charges.order("BUY", pos.entry_price * pos.qty)
        self.risk.realized_gross += gross
        self.risk.charges += ch_exit
        self.risk.last_exit_ts = pos.exit_ts or self.clock.ts()
        rec = TradeRecord(pos.no, pos.underlying, pos.contract.symbol, pos.side, pos.qty,
                          D.ist_from_epoch(pos.entry_ts).strftime("%H:%M:%S"), pos.entry_price,
                          D.ist_from_epoch(self.risk.last_exit_ts).strftime("%H:%M:%S"), px, reason, gross,
                          ch_entry + ch_exit)
        self.risk.trades.append(rec)
        self.position = None
        log.info("TRADE CLOSED #%d %s %s qty=%d entry=%.2f exit=%.2f gross=%+.2f charges=%.2f net=%+.2f | "
                 "day net=%+.2f | %s", rec.no, rec.underlying, rec.symbol, rec.qty, rec.entry_price, px, gross,
                 rec.charges, rec.net, self.risk.realized_net(), reason)
        if self.risk.loss_cap_hit():
            self.risk.halt("daily loss cap reached")

    # ----------------------------------------------------------- kill switches
    def refresh_kill_switches(self):
        """Network part of the kill switches (run ahead of each candle close, never on the hot path)."""
        c = self.cfg
        self.ks_refreshed = self.clock.ts()
        if self.kill_url:
            try:
                rr = requests.get(self.kill_url, timeout=4)
                if rr.status_code == 200:
                    txt = rr.text.strip()
                    val = None
                    try:
                        j = json.loads(txt)
                        if isinstance(j, dict):
                            for k, v in j.items():
                                if str(k).lower() == "trading_enabled":
                                    val = as_bool(str(v))
                        else:
                            val = as_bool(str(j))
                    except ValueError:
                        val = as_bool(txt.splitlines()[0] if txt else "")
                    if val is not None and val != self.url_enabled:
                        log.warning("KILL_SWITCH_URL -> trading %s", "ENABLED" if val else "DISABLED")
                    if val is not None:
                        self.url_enabled = val
                    else:
                        log.warning("KILL_SWITCH_URL: unrecognised content (keeping last state: %s)",
                                    self.url_enabled)
                else:
                    log.warning("KILL_SWITCH_URL HTTP %s (keeping last state: %s)", rr.status_code, self.url_enabled)
            except requests.RequestException as e:
                log.warning("KILL_SWITCH_URL unreachable (%s); keeping last state: %s", type(e).__name__,
                            self.url_enabled)
        if c.CHECK_DHAN_KILL_SWITCH and self.broker is not None and not self.dry:
            r = self.broker.kill_switch_status()
            if r.ok and isinstance(r.data, dict):
                active = str(r.data.get("killSwitchStatus", "")).upper() in ("ACTIVE", "ACTIVATE", "ACTIVATED")
                if active != self.dhan_ks_active:
                    log.warning("Dhan account kill switch is %s", "ACTIVE" if active else "inactive")
                self.dhan_ks_active = active

    def kill_switch_state(self):
        """(enabled, reason) from TRADING_ENABLED, KILL_SWITCH_URL and Dhan's account kill switch."""
        if self.var_trading is False:
            return False, "TRADING_ENABLED=false"
        if self.kill_url and not self.url_enabled:
            return False, "KILL_SWITCH_URL says disabled"
        if self.dhan_ks_active:
            return False, "Dhan account kill switch ACTIVE"
        return True, ""

    def check_kill_switches(self, at_start=False):
        if at_start:
            self.refresh_kill_switches()
        enabled, why = self.kill_switch_state()
        if at_start and not enabled:
            log.warning("Kill switch (%s): no new entries; any open position will be exited.", why)
            if self.position is not None:
                self.close_position("kill switch: %s" % why)
        return enabled, why

    # --------------------------------------------------------------- EOD
    def eod_summary(self):
        self.eod_done = True
        rk = self.risk
        log.info("=" * 78)
        log.info("EOD SUMMARY %s (%s)", self.today, "DRY_RUN" if self.dry else "LIVE")
        if not rk.trades:
            log.info("Trades: none")
        for t in rk.trades:
            log.info("Trade #%d %s %s %s qty=%d in %s @ %.2f out %s @ %.2f | gross %+.2f charges %.2f net %+.2f | %s",
                     t.no, t.underlying, t.side, t.symbol, t.qty, t.entry_time, t.entry_price, t.exit_time,
                     t.exit_price, t.gross, t.charges, t.net, t.exit_reason)
        log.info("Entries %d | realised gross %+.2f | est. charges %.2f | net %+.2f | halted: %s",
                 rk.entries, rk.realized_gross, rk.charges, rk.realized_net(), rk.halt_reason or "no")
        if rk.trades:
            kinds = {}
            for t in rk.trades:
                k = next((x for x in EXIT_KINDS if t.exit_reason.startswith(x)), "other")
                kinds[k] = kinds.get(k, 0) + 1
            won = [t for t in rk.trades if t.net > 0]
            lost = [t for t in rk.trades if t.net <= 0]
            log.info("Exits: %s | won %d of %d after charges (avg win %s, avg loss %s)",
                     ", ".join("%s %d" % (k, kinds[k]) for k in EXIT_KINDS + ("other",) if k in kinds), len(won),
                     len(rk.trades), fmt(sum(t.net for t in won) / len(won)) if won else "-",
                     fmt(sum(t.net for t in lost) / len(lost)) if lost else "-")
        for us in self.u.values():
            k = us.counts
            log.info("Signals %-9s candles=%d S1 +%d/-%d S2 +%d/-%d S3 +%d/-%d%s aligned=%d kronos run=%d pass=%d "
                     "entries=%d", us.name, k["candles"], k["s1+"], k["s1-"], k["s2+"], k["s2-"], k["s3+"],
                     k["s3-"], " S5 +%d/-%d" % (k["s5+"], k["s5-"]) if self.use_vpin else "", k["aligned"],
                     k["kronos_run"], k["kronos_pass"], k["entries"])
        if self.position is not None:
            log.warning("Position still open at EOD report: %s (exchange stop %s)", self.position.contract.symbol,
                        self.position.sl_order_id)
        log.info("=" * 78)

    def shutdown(self):
        for f in (self.mfeed, self.dfeed):
            if f is not None:
                f.stop()
        self.live.stop()
        if self.gate is not None:
            self.gate.shutdown()
        if self.position is not None:
            log.warning("Stopping with an open position %s; its exchange stop-loss order stays live.",
                        self.position.contract.symbol)


def run(overrides=None):
    setup_logging()
    cfg = build_config(overrides)
    strat = Strategy(cfg)

    def on_term(signum, frame):
        log.warning("Signal %s received: stopping after this iteration", signum)
        strat.stop_flag = True

    try:
        signal.signal(signal.SIGTERM, on_term)
    except (ValueError, OSError):
        pass
    try:
        if int(cfg.VPIN_REPLAY_DAYS) > 0:
            strat.replay_vpin()
        elif strat.start():
            strat.loop()
    except KeyboardInterrupt:
        log.warning("Interrupted")
    except Exception as e:
        log.exception("Fatal error: %s", e)
    finally:
        strat.shutdown()
        log.info("Strategy process finished.")


if __name__ == "__main__":
    run()
