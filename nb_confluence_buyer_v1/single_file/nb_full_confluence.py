# =============================================================================
# NB Confluence Buyer v1 (single-file build)  -  Dhan Cloud strategy (Python 3.11, DhanHQ v2, dhanhq SDK)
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


# =============================================================================
# module: risk.py
# =============================================================================
"""
risk.py - daily limits, loss cap, charge estimates and stop-loss arithmetic.

Stop rules (all prices are option premiums):
  initial SL distance = min(SL_PCT% of entry, remaining daily loss budget / qty);
                        skip the trade if that is tighter than SL_MIN_PCT% of entry. In scalp mode
                        the futures stop is the real exit, so a tighter exchange stop is still accepted
                        when it is wider than the premium the futures stop is expected to cost
                        (min_dist: delta x SCALP_STOP_ATR x ATR x SCALP_BACKSTOP_BUFFER).
  at +BREAKEVEN_TRIGGER_PCT%: SL -> entry (only ever moves up).
  above +TRAIL_START_PCT%: SL = highest premium seen * (1 - TRAIL_GAP_PCT%),
                        modified only when it rises by >= TRAIL_STEP_PCT% of entry.

Scalp exits (SCALP_MODE) are levels on the FUTURES price, in ATR of 5-minute futures candles:
target, stop, optional breakeven and a time stop. The option's exchange stop stays as the backstop.
"""

import logging
import math
from dataclasses import dataclass, field

log = logging.getLogger("nbcb.risk")


def round_tick(price, tick, mode="nearest"):
    if tick <= 0:
        return round(price, 2)
    q = price / tick
    if mode == "up":
        n = math.ceil(q - 1e-9)
    elif mode == "down":
        n = math.floor(q + 1e-9)
    else:
        n = round(q)
    return round(n * tick, 2)


class ChargeModel:
    """Estimated statutory + broker charges for NSE index options (all rates configurable)."""

    def __init__(self, cfg):
        self.brokerage = float(cfg.BROKERAGE_PER_ORDER)
        self.stt_sell = float(cfg.STT_SELL_PCT) / 100.0
        self.txn = float(cfg.TXN_PCT) / 100.0
        self.sebi = float(cfg.SEBI_PCT) / 100.0
        self.stamp_buy = float(cfg.STAMP_BUY_PCT) / 100.0
        self.ipft = float(cfg.IPFT_PCT) / 100.0
        self.gst = float(cfg.GST_PCT) / 100.0

    def order(self, side, turnover):
        """Charges for one executed order of `turnover` rupees (premium x qty)."""
        if turnover <= 0:
            return 0.0
        brk = self.brokerage
        txn = turnover * self.txn
        sebi = turnover * self.sebi
        ipft = turnover * self.ipft
        stt = turnover * self.stt_sell if side == "SELL" else 0.0
        stamp = turnover * self.stamp_buy if side == "BUY" else 0.0
        gst = (brk + txn + sebi + ipft) * self.gst
        return brk + txn + sebi + ipft + stt + stamp + gst

    def round_trip(self, buy_turnover, sell_turnover):
        return self.order("BUY", buy_turnover) + self.order("SELL", sell_turnover)


@dataclass
class TradeRecord:
    no: int
    underlying: str
    symbol: str
    side: str
    qty: int
    entry_time: str
    entry_price: float
    exit_time: str = ""
    exit_price: float = 0.0
    exit_reason: str = ""
    gross: float = 0.0
    charges: float = 0.0

    @property
    def net(self):
        return self.gross - self.charges


@dataclass
class DayRisk:
    cfg: object
    charges_model: ChargeModel
    entries: int = 0
    realized_gross: float = 0.0
    charges: float = 0.0
    last_exit_ts: float = 0.0
    halted: bool = False
    halt_reason: str = ""
    trades: list = field(default_factory=list)

    # ----------------------------------------------------------------- P&L
    def realized_net(self):
        return self.realized_gross - self.charges

    def total_pnl(self, open_mtm=0.0, open_exit_charges=0.0):
        return self.realized_net() + open_mtm - open_exit_charges

    def remaining_budget(self):
        """Loss we may still take today before the cap (never negative)."""
        return max(0.0, float(self.cfg.DAILY_LOSS_CAP) + self.realized_net())

    def loss_cap_hit(self, open_mtm=0.0, open_exit_charges=0.0):
        return self.total_pnl(open_mtm, open_exit_charges) <= -float(self.cfg.DAILY_LOSS_CAP)

    def halt(self, reason):
        if not self.halted:
            self.halted = True
            self.halt_reason = reason
            log.warning("ENTRIES HALTED for the day: %s", reason)

    # -------------------------------------------------------------- gating
    def entry_block_reason(self, boundary_ts, now_hhmm, open_positions):
        c = self.cfg
        if self.halted:
            return "halted: %s" % self.halt_reason
        if now_hhmm < c.ENTRY_START or now_hhmm > c.ENTRY_END:
            return "outside entry window %s-%s" % (c.ENTRY_START, c.ENTRY_END)
        for a, z in pause_windows(c.ENTRY_PAUSE):
            if a <= now_hhmm < z:
                return "entry pause %s-%s" % (a, z)
        if open_positions >= int(c.MAX_OPEN_POSITIONS):
            return "max open positions (%d)" % c.MAX_OPEN_POSITIONS
        if self.entries >= int(c.MAX_ENTRIES_PER_DAY):
            return "max entries per day (%d) reached" % c.MAX_ENTRIES_PER_DAY
        if self.last_exit_ts:
            # the evaluated candle [boundary-5m, boundary) must be the N-th full candle
            # that started at or after the exit (N = COOLDOWN_CANDLES_AFTER_EXIT)
            need = max(1, int(c.COOLDOWN_CANDLES_AFTER_EXIT))
            first_ok_start = (math.ceil(self.last_exit_ts / 300.0 - 1e-9) + need - 1) * 300
            if boundary_ts - 300 < first_ok_start:
                return "cooldown: waiting %d full candle(s) after exit" % need
        if self.loss_cap_hit():
            return "daily loss cap reached"
        return ""

    # --------------------------------------------------------------- stops
    def initial_stop(self, entry, qty, tick, est_round_trip_charges=0.0, min_dist=None):
        """Returns (trigger, distance, note) or (None, distance, reason-to-skip).
        min_dist: optional smaller floor than SL_MIN_PCT% of entry (premium points; scalp mode)."""
        c = self.cfg
        budget = self.remaining_budget() - est_round_trip_charges
        pct_dist = entry * float(c.SL_PCT) / 100.0
        budget_dist = budget / qty if qty > 0 else 0.0
        dist = min(pct_dist, budget_dist)
        floor = entry * float(c.SL_MIN_PCT) / 100.0
        scalp_floor = min_dist is not None and 0 < float(min_dist) < floor
        if scalp_floor:
            floor = float(min_dist)
        if dist < floor or dist <= 0:
            if scalp_floor:
                return None, dist, ("SL %.2f (%.1f%%) tighter than the scalp stop's expected premium move %.2f "
                                    "(budget Rs %.0f)" % (dist, 100.0 * dist / entry if entry else 0, floor, budget))
            return None, dist, ("SL %.2f (%.1f%%) tighter than %.0f%% of premium (budget Rs %.0f)"
                                % (dist, 100.0 * dist / entry if entry else 0, c.SL_MIN_PCT, budget))
        trigger = round_tick(entry - dist, tick, "up")       # rounding up = slightly tighter stop
        if trigger <= tick or trigger >= entry:
            return None, dist, "SL price invalid (%.2f)" % trigger
        src = "25%" if pct_dist <= budget_dist else "budget"
        extra = ""
        if scalp_floor and dist < entry * float(c.SL_MIN_PCT) / 100.0:
            extra = ", backstop beyond the scalp stop's expected %.2f" % floor
        return trigger, dist, "SL %.2f (%s, dist %.2f = %.1f%%%s)" % (trigger, src, dist, 100.0 * dist / entry, extra)


def trailing_stop(entry, high_water, ltp, current_sl, be_done, cfg, tick):
    """New SL trigger (or None if unchanged) plus updated breakeven flag and a note."""
    new_sl = None
    note = ""
    if not be_done and ltp >= entry * (1 + float(cfg.BREAKEVEN_TRIGGER_PCT) / 100.0):
        be = round_tick(entry, tick, "up")
        be_done = True
        if be > current_sl:
            new_sl = be
            note = "breakeven at +%.0f%%" % cfg.BREAKEVEN_TRIGGER_PCT
    if ltp > entry * (1 + float(cfg.TRAIL_START_PCT) / 100.0) or \
            high_water > entry * (1 + float(cfg.TRAIL_START_PCT) / 100.0):
        cand = round_tick(high_water * (1 - float(cfg.TRAIL_GAP_PCT) / 100.0), tick, "down")
        base = new_sl if new_sl is not None else current_sl
        if cand >= base + entry * float(cfg.TRAIL_STEP_PCT) / 100.0 - 1e-9:
            new_sl = cand
            note = "trail %.0f%% below high %.2f" % (cfg.TRAIL_GAP_PCT, high_water)
    return new_sl, be_done, note


def stop_limit_price(trigger, tick, cfg):
    """Limit price for a SELL stop-loss-limit order, a buffer below the trigger."""
    buf = max(trigger * float(cfg.SL_LIMIT_BUFFER_PCT) / 100.0, tick * int(cfg.SL_LIMIT_BUFFER_MIN_TICKS))
    return max(tick, round_tick(trigger - buf, tick, "down"))


# --------------------------------------------------------------------------- #
# entry pause windows
# --------------------------------------------------------------------------- #
def _rk_hhmm(s):
    """'9:30' / '09:30' -> '09:30'; None if it is not a clock time."""
    hh, sep, mm = str(s).strip().partition(":")
    if not sep or not hh.isdigit() or not mm.isdigit() or len(mm) != 2:
        return None
    h, m = int(hh), int(mm)
    if not (0 <= h <= 23 and 0 <= m <= 59):
        return None
    return "%02d:%02d" % (h, m)


def pause_windows(text):
    """ENTRY_PAUSE text -> [(start, end), ...] as "HH:MM" strings. "11:30-13:15" pauses new entries
    from 11:30 up to, not including, 13:15; several windows are separated by commas. Raises ValueError
    on anything else."""
    out = []
    for part in str(text or "").replace(";", ",").split(","):
        if not part.strip():
            continue
        a, sep, z = part.partition("-")
        a, z = _rk_hhmm(a), _rk_hhmm(z)
        if not sep or a is None or z is None or a >= z:
            raise ValueError("ENTRY_PAUSE: %r is not HH:MM-HH:MM with the start before the end" % part.strip())
        out.append((a, z))
    return out


# --------------------------------------------------------------------------- #
# scalp exits: target, stop and time limit on the FUTURES price, sized in ATR
# --------------------------------------------------------------------------- #
@dataclass
class ScalpPlan:
    direction: int            # +1 long the index (CE), -1 short it (PE)
    entry: float              # futures price at entry
    atr: float                # ATR of 5-minute futures candles at entry
    target: float             # futures price that takes the profit (NaN: no target)
    stop: float               # futures price that cuts the loss (NaN: no stop)
    deadline: float           # epoch seconds of the time stop (0: none)
    be_trigger: float         # futures price that moves the stop to the entry (NaN: no breakeven)
    be_done: bool = False


def scalp_plan(direction, fut_entry, atr, entry_ts, target_atr=1.5, stop_atr=1.0, time_stop_minutes=20,
               breakeven_atr=0.0):
    """Levels for one trade: target / stop / breakeven trigger at the given multiples of ATR from the
    futures entry price (0 = not used) and a time stop `time_stop_minutes` after entry (0 = none)."""
    d = 1 if direction > 0 else -1
    nan = float("nan")
    e, a = float(fut_entry), float(atr)
    return ScalpPlan(d, e, a,
                     e + d * float(target_atr) * a if target_atr and target_atr > 0 else nan,
                     e - d * float(stop_atr) * a if stop_atr and stop_atr > 0 else nan,
                     float(entry_ts) + 60.0 * float(time_stop_minutes) if time_stop_minutes and time_stop_minutes > 0
                     else 0.0,
                     e + d * float(breakeven_atr) * a if breakeven_atr and breakeven_atr > 0 else nan)


def scalp_exit(plan, fut_px, now_ts):
    """("stop" | "target" | "time" | "", level) for the futures price `fut_px` at `now_ts`.

    The stop is checked first, then the target, then the time stop (which needs no price: pass NaN
    when the futures price is stale). When the price reaches the breakeven trigger the stop moves to
    the entry price (plan.be_done turns True); the next price at or beyond the entry then stops out."""
    d = plan.direction
    px = float(fut_px)
    if math.isfinite(px):
        if math.isfinite(plan.stop) and d * (px - plan.stop) <= 0:
            return "stop", plan.stop
        if math.isfinite(plan.target) and d * (px - plan.target) >= 0:
            return "target", plan.target
    if plan.deadline and now_ts >= plan.deadline:
        return "time", float("nan")
    if math.isfinite(px) and not plan.be_done and math.isfinite(plan.be_trigger) and d * (px - plan.be_trigger) >= 0:
        plan.be_done = True
        if not math.isfinite(plan.stop) or d * (plan.entry - plan.stop) > 0:
            plan.stop = plan.entry
    return "", float("nan")


# =============================================================================
# module: signals.py
# =============================================================================
"""
signals.py - S1 (OI), S2 (price/EMA9), S3 (order flow), the EMA9 exit rule and the ATR
behind the scalp exits.

Pure functions over closed-candle arrays (oldest first, last element = the
candle that just closed). Each returns a Signal: direction +1 bullish, -1
bearish, 0 none, plus a reason and the values that went into it (for logs).
"""

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd


@dataclass
class Signal:
    direction: int = 0
    reason: str = ""
    values: dict = field(default_factory=dict)


def ema(values, period):
    """EMA with alpha = 2/(period+1), seeded with the first value (pandas ewm adjust=False)."""
    x = np.asarray(values, dtype=float)
    out = np.empty_like(x)
    if x.size == 0:
        return out
    a = 2.0 / (period + 1.0)
    out[0] = x[0]
    for i in range(1, x.size):
        out[i] = a * x[i] + (1.0 - a) * out[i - 1]
    return out


def _cross_up(a, b, t):
    return a[t] > b[t] and a[t - 1] <= b[t - 1]


def _cross_down(a, b, t):
    return a[t] < b[t] and a[t - 1] >= b[t - 1]


def bars_since_cross(a, b, lookback, up=True):
    """0 if the cross happened on the last candle, 1 one candle earlier, ...; None if not within lookback."""
    n = len(a)
    for k in range(min(lookback, n - 1)):
        t = n - 1 - k
        if (_cross_up if up else _cross_down)(a, b, t):
            return k
    return None


def count_crosses(a, b, window):
    """EMA crossings (either way) in transitions ending on the last `window` candles."""
    s = np.sign(np.asarray(a, dtype=float) - np.asarray(b, dtype=float))
    for i in range(1, len(s)):          # treat 'touching' as keeping the previous side
        if s[i] == 0:
            s[i] = s[i - 1]
    n = len(s)
    c = 0
    for t in range(max(1, n - window), n):
        if s[t] != 0 and s[t - 1] != 0 and s[t] != s[t - 1]:
            c += 1
    return c


# --------------------------------------------------------------------------- #
# S1 - futures open interest
# --------------------------------------------------------------------------- #
def s1_oi(fut_close, oi, period=9, lookback=3):
    c = np.asarray(fut_close, dtype=float)
    o = np.asarray(oi, dtype=float)
    need = period + lookback + 1
    if len(o) < need or len(c) < 2:
        return Signal(0, "S1 warm-up: %d/%d OI candles" % (len(o), need), {})
    bad = np.flatnonzero(~(np.isfinite(o) & (o > 0)))
    if bad.size:
        if bad[-1] == len(o) - 1:
            return Signal(0, "S1 OI missing on this candle", {})
        # Older candles without OI (e.g. the history API returned none): run the EMA over the
        # unbroken stretch of candles that have it, so a gap never poisons the average.
        o = o[bad[-1] + 1:]
        if len(o) < need:
            return Signal(0, "S1 OI missing in recent candles (%d/%d with OI)" % (len(o), need), {})
    e = ema(o, period)
    v = {"oi": o[-1], "oi_ema": e[-1], "d_oi": o[-1] - o[-2], "fut_close": c[-1], "d_fut": c[-1] - c[-2]}
    if not o[-1] > e[-1]:
        return Signal(0, "OI below EMA9", v)
    k = bars_since_cross(o, e, lookback, up=True)
    v["oi_cross_ago"] = k
    if k is None:
        return Signal(0, "OI above EMA9 but no cross in last %d" % lookback, v)
    if not o[-1] > o[-2]:
        return Signal(0, "OI not rising on this candle", v)
    if c[-1] > c[-2]:
        return Signal(1, "long buildup", v)
    if c[-1] < c[-2]:
        return Signal(-1, "short buildup", v)
    return Signal(0, "futures close unchanged", v)


# --------------------------------------------------------------------------- #
# S2 - index price vs EMA9
# --------------------------------------------------------------------------- #
def s2_price(close, period=9, lookback=3, whipsaw_window=6, whipsaw_max=2):
    c = np.asarray(close, dtype=float)
    need = period + whipsaw_window + 1
    if len(c) < need:
        return Signal(0, "S2 warm-up: %d/%d candles" % (len(c), need), {})
    e = ema(c, period)
    crosses = count_crosses(c, e, whipsaw_window)
    v = {"close": c[-1], "ema9": e[-1], "crosses6": crosses}
    if crosses > whipsaw_max:
        return Signal(0, "whipsaw: %d EMA9 crosses in last %d" % (crosses, whipsaw_window), v)
    if c[-1] > e[-1]:
        k = bars_since_cross(c, e, lookback, up=True)
        v["px_cross_ago"] = k
        if k is not None:
            return Signal(1, "close crossed above EMA9 %d bar(s) ago" % k, v)
        return Signal(0, "above EMA9, no fresh cross", v)
    if c[-1] < e[-1]:
        k = bars_since_cross(c, e, lookback, up=False)
        v["px_cross_ago"] = k
        if k is not None:
            return Signal(-1, "close crossed below EMA9 %d bar(s) ago" % k, v)
        return Signal(0, "below EMA9, no fresh cross", v)
    return Signal(0, "close equals EMA9", v)


def ema_exit(close, direction, period=9, mode="close"):
    """True when the index closed back across EMA9 against a position of `direction`.

    mode "close": the close is on the wrong side of EMA9 (default).
    mode "cross": only a fresh cross against the position on this candle.
    mode "off":   never.
    """
    c = np.asarray(close, dtype=float)
    if len(c) < 2 or str(mode).lower() == "off":
        return False, float("nan")
    e = ema(c, period)
    if str(mode).lower() == "cross":
        if direction > 0:
            return bool(c[-1] < e[-1] and c[-2] >= e[-2]), float(e[-1])
        return bool(c[-1] > e[-1] and c[-2] <= e[-2]), float(e[-1])
    if direction > 0:
        return bool(c[-1] < e[-1]), float(e[-1])
    return bool(c[-1] > e[-1]), float(e[-1])


def candle_atr(starts, highs, lows, closes, period=14):
    """ATR after each candle: the mean true range of the last `period` candles (NaN before that).

    True range = max(high - low, |high - previous close|, |low - previous close|), except that a
    session's first candle counts only its own high - low (the overnight gap is not intraday range).
    `starts` are candle start times (UTC epoch seconds); sessions are IST days."""
    h = np.asarray(highs, dtype=float)
    lo = np.asarray(lows, dtype=float)
    c = np.asarray(closes, dtype=float)
    n = len(c)
    if n == 0:
        return np.full(0, np.nan)
    day = (np.asarray(starts, dtype=np.int64) + 19800) // 86400
    pc = np.full(n, np.nan)
    pc[1:] = c[:-1]
    pc[1:][day[1:] != day[:-1]] = np.nan
    tr = h - lo
    with np.errstate(invalid="ignore"):
        gap = np.maximum(np.abs(h - pc), np.abs(lo - pc))
        tr = np.where(np.isfinite(pc) & (gap > tr), gap, tr)
    p = max(1, int(period))
    return pd.Series(tr).rolling(p, min_periods=p).mean().to_numpy(dtype=float)


# --------------------------------------------------------------------------- #
# S3 - order flow on the futures candle
# --------------------------------------------------------------------------- #
def s3_orderflow(flow, fut_close, vwap, delta_min_frac=0.10, imb_bull=1.2, imb_bear=0.83, max_gap=20.0,
                 min_depth_samples=60):
    v = {"delta": None, "volume": None, "imbalance": None, "vwap": vwap, "fut_close": fut_close}
    if not flow or not flow.get("present"):
        return Signal(0, "no futures trades/ticks in candle", v)
    vol = float(flow.get("volume") or 0.0)
    delta = float(flow.get("delta") or 0.0)
    imb = flow.get("imbalance")
    v.update({"delta": delta, "volume": vol, "imbalance": imb, "depth_src": flow.get("depth_src"),
              "depth_samples": flow.get("depth_samples"), "max_gap": flow.get("max_gap")})
    if not flow.get("complete"):
        return Signal(0, "partial candle (feed started/reconnected mid-candle)", v)
    if flow.get("max_gap", 0) > max_gap:
        return Signal(0, "feed gap %.0fs in candle" % flow.get("max_gap", 0), v)
    if (flow.get("depth_samples") or 0) < min_depth_samples:
        return Signal(0, "too few depth samples (%s)" % flow.get("depth_samples"), v)
    if vol <= 0:
        return Signal(0, "zero futures volume", v)
    frac = abs(delta) / vol
    d_dir = 0
    if frac >= delta_min_frac:
        d_dir = 1 if delta > 0 else -1 if delta < 0 else 0
    i_dir = 0
    if imb is not None and not (isinstance(imb, float) and math.isnan(imb)):
        if imb >= imb_bull:
            i_dir = 1
        elif imb <= imb_bear:
            i_dir = -1
    w_dir = 0
    if vwap is not None and not (isinstance(vwap, float) and math.isnan(vwap)) and fut_close is not None:
        w_dir = 1 if fut_close > vwap else -1 if fut_close < vwap else 0
    v.update({"delta_frac": frac, "d_dir": d_dir, "i_dir": i_dir, "w_dir": w_dir})
    if d_dir != 0 and d_dir == i_dir == w_dir:
        return Signal(d_dir, "delta, depth and VWAP agree", v)
    return Signal(0, "order flow mixed (delta %+d, depth %+d, vwap %+d)" % (d_dir, i_dir, w_dir), v)


# =============================================================================
# module: vpin.py
# =============================================================================
"""
vpin.py - S5: VPIN (Volume-Synchronized Probability of Informed Trading) on the futures.

Easley, Lopez de Prado & O'Hara (2012), "Flow Toxicity and Liquidity in a High-Frequency World":

1. Classify each 1-minute futures bar's volume as buying or selling with Bulk Volume
   Classification (BVC): buy share = N(dP / sigma), where dP is the bar's price change, sigma
   the standard deviation of recent 1-minute changes and N the standard normal CDF. BVC needs
   only bars, which is what Dhan provides (its feed and history are snapshots and bars, not
   tick-by-tick trades).
2. Pour the classified volume, in time order, into equal-volume buckets of about 1/50 of a
   session's volume (past sessions: their own volume / 50; today: recent average daily volume / 50).
3. VPIN = sum |buy - sell| / sum volume over the last n buckets: 0 = perfectly balanced flow,
   1 = all of it one way.

A VPIN high against its own recent history (percentile) means one-sided, "toxic" flow: liquidity
providers keep getting run over and price tends to move. The net flow (buy - sell) of the last
few buckets gives the direction: S5 = +1 (toxic buying), -1 (toxic selling) or 0.

Pure functions over a DataFrame of 1-minute bars (index = bar start, UTC epoch seconds).
"""

import math
from dataclasses import dataclass, replace

import numpy as np
import pandas as pd


_VP_IST = 19800          # IST offset, seconds
_VP_BAR = 60             # bar length, seconds
_VP_MIN_SESSION_BARS = 120   # a day needs this many 1-minute bars to count as a session for the bucket size
_VP_SQRT2 = math.sqrt(2.0)


@dataclass
class VpinResult:
    ready: bool = False
    reason: str = ""
    vpin: float = float("nan")         # VPIN at the last completed bucket
    cdf: float = float("nan")          # share of recent bucket VPIN values <= this one (0..1)
    flow: float = float("nan")         # net (buy - sell) / volume over the last few buckets (-1..1)
    bucket_size: float = float("nan")  # today's bucket size (contracts' quantity)
    buckets_today: int = 0
    buckets: int = 0
    bars: int = 0
    sessions: int = 0


# --------------------------------------------------------------------------- #
# building blocks
# --------------------------------------------------------------------------- #
def vp_days(starts):
    """IST trading-day number of each bar."""
    return (np.asarray(starts, dtype=np.int64) + _VP_IST) // 86400


def vp_price_changes(days, opens, closes):
    """1-minute price changes; a session's first bar uses close - open (the overnight gap is not flow)."""
    c = np.asarray(closes, dtype=float)
    o = np.asarray(opens, dtype=float)
    dp = np.empty(len(c))
    if len(c) == 0:
        return dp
    dp[1:] = c[1:] - c[:-1]
    first = np.ones(len(c), dtype=bool)
    first[1:] = np.asarray(days)[1:] != np.asarray(days)[:-1]
    dp[first] = c[first] - o[first]
    return dp


def vp_rolling_sigma(dp, bars=375, min_bars=30):
    """Std of the previous `bars` price changes (never including the bar being classified)."""
    s = pd.Series(np.asarray(dp, dtype=float)).rolling(int(bars), min_periods=int(min_bars)).std(ddof=0)
    return s.shift(1).to_numpy(dtype=float)


def vp_buy_share(dp, sigma):
    """BVC: share of each bar's volume that was buying = N(dP / sigma). NaN where sigma is unknown."""
    out = np.full(len(dp), np.nan)
    for i in range(len(dp)):
        s, d = sigma[i], dp[i]
        if not (math.isfinite(s) and math.isfinite(d)):
            continue
        out[i] = 0.5 if s <= 0 else 0.5 * (1.0 + math.erf(d / (s * _VP_SQRT2)))
    return out


def vp_bucket_sizes(days, volumes, today_day, per_day=50, adv_days=5):
    """Bucket size per day, so that each session splits into about `per_day` buckets.

    A completed session (>= 120 bars, before today) uses its own volume / per_day: every past session
    then has the same number of buckets however busy it was, which keeps the VPIN history comparable
    across the monthly futures roll (the new contract's earlier sessions traded a fraction of its
    normal volume). Today, whose total is not known yet, and any short session use the mean volume of
    the previous `adv_days` full sessions / per_day, but never less than the previous full session.
    Returns (sizes {day: size}, number of full sessions before today)."""
    d = np.asarray(days, dtype=np.int64)
    v = np.asarray(volumes, dtype=float)
    uniq, inv = np.unique(d, return_inverse=True)
    tot = np.bincount(inv, weights=v, minlength=len(uniq)) if len(uniq) else np.array([])
    cnt = np.bincount(inv, minlength=len(uniq)) if len(uniq) else np.array([])
    total = {int(x): float(t) for x, t in zip(uniq, tot)}
    bars = {int(x): int(n) for x, n in zip(uniq, cnt)}
    full = [x for x in sorted(total) if x < today_day and bars[x] >= _VP_MIN_SESSION_BARS]

    def from_average(day):
        prev = [x for x in full if x < day][-int(adv_days):]
        if prev:
            adv = max(sum(total[x] for x in prev) / len(prev), total[prev[-1]])
            if adv > 0:
                return adv / float(per_day)
        return None

    sizes = {}
    for day in sorted(set(total) | {int(today_day)}):
        if day > today_day:
            continue
        own = day < today_day and bars.get(day, 0) >= _VP_MIN_SESSION_BARS and total[day] > 0
        size = total[day] / float(per_day) if own else from_average(day)
        if size:
            sizes[day] = size
    return sizes, len(full)


def vp_fill_buckets(days, starts, volumes, share, sizes):
    """Equal-volume buckets, in time order. A bar larger than the room left spills into new buckets.

    A session's unfinished last bucket is dropped (bucket sizes change from day to day).
    Returns dict of arrays: end (start of the bar that completed it), buy, sell, size, day."""
    end, buy, sell, size_l, day_l = [], [], [], [], []
    cur, vb, vs, filled = None, 0.0, 0.0, 0.0
    for i in range(len(volumes)):
        d = int(days[i])
        if d != cur:
            cur, vb, vs, filled = d, 0.0, 0.0, 0.0
        size = sizes.get(d)
        f = share[i]
        v = float(volumes[i])
        if not size or not math.isfinite(f) or not v > 0:
            continue
        while v > 1e-9:
            take = min(v, size - filled)
            vb += take * f
            vs += take * (1.0 - f)
            filled += take
            v -= take
            if filled >= size * (1.0 - 1e-9):
                end.append(int(starts[i]))
                buy.append(vb)
                sell.append(vs)
                size_l.append(size)
                day_l.append(d)
                vb = vs = filled = 0.0
    return {"end": np.asarray(end, dtype=np.int64), "buy": np.asarray(buy, dtype=float),
            "sell": np.asarray(sell, dtype=float), "size": np.asarray(size_l, dtype=float),
            "day": np.asarray(day_l, dtype=np.int64)}


def vp_series(buy, sell, size, window=25):
    """VPIN after each bucket: sum |buy - sell| / sum size over the last `window` buckets (NaN before)."""
    imb = np.abs(np.asarray(buy, dtype=float) - np.asarray(sell, dtype=float))
    sz = np.asarray(size, dtype=float)
    n = len(imb)
    out = np.full(n, np.nan)
    w = int(window)
    if w >= 1 and n >= w:
        ci = np.concatenate([[0.0], np.cumsum(imb)])
        cs = np.concatenate([[0.0], np.cumsum(sz)])
        k = np.arange(w, n + 1)
        out[w - 1:] = (ci[k] - ci[k - w]) / (cs[k] - cs[k - w])
    return out


# --------------------------------------------------------------------------- #
# VPIN state at a candle close
# --------------------------------------------------------------------------- #
def compute_vpin(df, upto, today_day=None, buckets_per_day=50, window=25, adv_days=5, sigma_bars=375,
                 cdf_buckets=500, flow_buckets=5, min_history=100, max_stale=600):
    """VPIN, its percentile and the recent net flow from the 1-minute bars that closed by `upto`."""
    r = VpinResult()
    if df is None or len(df) == 0:
        r.reason = "VPIN: no 1-minute futures bars"
        return r
    t = df[df.index.to_numpy(dtype=np.int64) + _VP_BAR <= upto + 0.001]
    if len(t) == 0:
        r.reason = "VPIN: no closed 1-minute futures bars"
        return r
    starts = t.index.to_numpy(dtype=np.int64)
    opens = t["open"].to_numpy(dtype=float)
    closes = t["close"].to_numpy(dtype=float)
    vols = np.nan_to_num(t["volume"].to_numpy(dtype=float), nan=0.0)
    ok = np.isfinite(opens) & np.isfinite(closes)
    starts, opens, closes, vols = starts[ok], opens[ok], closes[ok], vols[ok]
    days = vp_days(starts)
    if today_day is None:
        today_day = int((int(upto) - 1 + _VP_IST) // 86400)
    r.bars = len(starts)
    sizes, r.sessions = vp_bucket_sizes(days, vols, today_day, buckets_per_day, adv_days)
    if today_day not in sizes:
        r.reason = "VPIN warm-up: no earlier session to size the buckets"
        return r
    r.bucket_size = sizes[today_day]
    dp = vp_price_changes(days, opens, closes)
    share = vp_buy_share(dp, vp_rolling_sigma(dp, sigma_bars))
    b = vp_fill_buckets(days, starts, vols, share, sizes)
    r.buckets = len(b["end"])
    r.buckets_today = int((b["day"] == today_day).sum())
    if r.buckets < window:
        r.reason = "VPIN warm-up: %d/%d buckets" % (r.buckets, window)
        return r
    vp = vp_series(b["buy"], b["sell"], b["size"], window)
    r.vpin = float(vp[-1])
    hist = vp[np.isfinite(vp)][:-1][-int(cdf_buckets):]
    if len(hist) < min_history:
        r.reason = "VPIN warm-up: %d/%d buckets of history" % (len(hist), min_history)
        return r
    r.cdf = float(((hist < r.vpin).sum() + 0.5 * (hist == r.vpin).sum()) / len(hist))   # mid-rank for ties
    if upto - (int(starts[-1]) + _VP_BAR) > max_stale:
        r.reason = "VPIN: no futures bars for %d min" % ((upto - int(starts[-1]) - _VP_BAR) // 60)
        return r
    k = int(flow_buckets)
    if r.buckets_today < k:
        r.reason = "VPIN: %d/%d buckets completed today" % (r.buckets_today, k)
        return r
    r.flow = float((b["buy"][-k:] - b["sell"][-k:]).sum() / b["size"][-k:].sum())
    r.ready = True
    r.reason = "ok"
    return r


# --------------------------------------------------------------------------- #
# S5 signal and the flow exit
# --------------------------------------------------------------------------- #
def s5_vpin(r, cdf_min=0.80, flow_min=0.15):
    """+1 toxic buying, -1 toxic selling, 0 otherwise."""
    v = {"vpin": r.vpin, "cdf": r.cdf, "flow": r.flow, "bucket": r.bucket_size, "buckets_today": r.buckets_today}
    if not r.ready:
        return Signal(0, r.reason, v)
    pct = int(round(r.cdf * 100))
    if r.cdf < cdf_min:
        return Signal(0, "VPIN pct %d < %d: flow not toxic" % (pct, int(round(cdf_min * 100))), v)
    if r.flow >= flow_min:
        return Signal(1, "toxic buying: VPIN pct %d, net flow %+.2f" % (pct, r.flow), v)
    if r.flow <= -flow_min:
        return Signal(-1, "toxic selling: VPIN pct %d, net flow %+.2f" % (pct, r.flow), v)
    return Signal(0, "VPIN pct %d but net flow %+.2f too weak" % (pct, r.flow), v)


def vpin_flow_against(r, direction, flow_min=0.15):
    """True when the recent net flow has turned at least `flow_min` against a position of `direction`."""
    if r is None or not r.ready or not math.isfinite(r.flow):
        return False
    return r.flow <= -flow_min if direction > 0 else r.flow >= flow_min


def s5_vwap_filter(sig, close, vwap):
    """S5 only with the session's trend: CE when the futures close above their VWAP, PE when below."""
    if sig.direction == 0:
        return sig
    c = float(close) if close is not None else float("nan")
    w = float(vwap) if vwap is not None else float("nan")
    v = dict(sig.values, vwap=w)
    if not (math.isfinite(c) and math.isfinite(w)):
        return Signal(0, sig.reason + ", but the futures VWAP is unknown", v)
    if sig.direction > 0 and c <= w:
        return Signal(0, sig.reason + ", but futures %.2f not above VWAP %.2f" % (c, w), v)
    if sig.direction < 0 and c >= w:
        return Signal(0, sig.reason + ", but futures %.2f not below VWAP %.2f" % (c, w), v)
    return Signal(sig.direction, sig.reason + ", futures %s VWAP %.2f" % ("above" if sig.direction > 0 else "below", w),
                  v)


def _vp_num(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return float("nan")
    return v if math.isfinite(v) else float("nan")


def cost_points(round_trip, lot, price, delta=0.5, slip_frac=0.00004):
    """Round-trip cost of one ATM lot in futures points: the charges (Rs) / (0.5 delta x lot) plus about one
    NIFTY point (0.004% of the futures price) of spread and delay."""
    return float(round_trip) / (float(delta) * float(lot)) + float(slip_frac) * float(price)


def s5_entry_filters(sig, close, vwap, atr, oi_now=None, oi_then=None, cost=0.0, max_vwap_atr=0.0, oi_confirm=False,
                     max_cost_atr=0.0):
    """Extra S5 entry checks, each off at 0 / False; the reason says which one blocked.

    max_cost_atr  skip when the round-trip cost (futures points, cost_points) is more than this many ATR: in a
                  quiet market a 1.5 ATR target hardly pays for the trade.
    max_vwap_atr  skip when the futures are already more than this many ATR beyond their VWAP in the signal's
                  direction: a late entry into a stretched move.
    oi_confirm    the futures OI must have risen over the last 15 minutes: new positions behind the flow, not
                  short covering (CE) or long liquidation (PE), which tend to fade sooner."""
    if sig.direction == 0 or not (max_cost_atr > 0 or max_vwap_atr > 0 or oi_confirm):
        return sig
    d = sig.direction
    a, c, w = _vp_num(atr), _vp_num(close), _vp_num(vwap)
    v = dict(sig.values, atr=a)
    reason = sig.reason
    if max_cost_atr > 0:
        if not a > 0:
            return Signal(0, reason + ", but the ATR is unknown (cost filter)", v)
        v["cost_atr"] = float(cost) / a
        if float(cost) > max_cost_atr * a:
            return Signal(0, reason + ", but costs %.1f pts = %.2f ATR > %.2f" % (cost, cost / a, max_cost_atr), v)
    if max_vwap_atr > 0:
        if not (a > 0 and math.isfinite(c) and math.isfinite(w)):
            return Signal(0, reason + ", but the VWAP or ATR is unknown (stretch filter)", v)
        s = d * (c - w) / a
        v["stretch"] = s
        if s > max_vwap_atr:
            return Signal(0, reason + ", but futures %.1f ATR %s VWAP > %.1f" % (s, "above" if d > 0 else "below",
                                                                              max_vwap_atr), v)
    if oi_confirm:
        n, t = _vp_num(oi_now), _vp_num(oi_then)
        if not (n > 0 and t > 0):
            return Signal(0, reason + ", but the futures OI is unknown", v)
        v["oi_change"] = n - t
        if n <= t:
            return Signal(0, reason + ", but futures OI %+.0f in 15 min (no new positions)" % (n - t), v)
        reason += ", OI %+.0f in 15 min" % (n - t)
    return Signal(d, reason, v)


# --------------------------------------------------------------------------- #
# replay over history (VPIN_REPLAY_DAYS): how S5 would have traded, in futures points
# --------------------------------------------------------------------------- #
@dataclass
class ReplayTrade:
    direction: int
    entry_ts: int
    entry: float
    exit_ts: int = 0
    exit: float = float("nan")
    reason: str = ""
    plan: object = None                # ScalpPlan with the scalp exits, None for S5's own exits only
    entry_bar: int = 0                 # start of the 1-minute bar whose close is the entry price
    exit_bar: int = 0                  # start of the 1-minute bar the exit price comes from ...
    exit_at: str = "close"             # ... its close, its open, or a "level" (target / stop) inside it

    @property
    def points(self):
        return self.direction * (self.exit - self.entry)


@dataclass
class ReplayState:
    ts: int                            # 5-minute boundary (epoch seconds)
    px: float                          # futures close of the day's last 1-minute bar that ended by ts
    r: VpinResult                      # VPIN exactly as compute_vpin(df, ts) gives it
    vwap: float                        # the day's futures VWAP (typical price x volume of its bars) up to ts
    atr: float                         # ATR of the 5-minute candles (made of the 1-minute bars) closed by ts
    oi: float = float("nan")           # futures OI at that bar (last known) ...
    oi_then: float = float("nan")      # ... and 15 minutes earlier
    bar: int = 0                       # start of that 1-minute bar


@dataclass
class ReplayData:
    starts: np.ndarray                 # the 1-minute bars (finite prices only), oldest first
    opens: np.ndarray
    highs: np.ndarray
    lows: np.ndarray
    closes: np.ndarray
    days: np.ndarray
    replay_days: list                  # the replayed IST day numbers
    states: dict                       # day -> [ReplayState] in time order


@dataclass
class ReplayRule:
    name: str = "your settings"
    cdf_min: float = 0.80              # S5 thresholds
    flow_min: float = 0.15
    vwap_filter: bool = False          # CE only above the futures VWAP, PE only below
    pause: tuple = ()                  # (("11:30", "13:15"), ...): no new entries in these windows
    target_atr: float = 0.0            # scalp exits on the futures price, in ATR (0 = not used)
    stop_atr: float = 0.0
    time_stop: int = 0                 # minutes (0 = none)
    breakeven_atr: float = 0.0
    flow_exit: bool = True             # exit when the net flow turns flow_min against the position
    max_vwap_atr: float = 0.0          # entry filters (s5_entry_filters), 0 / False = off
    oi_confirm: bool = False
    max_cost_atr: float = 0.0

    @property
    def scalp(self):
        return self.target_atr > 0 or self.stop_atr > 0 or self.time_stop > 0 or self.breakeven_atr > 0

    @property
    def needs_atr(self):
        return self.target_atr > 0 or self.stop_atr > 0 or self.breakeven_atr > 0

    @property
    def filtered(self):
        return self.max_vwap_atr > 0 or self.oi_confirm or self.max_cost_atr > 0

    def key(self):
        return (self.cdf_min, self.flow_min, self.vwap_filter, tuple(self.pause), self.target_atr, self.stop_atr,
                self.time_stop, self.breakeven_atr, self.flow_exit, self.max_vwap_atr, self.oi_confirm,
                self.max_cost_atr)


def vp_hhmm(ts):
    """IST HH:MM of an epoch."""
    t = (int(ts) + _VP_IST) % 86400
    return "%02d:%02d" % (t // 3600, t // 60 % 60)


def vpin_states(df, sessions, atr_period=14, buckets_per_day=50, window=25, adv_days=5, sigma_bars=375,
                cdf_buckets=500, flow_buckets=5, min_history=100, max_stale=600):
    """VPIN (exactly as compute_vpin gives it), VWAP and ATR at every 5-minute boundary of the last
    `sessions` sessions of 1-minute futures bars.

    One pass instead of a compute_vpin call per boundary: the buy/sell split and the buckets of earlier
    sessions are the same at every boundary of a day; only that day's buckets (sized by the recent
    average volume) are filled per replayed day."""
    def col(name, fallback=None):
        if name in df.columns:
            return df[name].to_numpy(dtype=float)
        return fallback

    if df is None or len(df) == 0:
        z = np.zeros(0)
        return ReplayData(np.zeros(0, dtype=np.int64), z, z, z, z, np.zeros(0, dtype=np.int64), [], {})
    starts = df.index.to_numpy(dtype=np.int64)
    opens, closes = col("open"), col("close")
    highs, lows = col("high", np.maximum(opens, closes)), col("low", np.minimum(opens, closes))
    vols = np.nan_to_num(col("volume"), nan=0.0)
    ois = col("oi", np.full(len(starts), np.nan))
    ok = np.isfinite(opens) & np.isfinite(closes)
    starts, opens, closes, highs, lows, vols = starts[ok], opens[ok], closes[ok], highs[ok], lows[ok], vols[ok]
    ois = pd.Series(np.where(np.isfinite(ois[ok]) & (ois[ok] > 0), ois[ok], np.nan)).ffill().to_numpy(dtype=float)
    highs = np.where(np.isfinite(highs), np.maximum(highs, np.maximum(opens, closes)), np.maximum(opens, closes))
    lows = np.where(np.isfinite(lows), np.minimum(lows, np.minimum(opens, closes)), np.minimum(opens, closes))
    days = vp_days(starts)
    rd = ReplayData(starts, opens, highs, lows, closes, days, [], {})
    if not len(starts):
        return rd
    ends = starts + _VP_BAR
    uniq = np.unique(days)
    rd.replay_days = [int(d) for d in uniq][-int(sessions):]
    dp = vp_price_changes(days, opens, closes)
    share = vp_buy_share(dp, vp_rolling_sigma(dp, sigma_bars))
    past_sizes, _ = vp_bucket_sizes(days, vols, int(uniq[-1]) + 1, buckets_per_day, adv_days)
    g = vp_fill_buckets(days, starts, vols, share, past_sizes)
    # 5-minute candles of the bars and their ATR
    cst = (starts // 300) * 300
    first = np.nonzero(np.concatenate([[True], cst[1:] != cst[:-1]]))[0]
    last = np.append(first[1:] - 1, len(cst) - 1)
    c_end = cst[first] + 300
    c_atr = candle_atr(cst[first], np.maximum.reduceat(highs, first), np.minimum.reduceat(lows, first),
                       closes[last], atr_period)
    tpv = (highs + lows + closes) / 3.0 * vols
    for d in rd.replay_days:
        idx = np.nonzero(days == d)[0]
        lo, hi = int(idx[0]), int(idx[-1]) + 1
        sizes_d, n_full = vp_bucket_sizes(days, vols, d, buckets_per_day, adv_days)
        size_d = sizes_d.get(d)
        if size_d:
            bd = vp_fill_buckets(days[lo:hi], starts[lo:hi], vols[lo:hi], share[lo:hi], {d: size_d})
            past = g["day"] < d
            n_past = int(past.sum())
            buy = np.concatenate([g["buy"][past], bd["buy"]])
            sell = np.concatenate([g["sell"][past], bd["sell"]])
            size = np.concatenate([g["size"][past], bd["size"]])
            vp = vp_series(buy, sell, size, window)
            today_ends = bd["end"] + _VP_BAR
        pv, vv = np.cumsum(tpv[lo:hi]), np.cumsum(vols[lo:hi])
        out = []
        b = (int(starts[lo]) // 300 + 1) * 300
        while b <= int(ends[hi - 1]):
            j = int(np.searchsorted(ends, b, side="right")) - 1      # last bar (any day) closed by b
            if j < lo:
                b += 300
                continue
            r = VpinResult(bars=j + 1, sessions=n_full)
            if not size_d:
                r.reason = "VPIN warm-up: no earlier session to size the buckets"
            else:
                r.bucket_size = size_d
                kt = int(np.searchsorted(today_ends, b, side="right"))
                k = n_past + kt
                r.buckets, r.buckets_today = k, kt
                if k < window:
                    r.reason = "VPIN warm-up: %d/%d buckets" % (k, window)
                else:
                    r.vpin = float(vp[k - 1])
                    v = vp[:k]
                    hist = v[np.isfinite(v)][:-1][-int(cdf_buckets):]
                    if len(hist) < min_history:
                        r.reason = "VPIN warm-up: %d/%d buckets of history" % (len(hist), min_history)
                    else:
                        r.cdf = float(((hist < r.vpin).sum() + 0.5 * (hist == r.vpin).sum()) / len(hist))
                        if b - int(ends[j]) > max_stale:
                            r.reason = "VPIN: no futures bars for %d min" % ((b - int(ends[j])) // 60)
                        elif kt < flow_buckets:
                            r.reason = "VPIN: %d/%d buckets completed today" % (kt, flow_buckets)
                        else:
                            r.flow = float((buy[k - flow_buckets:k] - sell[k - flow_buckets:k]).sum()
                                           / size[k - flow_buckets:k].sum())
                            r.ready, r.reason = True, "ok"
            vw = float(pv[j - lo] / vv[j - lo]) if vv[j - lo] > 0 else float("nan")
            ci = int(np.searchsorted(c_end, b, side="right")) - 1
            jt = int(np.searchsorted(ends, b - 900, side="right")) - 1          # 15 minutes earlier (OI filter)
            out.append(ReplayState(int(b), float(closes[j]), r, vw, float(c_atr[ci]) if ci >= 0 else float("nan"),
                                   float(ois[j]), float(ois[jt]) if jt >= 0 else float("nan"), int(starts[j])))
            b += 300
        rd.states[d] = out
    return rd


def _vp_signal(st, rule, cost=0.0):
    """S5 at a replay boundary, with the rule's thresholds, VWAP filter and entry filters (`cost`: round-trip
    cost in futures points, for the cost filter)."""
    s = s5_vpin(st.r, rule.cdf_min, rule.flow_min)
    if rule.vwap_filter:
        s = s5_vwap_filter(s, st.px, st.vwap)
    if rule.filtered:
        s = s5_entry_filters(s, st.px, st.vwap, st.atr, st.oi, st.oi_then, cost, rule.max_vwap_atr, rule.oi_confirm,
                             rule.max_cost_atr)
    return s


def _vp_minute_exit(rd, plan, i):
    """Run 1-minute bar i through a scalp plan: (exit price, exit time, reason, where) or None; `where` says
    which price of the bar it is: "open", "level" (a stop / target level or an extreme inside it) or "close".

    Inside a bar the price is taken to go open -> adverse extreme -> favourable extreme -> close, so a
    bar that touches both the stop and the target counts as a stop. A bar that opens beyond the stop
    exits at its open; a target fills at the target price; the time stop at the close of the bar that
    ends at the deadline."""
    st = int(rd.starts[i])
    o, h, lo, c = float(rd.opens[i]), float(rd.highs[i]), float(rd.lows[i]), float(rd.closes[i])
    worst, best = (lo, h) if plan.direction > 0 else (h, lo)
    for k, (px, t) in enumerate(((o, st), (worst, st + 20), (best, st + 40), (c, st + 59))):
        kind, level = scalp_exit(plan, px, t)
        where = ("open", "level", "level", "close")[k]
        if kind == "stop":
            return (px if k == 0 else level), t + 1, "breakeven stop" if plan.be_done else "stop", where
        if kind == "target":
            return level, t + 1, "target", where
        if kind == "time":                         # bars missing past the deadline: first price after it
            return px, t + 1, "time stop", where
    if plan.deadline and st + _VP_BAR >= plan.deadline:
        return c, st + _VP_BAR + 1, "time stop", "close"
    return None


def _vp_scan(rd, pos, i, hi, upto):
    """Feed the open position's 1-minute bars that ended by `upto` through its plan; next bar index."""
    while i < hi and int(rd.starts[i]) + _VP_BAR <= upto:
        hit = _vp_minute_exit(rd, pos.plan, i)
        i += 1
        if hit is not None:
            pos.exit, pos.exit_ts, pos.reason, pos.exit_at = hit
            pos.exit_bar = int(rd.starts[i - 1])
            break
    return i


def replay_rule(rd, rule, entry_start="09:30", entry_end="14:30", square_off="15:15", cooldown=1, max_entries=2,
                cost=0.0):
    """Trades of one rule over the replayed days, the way the strategy trades it: one position at a time,
    `max_entries` a day, `cooldown` full candles after an exit. An entry at a 5-minute boundary fills at
    that boundary's futures price. Scalp exits are checked on every 1-minute bar; the flow exit and the
    square-off at the 5-minute boundaries. Futures points only (the option's own stop is not simulated).
    `cost`: round-trip cost in futures points, used by the rule's cost filter."""
    trades = []
    for d in rd.replay_days:
        sts = rd.states.get(d) or []
        if not sts:
            continue
        hi = int(np.nonzero(rd.days == d)[0][-1]) + 1
        pos, entries, last_exit, i = None, 0, None, 0
        for st in sts:
            b, hhmm = st.ts, vp_hhmm(st.ts)
            if pos is not None and pos.plan is not None:
                i = _vp_scan(rd, pos, i, hi, b)
                if pos.exit_ts:
                    trades.append(pos)
                    pos, last_exit = None, pos.exit_ts
            if pos is not None:
                why = ""
                if hhmm >= square_off:
                    why = "square-off"
                elif rule.flow_exit and vpin_flow_against(st.r, pos.direction, rule.flow_min):
                    why = "flow exit %+.2f" % st.r.flow
                if why:
                    pos.exit_ts, pos.exit, pos.reason, pos.exit_bar, pos.exit_at = b, st.px, why, st.bar, "close"
                    trades.append(pos)
                    pos, last_exit = None, b + 1          # the live exit lands just after the boundary
            if pos is not None or not entry_start <= hhmm <= entry_end or entries >= int(max_entries):
                continue
            s = _vp_signal(st, rule, cost)
            if s.direction == 0 or any(a <= hhmm < z for a, z in rule.pause):
                continue
            if last_exit is not None:
                first_ok = (math.ceil(last_exit / 300.0 - 1e-9) + max(1, int(cooldown)) - 1) * 300
                if b - 300 < first_ok:
                    continue
            plan = None
            if rule.scalp:
                if rule.needs_atr and not st.atr > 0:
                    continue
                plan = scalp_plan(s.direction, st.px, st.atr, b, rule.target_atr, rule.stop_atr, rule.time_stop,
                                  rule.breakeven_atr)
            pos = ReplayTrade(s.direction, b, st.px, plan=plan, entry_bar=st.bar)
            entries += 1
            i = int(np.searchsorted(rd.starts, b, side="left"))
        if pos is not None:
            last_end = int(rd.starts[hi - 1]) + _VP_BAR
            if pos.plan is not None:
                _vp_scan(rd, pos, i, hi, last_end)
            if not pos.exit_ts:
                pos.exit_ts, pos.exit, pos.reason = last_end, float(rd.closes[hi - 1]), "end of data"
                pos.exit_bar, pos.exit_at = int(rd.starts[hi - 1]), "close"
            trades.append(pos)
    return trades


def replay_signals(rd, rule, entry_start="09:30", entry_end="14:30", horizons=(15, 30, 60), cost=0.0):
    """(ts, direction, cdf, flow, moves) for each S5 signal of the rule inside the entry window, whether or
    not it was traded; `moves` = {minutes: futures change over that many minutes in the signal's direction,
    NaN past the day's data}."""
    out = []
    for d in rd.replay_days:
        idx = np.nonzero(rd.days == d)[0]
        if not len(idx):
            continue
        lo = int(idx[0])
        ends_d = rd.starts[lo:int(idx[-1]) + 1] + _VP_BAR
        for st in rd.states.get(d) or []:
            if not entry_start <= vp_hhmm(st.ts) <= entry_end:
                continue
            s = _vp_signal(st, rule, cost)
            if s.direction == 0:
                continue
            moves = {}
            for h in horizons:
                t = st.ts + 60 * int(h)
                j = int(np.searchsorted(ends_d, t, side="right")) - 1 if t <= int(ends_d[-1]) else -1
                moves[int(h)] = s.direction * (float(rd.closes[lo + j]) - st.px) if j >= 0 else float("nan")
            out.append((st.ts, s.direction, st.r.cdf, st.r.flow, moves))
    return out


def pnl_stats(entry_times, net, replay_days):
    """n, win rate, average win / loss, payoff ratio (RR), expectancy and its standard error, total, and the
    totals of the first and second half of the replayed days, of trades entered at `entry_times` that made
    `net` each (points or rupees, after costs)."""
    net = np.asarray(net, dtype=float)
    nan = float("nan")
    out = {"n": len(net), "win": nan, "avg_win": nan, "avg_loss": nan, "rr": nan, "exp": nan, "se": nan,
           "total": 0.0, "half1": 0.0, "half2": 0.0}
    if not len(net):
        return out
    w, lo = net[net > 0], net[net <= 0]
    out["win"] = len(w) / float(len(net))
    out["avg_win"] = float(w.mean()) if len(w) else nan
    out["avg_loss"] = float(lo.mean()) if len(lo) else nan
    if len(w) and len(lo) and out["avg_loss"] < 0:
        out["rr"] = out["avg_win"] / -out["avg_loss"]
    out["exp"] = float(net.mean())
    out["se"] = float(net.std(ddof=1) / math.sqrt(len(net))) if len(net) > 1 else nan
    out["total"] = float(net.sum())
    split = replay_days[len(replay_days) // 2] if replay_days else None
    for ts, x in zip(entry_times, net):
        first_half = split is not None and int(vp_days([ts])[0]) < split
        out["half1" if first_half else "half2"] += float(x)
    return out


def replay_stats(trades, cost, replay_days):
    """pnl_stats of replayed trades in futures points, net of `cost` points a trade."""
    return pnl_stats([t.entry_ts for t in trades], [t.points - cost for t in trades], replay_days)


def replay_grid_rules(base):
    """`base` first, then variations that each change one setting of it (for the replay comparison)."""
    rules, seen = [base], {base.key()}

    def add(name, **kw):
        r = replace(base, name=name, **kw)
        if r.key() not in seen:
            seen.add(r.key())
            rules.append(r)

    for cdf, flow in ((0.80, 0.15), (0.90, 0.25)):
        add("VPIN pct>=%d flow>=%.2f" % (round(cdf * 100), flow), cdf_min=cdf, flow_min=flow)
    add("VWAP filter %s" % ("off" if base.vwap_filter else "on"), vwap_filter=not base.vwap_filter)
    if base.pause:
        add("no entry pause", pause=())
    else:
        add("entry pause 11:30-13:15", pause=(("11:30", "13:15"),))
    if base.target_atr > 0 or base.stop_atr > 0:
        for t in (1.0, 1.5, 2.0):
            add("target %.1f ATR" % t, target_atr=t)
        for s in (0.75, 1.0, 1.5):
            add("stop %s ATR" % ("%.2f" % s).rstrip("0").rstrip("."), stop_atr=s)
        for m in (0, 10, 20, 30):
            add("time stop %d min" % m if m else "no time stop", time_stop=m)
        add("no breakeven" if base.breakeven_atr > 0 else "breakeven at 1.0 ATR",
            breakeven_atr=0.0 if base.breakeven_atr > 0 else 1.0)
        add("S5 exits only (no target/stop/time)", target_atr=0.0, stop_atr=0.0, time_stop=0, breakeven_atr=0.0)
    else:
        add("scalp: target 1.0 / stop 1.0 ATR, 20 min", target_atr=1.0, stop_atr=1.0, time_stop=20)
        add("scalp: target 1.5 / stop 1.0 ATR, 20 min", target_atr=1.5, stop_atr=1.0, time_stop=20)
        add("scalp: target 2.0 / stop 1.0 ATR, 30 min", target_atr=2.0, stop_atr=1.0, time_stop=30)
    add("flow exit %s" % ("off" if base.flow_exit else "on"), flow_exit=not base.flow_exit)
    add("no OI filter" if base.oi_confirm else "OI must rise over 15 min", oi_confirm=not base.oi_confirm)
    if base.max_vwap_atr > 0:
        add("no stretch filter", max_vwap_atr=0.0)
    for x in (1.5, 3.0):
        add("at most %.1f ATR past VWAP" % x, max_vwap_atr=x)
    if base.max_cost_atr > 0:
        add("no cost filter", max_cost_atr=0.0)
    for x in (0.15, 0.25):
        add("costs at most %.2f ATR" % x, max_cost_atr=x)
    return rules


def vpin_replay(df, sessions, entry_start="09:30", entry_end="14:30", square_off="15:15", cooldown=1,
                max_entries=2, flow_exit=True, cdf_min=0.80, flow_min=0.15, horizons=(15, 30, 60), rule=None,
                atr_period=14, cost=0.0, **vpin_kw):
    """Replay S5 over the last `sessions` sessions of 1-minute futures bars (see replay_rule), with the
    given thresholds and flow exit, or with `rule`. Returns (trades, signals, replayed IST day numbers)."""
    rd = vpin_states(df, sessions, atr_period, **vpin_kw)
    if rule is None:
        rule = ReplayRule("S5", cdf_min, flow_min, flow_exit=flow_exit)
    return (replay_rule(rd, rule, entry_start, entry_end, square_off, cooldown, max_entries, cost),
            replay_signals(rd, rule, entry_start, entry_end, horizons, cost), rd.replay_days)


# --------------------------------------------------------------------------- #
# replayed trades on real option prices (VPIN_REPLAY_OPTIONS)
# --------------------------------------------------------------------------- #
@dataclass
class OptionFill:
    side: str                          # CE / PE
    expiry: object                     # date
    strike: float
    source: str                        # "expired" (expired-options data) or "listed" (intraday data by security id)
    entry: float                       # option prices, slippage included
    exit: float
    qty: int
    charges: float                     # Rs, round trip
    code: int = 1                      # rank of the expiry from the trade's day (1 = nearest)

    @property
    def gross(self):
        return (self.exit - self.entry) * self.qty

    @property
    def net(self):
        return self.gross - self.charges


def _op_bar(ser, m, exact=False, back=180):
    """Index of the bar of `ser` that starts at `m`, else (unless `exact`) of the last bar up to `back` seconds
    before it; -1 if there is none."""
    ts = ser["ts"]
    k = int(np.searchsorted(ts, int(m), side="right")) - 1
    if k < 0:
        return -1
    if int(ts[k]) == int(m):
        return k
    return -1 if exact or int(m) - int(ts[k]) > back else k


def implied_days(premium, spot, strike, iv_pct, call=True):
    """Days to expiry that make an option worth `premium` at this implied volatility (Bachelier, no rates). Used to
    check which expiry a series of the expired-options data really belongs to."""
    p, s0, k, iv = _vp_num(premium), _vp_num(spot), _vp_num(strike), _vp_num(iv_pct)
    sd_year = s0 * iv / 100.0
    x = (s0 - k) if call else (k - s0)
    if not (p > 0 and sd_year > 0 and math.isfinite(x)):
        return float("nan")
    if p <= max(x, 0.0):
        return 0.0

    def value(t):
        sd = sd_year * math.sqrt(t)
        d = x / sd
        return x * 0.5 * (1.0 + math.erf(d / _VP_SQRT2)) + sd * math.exp(-0.5 * d * d) / math.sqrt(2.0 * math.pi)

    lo, hi = 1e-8, 2.0
    if value(hi) < p:
        return float("nan")
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if value(mid) < p:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi) * 365.0


def expiry_code_verdict(checks, flag):
    """(median of implied minus assumed days to expiry, number of checks, ok) over OptionReplay.checks. ok is False
    when the premiums sit about an expiry away from the contracts assumed: Dhan's expiry codes are mapped wrongly."""
    gaps = []
    for c in checks:
        left = (epoch_from_ist(at(c[8], "15:30")) - c[3]) / 86400.0
        if math.isfinite(c[9]):
            gaps.append(c[9] - left)
    if not gaps:
        return float("nan"), 0, True
    med = float(np.median(gaps))
    return med, len(gaps), abs(med) <= (3.5 if flag == "WEEK" else 10.0)


class OptionReplay:
    """Prices replayed futures trades on the option the strategy would have bought, from Dhan's 1-minute option
    bars, so the replay shows rupees after time decay, the option's real delta, spread and charges.

    Contract: the nearest expiry at least `min_days` calendar days after the trade's day (1 = never the one that
    expires that day, as live), strike = ATM at the entry (closest to the index; ties: the lower strike) moved
    `offset` strikes in the money (CE lower, PE higher). An expired contract comes from the expired-options
    (rolling) data, whose series are relative to each minute's ATM ("ATM", "ATM+1", ...): the strike is followed
    across those labels, and which way "+1" points is learnt from the data. A contract still listed comes from
    the intraday data of its security id.

    Prices: entry = the option's close in the 1-minute bar whose futures close was the entry; exit = the option's
    close, open, or (for a target / stop level inside a bar) the same fraction of its range as the level was of
    the futures bar's range. `slip_pct` % of the premium per side (at least 2 ticks) is added against the trade;
    `charges(buy_value, sell_value)` gives the round-trip charges in rupees.

    Fetchers, each returning (series or None, short reason): rolling(day, flag, code, label, side),
    listed(expiry, strike, side) and index(); strikes(expiry, side) lists the listed strikes. A series is a dict
    of numpy arrays: ts (bar start, epoch seconds, ascending), open, high, low, close, strike."""

    def __init__(self, rd, expiries, flag, step, today, qty, rolling, listed, index, strikes, charges, slip_pct=0.2,
                 tick=0.05, max_calls=1500, progress=None):
        self.rd = rd
        self.expiries = sorted(expiries)
        self.flag = flag
        self.step = float(step)
        self.today = today
        self.qty = int(qty)
        self.fetch_rolling, self.fetch_listed, self.fetch_index = rolling, listed, index
        self.strikes = strikes
        self.charges = charges
        self.slip_pct = float(slip_pct)
        self.tick = float(tick)
        self.max_calls = int(max_calls)
        self.progress = progress
        self.calls = 0
        self.sign = {"CE": 0, "PE": 0}       # +1: "ATM+1" is the next higher strike, -1: the next lower, 0: not known
        self.checks = []                     # (day, code, side, bar, strike, premium, iv, spot, expiry, implied days)
        self._cache = {}

    # ------------------------------------------------------------ data
    def _fetch(self, key, fn, *args):
        if key in self._cache:
            return self._cache[key]
        if self.calls >= self.max_calls:
            return None, "option-data call limit reached"
        self.calls += 1
        try:
            ser, why = fn(*args)
        except Exception as e:  # a fetcher bug or a malformed answer must not end the replay
            ser, why = None, "error %s" % type(e).__name__
        if ser is not None and not len(ser.get("ts", ())):
            ser, why = None, "no bars"
        self._cache[key] = (ser, why if ser is None else "")
        if self.progress is not None and self.calls % 50 == 0:
            self.progress(self.calls)
        return self._cache[key]

    def _rolling(self, day, code, label, side):
        ser, why = self._fetch(("roll", day, code, label, side), self.fetch_rolling, day, self.flag, code, label, side)
        if ser is not None and label == "ATM" and ("chk", day, code, side) not in self._cache:
            self._cache[("chk", day, code, side)] = True
            self._check(ser, day, code, side)
        return ser, why

    def _check(self, ser, day, code, side):
        """Record, for a few series (expiry days first), the expiry their prices imply next to the one assumed."""
        exp_day = day in self.expiries
        if len(self.checks) >= 6 or (not exp_day and len(self.checks) >= 3):
            return
        upcoming = [e for e in self.expiries if e >= day]
        if len(upcoming) < code or "iv" not in ser or "spot" not in ser:
            return
        for k in range(len(ser["ts"])):
            if vp_hhmm(ser["ts"][k]) < "09:30":
                continue
            days = implied_days(ser["close"][k], ser["spot"][k], ser["strike"][k], ser["iv"][k], side == "CE")
            if math.isfinite(days):
                self.checks.append((day, code, side, int(ser["ts"][k]), float(ser["strike"][k]),
                                    float(ser["close"][k]), float(ser["iv"][k]), float(ser["spot"][k]),
                                    upcoming[code - 1], days))
                return

    def _rolling_bar(self, day, code, side, strike, m, exact):
        """(series, index, reason) of strike `strike` at minute `m` in the expired-options data."""
        atm, why = self._rolling(day, code, "ATM", side)
        if atm is None:
            return None, -1, why
        ka = _op_bar(atm, m)
        if ka < 0:
            return None, -1, "no option bar"
        ref = float(atm["strike"][ka])
        if abs(ref - strike) < 1e-6:
            k = _op_bar(atm, m, exact)
            return (atm, k, "") if k >= 0 else (None, -1, "no option bar")
        j = int(round((strike - ref) / self.step)) if self.step > 0 else 0
        if j == 0 or abs(j) > (10 if code == 1 else 3):
            return None, -1, "strike outside the data's ATM range"
        for s in ([self.sign[side]] if self.sign[side] else [1, -1]):
            ser, why = self._rolling(day, code, "ATM%+d" % (j * s), side)
            if ser is None:
                continue
            k = _op_bar(ser, m, exact)
            if k >= 0 and abs(float(ser["strike"][k]) - strike) < 1e-6:
                self.sign[side] = s
                return ser, k, ""
        return None, -1, why if ser is None else "strike not found in the data"

    def _listed_bar(self, expiry, side, strike, m, exact):
        ser, why = self._fetch(("list", expiry, strike, side), self.fetch_listed, expiry, strike, side)
        if ser is None:
            return None, -1, why
        k = _op_bar(ser, m, exact)
        return (ser, k, "") if k >= 0 else (None, -1, "no option bar")

    def spot(self, m):
        ser, _ = self._fetch(("index",), self.fetch_index)
        if ser is None:
            return float("nan")
        k = _op_bar(ser, m)
        return float(ser["close"][k]) if k >= 0 else float("nan")

    # ----------------------------------------------------------- pricing
    def contract(self, day, side, offset=0, min_days=1, m0=None):
        """(expiry, code, strike or None, source, reason) of the option bought on `day` (strike: listed ones only)."""
        exp, code = expiry_for(self.expiries, day, min_days)
        if exp is None:
            return None, 0, None, "", "no expiry far enough"
        if exp < self.today:
            return exp, code, None, "expired", "" if code <= 3 else "expiry beyond the data's far one"
        ks = self.strikes(exp, side) or []
        if not ks:
            return exp, code, None, "listed", "contract not in the instrument master"
        spot = self.spot(m0)
        if not spot > 0:
            return exp, code, None, "listed", "no index price"
        i = min(range(len(ks)), key=lambda n: (abs(ks[n] - spot), ks[n]))
        far = abs(ks[i] - spot) > max(self.step, 1e-9) + 1e-9         # the listed strikes do not reach the index
        i += -int(offset) if side == "CE" else int(offset)
        if far or not 0 <= i < len(ks):
            return exp, code, None, "listed", "strike outside the listed range"
        return exp, code, float(ks[i]), "listed", ""

    def price(self, trade, offset=0, min_days=1):
        """(OptionFill or None, reason) for one replayed trade."""
        side = "CE" if trade.direction > 0 else "PE"
        day = ist_from_epoch(trade.entry_ts).date()
        m0 = int(trade.entry_bar) if trade.entry_bar else int(trade.entry_ts) - _VP_BAR
        exp, code, strike, source, why = self.contract(day, side, offset, min_days, m0)
        if why:
            return None, why
        if source == "expired":
            atm, why = self._rolling(day, code, "ATM", side)
            if atm is None:
                return None, why
            k = _op_bar(atm, m0)
            if k < 0:
                return None, "no option bar"
            strike = float(atm["strike"][k]) + (-int(offset) if side == "CE" else int(offset)) * self.step

            def bar(m, exact):
                return self._rolling_bar(day, code, side, strike, m, exact)
        else:
            def bar(m, exact):
                return self._listed_bar(exp, side, strike, m, exact)
        ser, k, why = bar(m0, False)
        if ser is None:
            return None, why
        raw_in = float(ser["close"][k])
        raw_out, why = self._exit_price(trade, bar)
        if not (raw_in > 0 and raw_out > 0):
            return None, why or "no option price"
        entry = raw_in + max(2 * self.tick, raw_in * self.slip_pct / 100.0)
        out = max(self.tick, raw_out - max(2 * self.tick, raw_out * self.slip_pct / 100.0))
        return OptionFill(side, exp, strike, source, entry, out, self.qty,
                          float(self.charges(entry * self.qty, out * self.qty)), code), ""

    def _exit_price(self, trade, bar):
        m = int(trade.exit_bar) if trade.exit_bar else int(trade.exit_ts) - _VP_BAR
        if trade.exit_at in ("open", "level"):
            ser, k, _ = bar(m, True)
            if ser is not None:
                o, h, lo = float(ser["open"][k]), float(ser["high"][k]), float(ser["low"][k])
                if trade.exit_at == "open":
                    return o, ""
                i = int(np.searchsorted(self.rd.starts, m, side="left"))
                if i < len(self.rd.starts) and int(self.rd.starts[i]) == m:
                    fh, fl = float(self.rd.highs[i]), float(self.rd.lows[i])
                    f = 0.5 if fh <= fl else min(1.0, max(0.0, (float(trade.exit) - fl) / (fh - fl)))
                    return lo + (f if trade.direction > 0 else 1.0 - f) * (h - lo), ""
        ser, k, why = bar(m, False)
        if ser is None:
            return float("nan"), why
        return float(ser["close"][k]), ""

    def price_all(self, trades, offset=0, min_days=1):
        """[(OptionFill or None, reason)] for `trades`."""
        return [self.price(t, offset, min_days) for t in trades]


def option_stats(trades, fills, replay_days):
    """pnl_stats in rupees of the trades that could be priced on the option."""
    got = [(t, f) for t, (f, _) in zip(trades, fills) if f is not None]
    return pnl_stats([t.entry_ts for t, _ in got], [f.net for _, f in got], replay_days)


def option_reasons(fills):
    """{reason: count} of the trades that could not be priced."""
    out = {}
    for f, why in fills:
        if f is None:
            out[why or "unknown"] = out.get(why or "unknown", 0) + 1
    return out


# =============================================================================
# module: broker.py
# =============================================================================
"""
broker.py - rate-limited, retrying wrapper around the official `dhanhq` SDK.

* Every REST call goes through the SDK (dhanhq 2.3.x). The SDK's HTTP parser is
  wrapped so failures keep their HTTP status and error body.
* Per-category token buckets keep us under Dhan's limits:
  Order APIs 10/s, Data APIs 5/s, Market Quote 1/s, Option Chain 1 per 3 s,
  Non-trading APIs 20/s (we run a little below each).
* Idempotent calls (reads, cancel, modify) retry with backoff on rate-limit and
  transient errors. Order *placement* is never blindly retried: after an
  unclear failure the caller looks the order up by its correlation id first.
"""

import logging
import random
import threading
import time
from dataclasses import dataclass

log = logging.getLogger("nbcb.broker")

AUTH_CODES = {"DH-901", "DH-902", "807", "808", "809", "810"}
RATE_CODES = {"DH-904", "805", "RL001"}
TRANSIENT_CODES = {"DH-908", "DH-909", "DH-910", "800"}
NOT_SUBSCRIBED_CODES = {"806"}


class RateLimiter:
    """Token bucket: `rate` calls per second, up to `burst` back-to-back."""

    def __init__(self, rate, burst=1.0):
        self.interval = 1.0 / float(rate)
        self.capacity = max(1.0, float(burst))
        self.tokens = self.capacity
        self.updated = time.monotonic()
        self.lock = threading.Lock()

    def acquire(self):
        while True:
            with self.lock:
                now = time.monotonic()
                self.tokens = min(self.capacity, self.tokens + (now - self.updated) / self.interval)
                self.updated = now
                if self.tokens >= 1.0:
                    self.tokens -= 1.0
                    return
                wait = (1.0 - self.tokens) * self.interval
            time.sleep(min(max(wait, 0.01), 5.0))


@dataclass
class ApiResult:
    ok: bool
    data: object = None
    code: str = ""
    message: str = ""
    http_status: int = 0
    kind: str = ""          # auth | rate | transient | not_subscribed | input | order | data | unknown

    def short(self):
        if self.ok:
            return "ok"
        return "%s %s %s (http %s)" % (self.kind, self.code, (self.message or "")[:160], self.http_status)


def _first(x):
    if isinstance(x, list):
        return x[0] if x else None
    return x


def _fn_name(fn):
    try:
        return fn.__name__
    except AttributeError:
        return "?"


class Broker:
    def __init__(self, dhan, cfg):
        self.dhan = dhan
        self.cfg = cfg
        http = dhan.dhan_http
        http.timeout = float(cfg.HTTP_TIMEOUT_SECONDS)
        self._wrap_parser(http)
        self.lim = {
            "order": RateLimiter(cfg.ORDER_RATE_PER_SEC, burst=2),
            "data": RateLimiter(cfg.DATA_RATE_PER_SEC, burst=1),
            "quote": RateLimiter(1.0 / cfg.QUOTE_MIN_INTERVAL_SECONDS, burst=1),
            "chain": RateLimiter(1.0 / cfg.OPTION_CHAIN_MIN_INTERVAL_SECONDS, burst=1),
            "other": RateLimiter(cfg.NON_TRADING_RATE_PER_SEC, burst=3),
        }
        self.calls = {k: 0 for k in self.lim}
        self.auth_failed = False
        self.not_subscribed = False
        self.last_http_date = None

    # ------------------------------------------------------------------ infra
    def _wrap_parser(self, http):
        orig = http._parse_response
        broker = self

        def parse(response):
            out = orig(response)
            try:
                out["http_status"] = int(response.status_code)
                broker.last_http_date = response.headers.get("Date")
                if out.get("status") != "success":
                    try:
                        out["raw"] = response.json()
                    except Exception:
                        out["raw"] = (response.text or "")[:500]
            except Exception:
                pass
            return out

        http._parse_response = parse

    @staticmethod
    def _error_fields(obj):
        """Pull (code, message) out of the various Dhan error shapes."""
        if isinstance(obj, dict):
            if obj.get("errorCode") or obj.get("error_code"):
                return (str(obj.get("errorCode") or obj.get("error_code")),
                        str(obj.get("errorMessage") or obj.get("error_message") or obj.get("errorType") or ""))
            inner = obj.get("data")
            if isinstance(inner, dict):
                for k, v in inner.items():
                    if str(k).isdigit():
                        return str(k), str(v)
                if inner.get("errorCode"):
                    return str(inner.get("errorCode")), str(inner.get("errorMessage", ""))
            rem = obj.get("remarks")
            if isinstance(rem, dict) and (rem.get("error_code") or rem.get("errorCode")):
                return (str(rem.get("error_code") or rem.get("errorCode")),
                        str(rem.get("error_message") or rem.get("errorMessage") or ""))
        return "", ""

    def _to_result(self, resp):
        if not isinstance(resp, dict):
            return ApiResult(False, kind="unknown", message=str(resp)[:300])
        hs = int(resp.get("http_status") or 0)
        data = resp.get("data")
        if resp.get("status") == "success":
            # Data APIs wrap their payload: {"data": X, "status": "success"|"failed"}
            if isinstance(data, dict) and "data" in data and "status" in data and len(data) <= 3:
                if str(data.get("status")).lower() == "success":
                    return ApiResult(True, data.get("data"), http_status=hs)
                code, msg = self._error_fields(data)
                return self._classify(code, msg or str(data)[:300], hs)
            return ApiResult(True, data, http_status=hs)
        code, msg = self._error_fields(resp.get("raw"))
        if not code:
            code, msg2 = self._error_fields({"remarks": resp.get("remarks")})
            msg = msg or msg2
        if not msg:
            msg = str(resp.get("remarks") or resp.get("raw") or "")[:300]
        return self._classify(code, msg, hs)

    def _classify(self, code, msg, hs):
        code = (code or "").strip()
        if code in AUTH_CODES or hs in (401, 403):
            kind = "auth"
        elif code in RATE_CODES or hs == 429:
            kind = "rate"
        elif code in NOT_SUBSCRIBED_CODES:
            kind = "not_subscribed"
        elif code in TRANSIENT_CODES or hs >= 500 or hs == 0:
            kind = "transient"          # hs == 0: network error / timeout inside the SDK
        elif code == "DH-905":
            kind = "input"
        elif code == "DH-906":
            kind = "order"
        elif code == "DH-907":
            kind = "data"
        else:
            kind = "unknown"
        return ApiResult(False, None, code, msg, hs, kind)

    def call(self, category, fn, *args, idempotent=True, retries=3, **kwargs):
        attempt = 0
        while True:
            self.lim[category].acquire()
            self.calls[category] += 1
            try:
                resp = fn(*args, **kwargs)
            except Exception as e:  # SDK raises ValueError on local validation errors
                resp = {"status": "failure", "remarks": "%s: %s" % (type(e).__name__, e), "data": "",
                        "http_status": -1}
            res = self._to_result(resp)
            if res.ok:
                return res
            if res.kind == "auth":
                self.auth_failed = True
                log.critical("AUTH error from Dhan (%s). Token expired/invalid? New orders impossible.", res.short())
                return res
            if res.kind == "not_subscribed":
                self.not_subscribed = True
            if res.http_status == -1:
                res.kind = "input"
                return res
            retryable = res.kind == "rate" or (idempotent and res.kind == "transient")
            if not retryable or attempt >= retries:
                return res
            delay = (1.0 if res.kind == "rate" else 0.4) * (2 ** attempt) + random.uniform(0, 0.2)
            log.warning("API %s retry %d in %.1fs: %s", _fn_name(fn), attempt + 1, delay, res.short())
            time.sleep(delay)
            attempt += 1

    # ------------------------------------------------------------- accounts
    def fund_limits(self):
        return self.call("other", self.dhan.get_fund_limits)

    def positions(self):
        r = self.call("other", self.dhan.get_positions)
        if r.ok and not isinstance(r.data, list):
            r.data = [] if not r.data else [r.data] if isinstance(r.data, dict) else []
        return r

    def order_list(self):
        r = self.call("other", self.dhan.get_order_list)
        if r.ok and not isinstance(r.data, list):
            r.data = [] if not r.data else [r.data] if isinstance(r.data, dict) else []
        return r

    def order_by_id(self, order_id):
        r = self.call("other", self.dhan.get_order_by_id, str(order_id))
        if r.ok:
            r.data = _first(r.data)
        return r

    def order_by_tag(self, tag):
        r = self.call("other", self.dhan.get_order_by_correlationID, str(tag), retries=1)
        if r.ok:
            r.data = _first(r.data)
        return r

    def trade_book(self):
        return self.call("other", self.dhan.get_trade_book)

    def kill_switch_status(self):
        return self.call("other", self.dhan.status_kill_switch, retries=1)

    def set_pnl_exit(self, profit_value, loss_value):
        return self.call("other", self.dhan.set_pnl_exit, profit_value, loss_value, ["INTRADAY"], False)

    # ---------------------------------------------------------------- orders
    def place_order(self, **kw):
        return self.call("order", self.dhan.place_order, idempotent=False, **kw)

    def modify_order(self, order_id, order_type, quantity, price, trigger_price, validity="DAY", leg_name="NA"):
        return self.call("order", self.dhan.modify_order, str(order_id), order_type, leg_name, int(quantity),
                         float(price), float(trigger_price), 0, validity, retries=2)

    def cancel_order(self, order_id):
        return self.call("order", self.dhan.cancel_order, str(order_id), retries=2)

    def place_super_order(self, **kw):
        return self.call("order", self.dhan.place_super_order, idempotent=False, **kw)

    def modify_super_order(self, order_id, leg_name, **kw):
        return self.call("order", self.dhan.modify_super_order, str(order_id), kw.pop("order_type", "LIMIT"),
                         leg_name, retries=2, **kw)

    def cancel_super_order(self, order_id, leg):
        return self.call("order", self.dhan.cancel_super_order, str(order_id), leg, retries=2)

    def super_order_list(self):
        return self.call("other", self.dhan.get_super_order_list)

    # ------------------------------------------------------------ market data
    def intraday(self, security_id, segment, instrument, from_date, to_date, interval=5, oi=False):
        return self.call("data", self.dhan.intraday_minute_data, str(security_id), segment, instrument,
                         from_date, to_date, interval=int(interval), oi=bool(oi))

    def rolling_option(self, under_id, expiry_flag, expiry_code, strike, option_type, from_date, to_date, interval=1):
        """Expired options data (/charts/rollingoption): 1-minute bars of the option `strike` ("ATM", "ATM+1", ...)
        of the underlying's `expiry_code` (1 near, 2 next, 3 far) WEEK / MONTH expiry; option_type CALL / PUT.
        One day per call."""
        try:
            fn = self.dhan.expired_options_data
        except AttributeError:
            return ApiResult(False, kind="input", message="this dhanhq version has no expired_options_data")
        return self.call("data", fn, str(under_id), "NSE_FNO", "OPTIDX", expiry_flag, int(expiry_code), strike,
                         option_type, ["open", "high", "low", "close", "iv", "spot", "strike"], from_date, to_date,
                         interval=int(interval))

    def expiry_list(self, under_id, under_segment):
        return self.call("chain", self.dhan.expiry_list, int(under_id), under_segment)

    def option_chain(self, under_id, under_segment, expiry):
        return self.call("chain", self.dhan.option_chain, int(under_id), under_segment, expiry)

    def quote(self, segment, ids):
        """Full market quote: returns {security_id(str): quote_dict}."""
        r = self.call("quote", self.dhan.quote_data, {segment: [int(i) for i in ids]})
        if r.ok:
            seg = (r.data or {}).get(segment, {}) if isinstance(r.data, dict) else {}
            r.data = {str(k): v for k, v in seg.items()}
        return r


# =============================================================================
# module: data.py
# =============================================================================
"""
data.py - clock, instrument master, historical candles, candle store, option selection.

Nothing here writes to disk: the instrument master is downloaded into memory
(the SDK's fetch_security_list() writes a CSV file, which Dhan Cloud blocks).
"""

import io
import logging
import math
import time
from dataclasses import dataclass
from datetime import date, datetime, time as dtime, timedelta, timezone

import numpy as np
import pandas as pd
import requests

log = logging.getLogger("nbcb.data")

IST = timezone(timedelta(hours=5, minutes=30))
CANDLE_SECONDS = 300


# --------------------------------------------------------------------------- #
# clock
# --------------------------------------------------------------------------- #
class Clock:
    """Wall clock in IST, with an optional correction measured against Dhan's servers."""

    def __init__(self):
        self.offset = 0.0

    def ts(self):
        return datetime.now(timezone.utc).timestamp() + self.offset

    def now(self):
        return datetime.fromtimestamp(self.ts(), IST).replace(tzinfo=None)

    def calibrate(self, http_date_header, max_apply=120.0, min_apply=1.5):
        """Use an HTTP `Date` header (1 s resolution) to detect gross clock skew."""
        if not http_date_header:
            return None
        try:
            from email.utils import parsedate_to_datetime
            server = parsedate_to_datetime(http_date_header).timestamp() + 0.5
            skew = server - datetime.now(timezone.utc).timestamp()
            if min_apply <= abs(skew) <= max_apply:
                self.offset = skew
            return skew
        except Exception:
            return None


def ist_from_epoch(ts):
    return datetime.fromtimestamp(float(ts), IST).replace(tzinfo=None)


def epoch_from_ist(dt):
    return dt.replace(tzinfo=IST).timestamp()


def parse_hhmm(s):
    h, m = str(s).split(":")[:2]
    return dtime(int(h), int(m))


def at(d, hhmm):
    return datetime.combine(d, parse_hhmm(hhmm))


# --------------------------------------------------------------------------- #
# trading calendar
# --------------------------------------------------------------------------- #
class Calendar:
    def __init__(self, holidays, session_start="09:15", session_end="15:30"):
        self.holidays = set()
        for h in holidays or []:
            try:
                self.holidays.add(date.fromisoformat(str(h)))
            except ValueError:
                log.warning("Ignoring bad holiday date %r", h)
        self.start = parse_hhmm(session_start)
        self.end = parse_hhmm(session_end)

    def is_trading_day(self, d):
        return d.weekday() < 5 and d not in self.holidays

    def next_trading_day(self, d):
        d = d + timedelta(days=1)
        while not self.is_trading_day(d):
            d += timedelta(days=1)
        return d

    def last_candle_start(self, d):
        return datetime.combine(d, self.end) - timedelta(seconds=CANDLE_SECONDS)

    def next_candle_starts(self, last_start, n):
        """The next n 5-min candle start times inside market hours after `last_start`."""
        out = []
        t = last_start
        while len(out) < n:
            t = t + timedelta(seconds=CANDLE_SECONDS)
            if t.time() < self.start or t > self.last_candle_start(t.date()) or not self.is_trading_day(t.date()):
                d = t.date() if (t.time() < self.start and self.is_trading_day(t.date())) else self.next_trading_day(t.date())
                t = datetime.combine(d, self.start)
            out.append(t)
        return out


# --------------------------------------------------------------------------- #
# instrument master
# --------------------------------------------------------------------------- #
MASTER_COLS = ["EXCH_ID", "SEGMENT", "SECURITY_ID", "INSTRUMENT", "UNDERLYING_SECURITY_ID", "UNDERLYING_SYMBOL",
               "SYMBOL_NAME", "DISPLAY_NAME", "LOT_SIZE", "SM_EXPIRY_DATE", "STRIKE_PRICE", "OPTION_TYPE",
               "TICK_SIZE"]


@dataclass
class Contract:
    security_id: str
    segment: str            # IDX_I / NSE_FNO
    instrument: str         # INDEX / FUTIDX / OPTIDX
    symbol: str
    display: str
    underlying: str
    lot_size: int
    tick_size: float        # rupees
    expiry: object = None   # date or None
    strike: float = 0.0
    option_type: str = ""

    def label(self):
        return self.display or self.symbol


def normalise_tick(raw):
    """Dhan's master gives F&O tick sizes in paise (5.0 = Rs 0.05) and index ticks in rupees."""
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return 0.05
    if v <= 0:
        return 0.05
    return v / 100.0 if v >= 1.0 else v


def download_master(url, underlyings, timeout=90, tries=3):
    """Download the detailed instrument master into memory and keep only the rows we need."""
    last = None
    for i in range(tries):
        try:
            r = requests.get(url, timeout=timeout)
            r.raise_for_status()
            df = pd.read_csv(io.BytesIO(r.content), usecols=lambda c: c in MASTER_COLS, dtype=str,
                             low_memory=False)
            del r
            return filter_master(df, underlyings)
        except (requests.RequestException, ValueError) as e:
            last = e
            log.warning("Instrument master download failed (%d/%d): %s", i + 1, tries, type(e).__name__)
            time.sleep(5 * (i + 1))
    raise IOError("instrument master unavailable: %s" % last)


def filter_master(df, underlyings):
    und = set(underlyings)
    df = df[df["EXCH_ID"] == "NSE"]
    idx = df[(df["SEGMENT"] == "I") & (df["SYMBOL_NAME"].isin(und))]
    drv = df[(df["INSTRUMENT"].isin(["FUTIDX", "OPTIDX"])) & (df["UNDERLYING_SYMBOL"].isin(und))]
    out = pd.concat([idx, drv], ignore_index=True)
    return out.reset_index(drop=True)


class InstrumentMaster:
    def __init__(self, df):
        self.df = df.copy()
        self.df["_expiry"] = pd.to_datetime(self.df["SM_EXPIRY_DATE"].str.slice(0, 10), format="%Y-%m-%d",
                                            errors="coerce").dt.date
        self.df["_strike"] = pd.to_numeric(self.df["STRIKE_PRICE"], errors="coerce")
        self.by_id = {}
        for _, row in self.df.iterrows():
            self.by_id[str(row["SECURITY_ID"])] = row

    def _contract(self, row, underlying):
        seg = "IDX_I" if row["SEGMENT"] == "I" else "NSE_FNO"
        exp = row["_expiry"] if isinstance(row["_expiry"], date) and row["_expiry"].year > 1900 else None
        strike = float(row["_strike"]) if not pd.isna(row["_strike"]) else 0.0
        try:
            lot = int(float(row["LOT_SIZE"]))
        except (TypeError, ValueError):
            lot = 0
        return Contract(security_id=str(row["SECURITY_ID"]), segment=seg, instrument=str(row["INSTRUMENT"]),
                        symbol=str(row["SYMBOL_NAME"]), display=str(row["DISPLAY_NAME"]), underlying=underlying,
                        lot_size=lot, tick_size=normalise_tick(row["TICK_SIZE"]), expiry=exp, strike=strike,
                        option_type=str(row["OPTION_TYPE"]) if row["OPTION_TYPE"] in ("CE", "PE") else "")

    def spot(self, underlying):
        rows = self.df[(self.df["SEGMENT"] == "I") & (self.df["SYMBOL_NAME"] == underlying)]
        if rows.empty:
            raise LookupError("index %s not found in instrument master" % underlying)
        return self._contract(rows.iloc[0], underlying)

    def futures(self, underlying, today, roll_on_expiry_day=True):
        rows = self.df[(self.df["INSTRUMENT"] == "FUTIDX") & (self.df["UNDERLYING_SYMBOL"] == underlying)]
        rows = rows[rows["_expiry"].notna()]
        rows = rows[rows["_expiry"] > today] if roll_on_expiry_day else rows[rows["_expiry"] >= today]
        if rows.empty:
            raise LookupError("no live futures for %s" % underlying)
        return self._contract(rows.sort_values("_expiry").iloc[0], underlying)

    def by_security(self, security_id):
        row = self.by_id.get(str(security_id))
        if row is None:
            return None
        und = row["UNDERLYING_SYMBOL"] if row["SEGMENT"] != "I" else row["SYMBOL_NAME"]
        return self._contract(row, str(und))

    def option(self, underlying, expiry, strike, option_type):
        rows = self.df[(self.df["INSTRUMENT"] == "OPTIDX") & (self.df["UNDERLYING_SYMBOL"] == underlying)
                       & (self.df["_expiry"] == expiry) & (self.df["OPTION_TYPE"] == option_type)
                       & ((self.df["_strike"] - float(strike)).abs() < 1e-6)]
        if rows.empty:
            return None
        return self._contract(rows.iloc[0], underlying)

    def option_expiries(self, underlying):
        """Expiry dates of the underlying's listed options, oldest first."""
        rows = self.df[(self.df["INSTRUMENT"] == "OPTIDX") & (self.df["UNDERLYING_SYMBOL"] == underlying)]
        return sorted({d for d in rows["_expiry"] if pd.notna(d) and d.year > 1900})

    def option_strikes(self, underlying, expiry, option_type):
        """Listed strikes of one expiry and option type, ascending."""
        rows = self.df[(self.df["INSTRUMENT"] == "OPTIDX") & (self.df["UNDERLYING_SYMBOL"] == underlying)
                       & (self.df["_expiry"] == expiry) & (self.df["OPTION_TYPE"] == option_type)]
        return sorted({float(s) for s in rows["_strike"] if pd.notna(s)})


# --------------------------------------------------------------------------- #
# candles
# --------------------------------------------------------------------------- #
CANDLE_COLS = ["open", "high", "low", "close", "volume", "oi"]
_SESSION_LO, _SESSION_HI = 9 * 3600, 15 * 3600 + 30 * 60      # IST seconds of day (pre-open included)
_epoch_note = {"logged": False}


def epoch_shift(starts):
    """0 if the API's timestamps are true UTC epochs, 19800 if they are IST wall-clock epochs.

    Decided from the data itself: real candles fall inside market hours (IST)."""
    a = np.asarray(starts, dtype=np.int64)
    if a.size == 0:
        return 0
    tod_true = (a + 19800) % 86400
    if ((tod_true >= _SESSION_LO) & (tod_true < _SESSION_HI)).mean() >= 0.9:
        return 0
    tod_ist = a % 86400
    if ((tod_ist >= _SESSION_LO) & (tod_ist < _SESSION_HI)).mean() >= 0.9:
        if not _epoch_note["logged"]:
            _epoch_note["logged"] = True
            log.warning("History API timestamps look IST-shifted; correcting by -19800 s")
        return 19800
    return 0


def parse_intraday(payload, now_ts=None, closed_only=True, bar_seconds=CANDLE_SECONDS):
    """Dhan /charts/intraday arrays -> DataFrame indexed by candle start (UTC epoch seconds)."""
    if not isinstance(payload, dict) or not payload.get("timestamp"):
        return pd.DataFrame(columns=CANDLE_COLS)
    n = len(payload["timestamp"])

    def col(name):
        v = payload.get(name)
        if not isinstance(v, list) or len(v) != n:
            return [np.nan] * n
        return v

    df = pd.DataFrame({
        "open": col("open"), "high": col("high"), "low": col("low"), "close": col("close"),
        "volume": col("volume"), "oi": col("open_interest"),
    }, index=pd.Index([int(float(t)) for t in payload["timestamp"]], name="start"))
    shift = epoch_shift(df.index.to_numpy())
    if shift:
        df.index = df.index - shift
    df = df.apply(pd.to_numeric, errors="coerce")
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df = df.dropna(subset=["open", "high", "low", "close"])
    if closed_only and now_ts is not None:
        df = df[df.index + bar_seconds <= now_ts + 0.001]
    return df


class CandleStore:
    """Closed candles (5-min; 1-min for VPIN) of one instrument, keyed by candle start epoch."""

    def __init__(self, name, max_rows=3000):
        self.name = name
        self.max_rows = max_rows
        self.df = pd.DataFrame(columns=CANDLE_COLS + ["src"])

    def __len__(self):
        return len(self.df)

    def merge_api(self, api_df, overwrite_ticks=True):
        """Insert official candles; they replace tick-built ones for the same start."""
        if api_df is None or api_df.empty:
            return 0
        api = api_df[CANDLE_COLS].copy()
        api["src"] = "api"
        if self.df.empty:
            self.df = api
        else:
            keep = self.df.loc[~self.df.index.isin(api.index)] if overwrite_ticks else self.df
            if not overwrite_ticks:
                api = api.loc[~api.index.isin(self.df.index)]
            # live OI snapshots are kept when the API row has no OI
            if overwrite_ticks:
                common = self.df.index.intersection(api.index)
                for s in common:
                    if (pd.isna(api.at[s, "oi"]) or api.at[s, "oi"] <= 0) and not pd.isna(self.df.at[s, "oi"]):
                        api.at[s, "oi"] = self.df.at[s, "oi"]
            self.df = pd.concat([keep, api]).sort_index()
        self._trim()
        return len(api)

    def upsert(self, start, o, h, l, c, v, oi, src="tick"):
        row = {"open": float(o), "high": float(h), "low": float(l), "close": float(c),
               "volume": float(v), "oi": float(oi) if oi is not None else np.nan, "src": src}
        if start in self.df.index and self.df.at[start, "src"] == "api" and src != "api":
            if not pd.isna(row["oi"]) and (pd.isna(self.df.at[start, "oi"]) or self.df.at[start, "oi"] <= 0):
                self.df.at[start, "oi"] = row["oi"]
            return
        self.df.loc[int(start)] = row
        self.df = self.df.sort_index()
        self._trim()

    def _trim(self):
        if len(self.df) > self.max_rows:
            self.df = self.df.iloc[-self.max_rows:]

    def last_start(self):
        return int(self.df.index[-1]) if len(self.df) else None

    def has(self, start):
        return int(start) in self.df.index

    def tail(self, n):
        return self.df.iloc[-n:]

    def closes(self):
        return self.df["close"].to_numpy(dtype=float)

    def ois(self):
        return self.df["oi"].to_numpy(dtype=float)

    def ohlcv_for_kronos(self, n):
        t = self.df.iloc[-n:]
        x = t[["open", "high", "low", "close", "volume"]].astype(float).reset_index(drop=True)
        ts = pd.Series([ist_from_epoch(s) for s in t.index])
        return x, ts

    def today_rows(self, day):
        lo = epoch_from_ist(datetime.combine(day, dtime(0, 0)))
        return self.df[(self.df.index >= lo) & (self.df.index < lo + 86400)]


def session_vwap(store, day):
    """Fallback VWAP from today's candles (typical price x volume)."""
    t = store.today_rows(day)
    if t.empty:
        return float("nan")
    v = t["volume"].to_numpy(dtype=float)
    if np.nansum(v) <= 0:
        return float("nan")
    tp = (t["high"] + t["low"] + t["close"]).to_numpy(dtype=float) / 3.0
    return float(np.nansum(tp * v) / np.nansum(v))


def fetch_history(broker, contract, instrument, days_back, today, now_ts, oi, interval=5):
    """Closed candles for the last `days_back` calendar days up to now (toDate is exclusive)."""
    frm = (today - timedelta(days=int(days_back))).isoformat()
    to = (today + timedelta(days=1)).isoformat()
    r = broker.intraday(contract.security_id, contract.segment, instrument, frm, to, interval=interval, oi=oi)
    if not r.ok:
        return None, r
    return parse_intraday(r.data, now_ts=now_ts, closed_only=True, bar_seconds=60 * int(interval)), r


def bars_dict(df, strike=0.0):
    """Candles (parse_intraday) as the dict of arrays the option replay uses: ts, open, high, low, close, strike."""
    if df is None or not len(df):
        return None
    out = {"ts": df.index.to_numpy(dtype=np.int64)}
    for k in ("open", "high", "low", "close"):
        out[k] = df[k].to_numpy(dtype=float)
    out["strike"] = np.full(len(df), float(strike))
    return out


def parse_rolling(payload, side):
    """One leg ("CE" / "PE") of a /charts/rollingoption (expired options) answer -> dict of numpy arrays, oldest
    first: ts (bar start, UTC epoch seconds), open, high, low, close, strike, iv, spot. None when empty."""
    d = payload
    if isinstance(d, dict) and isinstance(d.get("data"), dict):
        d = d["data"]
    leg = d.get("ce" if side == "CE" else "pe") if isinstance(d, dict) else None
    if not isinstance(leg, dict) or not leg.get("timestamp"):
        return None
    n = len(leg["timestamp"])

    def col(name):
        v = leg.get(name)
        if not isinstance(v, list) or len(v) != n:
            return np.full(n, np.nan)
        return pd.to_numeric(pd.Series(v), errors="coerce").to_numpy(dtype=float)

    ts = np.array([int(float(t)) for t in leg["timestamp"]], dtype=np.int64)
    ts = ts - epoch_shift(ts)
    out = {k: col(k) for k in ("open", "high", "low", "close", "strike", "iv", "spot")}
    c = out["close"]
    ok = np.isfinite(c) & (c > 0) & np.isfinite(out["strike"])
    order = np.argsort(ts[ok], kind="stable")
    res = {"ts": ts[ok][order]}
    for k, v in out.items():
        res[k] = v[ok][order]
    c = res["close"]
    res["open"] = np.where(np.isfinite(res["open"]) & (res["open"] > 0), res["open"], c)
    res["high"] = np.fmax(np.fmax(res["high"], res["open"]), c)
    res["low"] = np.fmin(np.fmin(res["low"], res["open"]), c)
    return res if len(res["ts"]) else None


# --------------------------------------------------------------------------- #
# option selection
# --------------------------------------------------------------------------- #
def choose_expiry(expiries, today, min_days=1):
    """Nearest expiry at least `min_days` (>= 1) calendar days away: on an expiry's own day, the next one."""
    ds = []
    for e in expiries or []:
        try:
            ds.append(date.fromisoformat(str(e)[:10]))
        except ValueError:
            continue
    for d in sorted(ds):
        if (d - today).days >= max(1, int(min_days)):
            return d
    return None


def expiry_for(expiries, day, min_days=1):
    """(expiry, rank) of the option bought on `day`: the nearest expiry at least `min_days` (>= 1) calendar days
    after it, and its rank among the expiries on or after `day` (1 = the nearest; the expired-options data's
    expiryCode). (None, 0) if there is none."""
    upcoming = sorted(e for e in expiries if e >= day)
    for k, e in enumerate(upcoming):
        if (e - day).days >= max(1, int(min_days)):
            return e, k + 1
    return None, 0


def expiry_pattern(dates):
    """("WEEK" or "MONTH", weekday) of an underlying's option expiries: WEEK when its nearest ones are at most
    8 days apart; the weekday is the most common one (ties: the later day, as holidays move expiries earlier)."""
    ds = sorted(set(dates))
    gaps = [(b - a).days for a, b in zip(ds[:4], ds[1:4])]
    kind = "WEEK" if any(g <= 8 for g in gaps) else "MONTH"
    count = {}
    for d in ds[:8]:
        count[d.weekday()] = count.get(d.weekday(), 0) + 1
    return kind, (max(count, key=lambda w: (count[w], w)) if count else 1)


def past_expiries(kind, weekday, first, last, cal):
    """Expiry dates from `first` to `last`: every week's `weekday` (WEEK) or the last `weekday` of each month
    (MONTH), moved back to the previous trading day when that day is a holiday."""
    nominal = []
    if kind == "WEEK":
        d = first - timedelta(days=(first.weekday() - weekday) % 7)
        while d <= last + timedelta(days=7):
            nominal.append(d)
            d += timedelta(days=7)
    else:
        y, m = first.year, first.month
        while date(y, m, 1) <= last:
            nxt = date(y + (m == 12), m % 12 + 1, 1)
            d = nxt - timedelta(days=1)
            nominal.append(d - timedelta(days=(d.weekday() - weekday) % 7))
            y, m = nxt.year, nxt.month
    out = set()
    for d in nominal:
        while not cal.is_trading_day(d):
            d -= timedelta(days=1)
        if first <= d <= last:
            out.add(d)
    return sorted(out)


def replay_expiries(listed, first, cal):
    """(flag, expiries from `first` on) for replayed days: past expiries from the pattern of the listed ones
    (expiry_pattern, past_expiries) before the first listed expiry, then the listed ones themselves."""
    listed = sorted(set(listed))
    if not listed:
        return "WEEK", []
    kind, wd = expiry_pattern(listed)
    return kind, [d for d in past_expiries(kind, wd, first, listed[0], cal) if d < listed[0]] + listed


def strike_step(strikes):
    """The usual gap between listed strikes (the most common one; ties: the smaller)."""
    s = sorted(set(float(x) for x in strikes))
    count = {}
    for a, b in zip(s, s[1:]):
        g = round(b - a, 2)
        if g > 0:
            count[g] = count.get(g, 0) + 1
    return float(max(count, key=lambda g: (count[g], -g))) if count else 0.0


def pick_strike(chain, side, offset=0):
    """From an option-chain payload: (spot, strike, leg dict) of the ATM strike (closest to spot; ties: the
    lower) moved `offset` strikes in the money (CE: lower strikes, PE: higher). None if there is no such strike."""
    if not isinstance(chain, dict):
        return None
    spot = float(chain.get("last_price") or 0)
    oc = chain.get("oc") or {}
    if spot <= 0 or not oc:
        return None
    rows = []
    for k, v in oc.items():
        try:
            rows.append((float(k), v))
        except (TypeError, ValueError):
            continue
    if not rows:
        return None
    rows.sort(key=lambda r: r[0])
    i = min(range(len(rows)), key=lambda n: (abs(rows[n][0] - spot), rows[n][0]))
    i += -int(offset) if side == "CE" else int(offset)
    if not 0 <= i < len(rows):
        return None
    strike, v = rows[i]
    return spot, strike, (v or {}).get("ce" if side == "CE" else "pe") or {}


def pick_atm(chain):
    """From an option-chain payload: (spot, strike, ce_dict, pe_dict) with strike closest to spot."""
    if not isinstance(chain, dict):
        return None
    spot = float(chain.get("last_price") or 0)
    oc = chain.get("oc") or {}
    if spot <= 0 or not oc:
        return None
    best = None
    for k, v in oc.items():
        try:
            s = float(k)
        except (TypeError, ValueError):
            continue
        d = abs(s - spot)
        if best is None or d < best[0] - 1e-9 or (abs(d - best[0]) <= 1e-9 and s < best[1]):
            best = (d, s, v)
    if best is None:
        return None
    _, strike, v = best
    return spot, strike, (v or {}).get("ce") or {}, (v or {}).get("pe") or {}


def round_tick(price, tick, mode="nearest"):
    if tick <= 0:
        return round(price, 2)
    q = price / tick
    if mode == "up":
        n = math.ceil(q - 1e-9)
    elif mode == "down":
        n = math.floor(q + 1e-9)
    else:
        n = round(q)
    return round(n * tick, 2)


# =============================================================================
# module: feed.py
# =============================================================================
"""
feed.py - DhanHQ v2 WebSocket feeds and live per-candle state.

* MarketFeed: wss://api-feed.dhan.co (binary, little-endian). Full packets
  (code 8, 162 bytes: LTP/LTQ/LTT/ATP/volume/OI + 5-level depth) for futures and
  the open option; Ticker packets (code 2) for the indices.
* Depth20Feed: wss://depth-api-feed.dhan.co/twentydepth (code 41 bid / 51 ask,
  20 x {f64 price, u32 qty, u32 orders}). Optional: if the plan or the server
  refuses it we fall back to the 5-level depth inside Full packets.
* LiveState: latest quote per instrument + one open "bucket" per 5-min candle
  per instrument with OHLC, volume, buy/sell-classified volume (quote rule with
  tick-rule fallback), 1-second depth samples, OI and ATP (the exchange's
  session VWAP) at candle close; plus 1-minute OHLCV bars of the futures (for
  VPIN). Bar volume comes from the cumulative day volume in each packet, so a
  short disconnect loses no volume: it lands in the first minute after it.

Both feeds run in daemon threads, reconnect with backoff and re-subscribe.
Packets can arrive stacked in one WebSocket message; we split by packet size.
"""

import json
import logging
import struct
import threading
import time
from collections import deque

log = logging.getLogger("nbcb.feed")

CANDLE = 300
SEG_NAME = {0: "IDX_I", 1: "NSE_EQ", 2: "NSE_FNO", 3: "NSE_CURRENCY", 4: "BSE_EQ", 5: "MCX_COMM",
            7: "BSE_CURRENCY", 8: "BSE_FNO"}
FEED_SIZES = {2: 16, 4: 50, 5: 12, 6: 16, 7: 8, 8: 162, 50: 10}
REQ_TICKER, REQ_QUOTE, REQ_FULL = 15, 17, 21
DISCONNECT_REASONS = {805: "too many connections/requests", 806: "Data APIs not subscribed",
                      807: "access token expired", 808: "authentication failed", 809: "access token invalid",
                      810: "client id invalid"}
FATAL_DISCONNECTS = {806, 807, 808, 809, 810}

_TICK = struct.Struct("<fi")
_QUOTE = struct.Struct("<fHifiiiffff")
_FULL = struct.Struct("<fHifiiiiiiffff")
_DEPTH5 = struct.Struct("<iiHHff")
_DEPTH20 = struct.Struct("<dII")


# --------------------------------------------------------------------------- #
# binary parsers
# --------------------------------------------------------------------------- #
def parse_market_feed(buf):
    """Split and decode one WebSocket message from the market feed."""
    out = []
    i, n = 0, len(buf)
    while i + 8 <= n:
        code = buf[i]
        seg = buf[i + 3]
        sid = struct.unpack_from("<i", buf, i + 4)[0]
        size = FEED_SIZES.get(code)
        if size is None:
            hdr_len = struct.unpack_from("<H", buf, i + 1)[0]
            size = hdr_len if 8 <= hdr_len <= n - i else 0
            if not size:
                break
        if i + size > n:
            break
        p = {"code": code, "segment": SEG_NAME.get(seg, str(seg)), "security_id": str(sid)}
        if code == 2:
            p["ltp"], p["ltt"] = _TICK.unpack_from(buf, i + 8)
        elif code == 4:
            (p["ltp"], p["ltq"], p["ltt"], p["atp"], p["volume"], p["total_sell"], p["total_buy"],
             p["day_open"], p["day_close"], p["day_high"], p["day_low"]) = _QUOTE.unpack_from(buf, i + 8)
        elif code == 5:
            p["oi"] = struct.unpack_from("<i", buf, i + 8)[0]
        elif code == 6:
            p["prev_close"], p["prev_oi"] = _TICK.unpack_from(buf, i + 8)
        elif code == 8:
            (p["ltp"], p["ltq"], p["ltt"], p["atp"], p["volume"], p["total_sell"], p["total_buy"], p["oi"],
             p["oi_high"], p["oi_low"], p["day_open"], p["day_close"], p["day_high"],
             p["day_low"]) = _FULL.unpack_from(buf, i + 8)
            bids, asks = [], []
            for k in range(5):
                bq, aq, bo, ao, bp, ap = _DEPTH5.unpack_from(buf, i + 62 + 20 * k)
                bids.append((bp, bq, bo))
                asks.append((ap, aq, ao))
            p["bids"], p["asks"] = bids, asks
        elif code == 50:
            p["reason"] = struct.unpack_from("<h", buf, i + 8)[0]
        out.append(p)
        i += size
    return out


def parse_depth20(buf):
    """Split and decode one message from the 20-level depth feed."""
    out = []
    i, n = 0, len(buf)
    while i + 12 <= n:
        hdr_len = struct.unpack_from("<H", buf, i)[0]
        code = buf[i + 2]
        seg = buf[i + 3]
        sid = struct.unpack_from("<i", buf, i + 4)[0]
        if code in (41, 51):
            size = 12 + 20 * 16
        elif code == 50:
            size = 14
        else:
            size = hdr_len if 12 <= hdr_len <= n - i else 0
            if not size:
                break
        if i + size > n:
            break
        p = {"code": code, "segment": SEG_NAME.get(seg, str(seg)), "security_id": str(sid)}
        if code in (41, 51):
            levels = []
            for k in range(20):
                price, qty, orders = _DEPTH20.unpack_from(buf, i + 12 + 16 * k)
                levels.append((price, qty, orders))
            p["side"] = "bid" if code == 41 else "ask"
            p["levels"] = levels
        elif code == 50:
            p["reason"] = struct.unpack_from("<h", buf, i + 12)[0]
        out.append(p)
        i += size
    return out


# --------------------------------------------------------------------------- #
# live state
# --------------------------------------------------------------------------- #
class Bucket:
    __slots__ = ("start", "open", "high", "low", "close", "volume", "buy_vol", "sell_vol", "n_trades",
                 "bid_sum", "ask_sum", "ratio_sum", "n_samples", "depth_src", "oi", "atp",
                 "first_recv", "last_recv", "max_gap", "complete")

    def __init__(self, start, complete):
        self.start = start
        self.open = self.high = self.low = self.close = None
        self.volume = self.buy_vol = self.sell_vol = 0.0
        self.n_trades = 0
        self.bid_sum = self.ask_sum = self.ratio_sum = 0.0
        self.n_samples = 0
        self.depth_src = ""
        self.oi = None
        self.atp = None
        self.first_recv = None
        self.last_recv = None
        self.max_gap = 0.0
        self.complete = complete

    def price(self, px):
        if self.open is None:
            self.open = self.high = self.low = px
        else:
            self.high = max(self.high, px)
            self.low = min(self.low, px)
        self.close = px


class Inst:
    __slots__ = ("security_id", "segment", "flow", "ltp", "ltt", "atp", "volume", "oi", "total_buy",
                 "total_sell", "bids", "asks", "d20_bid", "d20_ask", "d20_bid_ts", "d20_ask_ts",
                 "bid_ts", "last_trade_px", "last_side", "recv_ts", "packets", "buckets", "minutes",
                 "connected_since")

    def __init__(self, security_id, segment, flow):
        self.security_id = security_id
        self.segment = segment
        self.flow = flow
        self.ltp = self.ltt = self.atp = self.volume = self.oi = None
        self.total_buy = self.total_sell = None
        self.bids = self.asks = None
        self.d20_bid = self.d20_ask = None
        self.d20_bid_ts = self.d20_ask_ts = 0.0
        self.bid_ts = 0.0
        self.last_trade_px = None
        self.last_side = 0
        self.recv_ts = 0.0
        self.packets = 0
        self.buckets = {}
        self.minutes = {}             # minute start -> [open, high, low, close, volume] (futures only)
        self.connected_since = None


class LiveState:
    """Thread-safe store fed by the WebSocket threads, read by the strategy loop."""

    def __init__(self, cfg, clock):
        self.cfg = cfg
        self.clock = clock
        self.lock = threading.RLock()
        self.inst = {}
        self.ltt_offset = None        # 0 if LTT is true epoch, 19800 if IST-shifted; detected at runtime
        self._ltt_votes = deque(maxlen=31)
        self.fatal = None
        self.depth20_ok = False
        self.feed_connected = False
        self._sampler = None
        self._stop = threading.Event()

    # -- registration --------------------------------------------------------
    def register(self, security_id, segment, flow=False):
        with self.lock:
            sid = str(security_id)
            if sid not in self.inst:
                self.inst[sid] = Inst(sid, segment, flow)
            else:
                self.inst[sid].flow = self.inst[sid].flow or flow
            return self.inst[sid]

    def on_connected(self, connected):
        with self.lock:
            self.feed_connected = connected
            now = self.clock.ts()
            for it in self.inst.values():
                if connected:
                    if it.connected_since is None:
                        it.connected_since = now
                else:
                    it.connected_since = None
                    for b in it.buckets.values():
                        b.complete = False

    # -- time helpers ----------------------------------------------------------
    def _event_ts(self, ltt, recv):
        if ltt and ltt > 0:
            if self.ltt_offset is None:
                d = ltt - recv
                if abs(d - 19800) < 900:
                    self._ltt_votes.append(19800)
                elif abs(d) < 900:
                    self._ltt_votes.append(0)
                if len(self._ltt_votes) >= 15:
                    self.ltt_offset = max(set(self._ltt_votes), key=list(self._ltt_votes).count)
                    log.info("Feed LTT epoch offset detected: %+d s", self.ltt_offset)
            if self.ltt_offset is not None:
                ev = ltt - self.ltt_offset
                if abs(ev - recv) <= 3.0:
                    return ev
        return recv

    def _bucket(self, it, ts):
        start = int(ts // CANDLE) * CANDLE
        b = it.buckets.get(start)
        if b is None:
            complete = it.connected_since is not None and it.connected_since <= start + 1.0
            b = Bucket(start, complete)
            it.buckets[start] = b
            if len(it.buckets) > 4:
                for k in sorted(it.buckets)[:-4]:
                    del it.buckets[k]
        return b

    def _touch(self, it, b, recv):
        if b.last_recv is not None:
            b.max_gap = max(b.max_gap, recv - b.last_recv)
        else:
            gap0 = recv - b.start
            if gap0 > 0:
                b.max_gap = max(b.max_gap, gap0)
            b.first_recv = recv
        b.last_recv = recv

    # -- feed callbacks ----------------------------------------------------------
    def on_market_packets(self, packets, recv=None):
        recv = self.clock.ts() if recv is None else recv
        with self.lock:
            for p in packets:
                code = p["code"]
                if code == 50:
                    reason = int(p.get("reason", 0))
                    log.error("Market feed disconnect packet: %s %s", reason, DISCONNECT_REASONS.get(reason, ""))
                    if reason in FATAL_DISCONNECTS:
                        self.fatal = reason
                    continue
                it = self.inst.get(p["security_id"])
                if it is None:
                    continue
                it.packets += 1
                it.recv_ts = recv
                if code == 2:
                    self._on_ticker(it, p, recv)
                elif code == 8:
                    self._on_full(it, p, recv)
                elif code == 4:
                    self._on_full(it, p, recv)   # same trade fields, no depth/OI
                elif code == 5:
                    it.oi = p["oi"]
                    b = self._bucket(it, recv)
                    b.oi = p["oi"]

    def _on_ticker(self, it, p, recv):
        ltp = float(p["ltp"])
        if ltp <= 0:
            return
        it.ltp = ltp
        it.ltt = p["ltt"]
        b = self._bucket(it, self._event_ts(p["ltt"], recv))
        self._touch(it, b, recv)
        b.price(ltp)

    def _on_full(self, it, p, recv):
        ltp = float(p["ltp"])
        vol = p.get("volume")
        prev_vol = it.volume
        prev_bid, prev_ask = self.best_bid_ask(it)
        ev = self._event_ts(p.get("ltt"), recv)
        b = self._bucket(it, ev)
        self._touch(it, b, recv)
        if vol is not None and prev_vol is not None and vol > prev_vol and ltp > 0:
            dv = float(vol - prev_vol)
            if prev_ask and ltp >= prev_ask:
                side = 1
            elif prev_bid and ltp <= prev_bid:
                side = -1
            elif it.last_trade_px is not None and ltp > it.last_trade_px:
                side = 1
            elif it.last_trade_px is not None and ltp < it.last_trade_px:
                side = -1
            else:
                side = it.last_side
            b.volume += dv
            b.n_trades += 1
            if side > 0:
                b.buy_vol += dv
            elif side < 0:
                b.sell_vol += dv
            b.price(ltp)
            it.last_trade_px = ltp
            it.last_side = side
            if it.flow:
                self._minute(it, ev, ltp, dv)
        if ltp > 0:
            it.ltp = ltp
        it.ltt = p.get("ltt")
        if vol is not None:
            it.volume = vol
        if p.get("atp"):
            it.atp = float(p["atp"])
            b.atp = it.atp
        if p.get("oi"):
            it.oi = p["oi"]
            b.oi = p["oi"]
        if p.get("total_buy") is not None:
            it.total_buy, it.total_sell = p["total_buy"], p["total_sell"]
        if p.get("bids"):
            it.bids, it.asks = p["bids"], p["asks"]
            it.bid_ts = recv

    @staticmethod
    def _minute(it, ev, px, dv):
        m = int(ev // 60) * 60
        mb = it.minutes.get(m)
        if mb is None:
            mb = it.minutes[m] = [px, px, px, px, 0.0]
            if len(it.minutes) > 30:
                for k in sorted(it.minutes)[:-30]:
                    del it.minutes[k]
        mb[1] = max(mb[1], px)
        mb[2] = min(mb[2], px)
        mb[3] = px
        mb[4] += dv

    def on_depth20_packets(self, packets, recv=None):
        recv = self.clock.ts() if recv is None else recv
        with self.lock:
            for p in packets:
                if p["code"] == 50:
                    reason = int(p.get("reason", 0))
                    log.error("20-depth feed disconnect packet: %s %s", reason, DISCONNECT_REASONS.get(reason, ""))
                    continue
                it = self.inst.get(p["security_id"])
                if it is None:
                    continue
                if p["side"] == "bid":
                    it.d20_bid, it.d20_bid_ts = p["levels"], recv
                else:
                    it.d20_ask, it.d20_ask_ts = p["levels"], recv
                self.depth20_ok = True

    # -- readers ---------------------------------------------------------------------
    def best_bid_ask(self, it):
        now = self.clock.ts()
        bid = ask = None
        if it.d20_bid and now - it.d20_bid_ts < 5 and it.d20_bid[0][0] > 0:
            bid = it.d20_bid[0][0]
        if it.d20_ask and now - it.d20_ask_ts < 5 and it.d20_ask[0][0] > 0:
            ask = it.d20_ask[0][0]
        if it.bids and (bid is None or it.bid_ts >= it.d20_bid_ts):
            if it.bids[0][0] > 0:
                bid = it.bids[0][0]
        if it.asks and (ask is None or it.bid_ts >= it.d20_ask_ts):
            if it.asks[0][0] > 0:
                ask = it.asks[0][0]
        return bid, ask

    def quote(self, security_id):
        """Latest (ltp, bid, ask, age_seconds) or None."""
        with self.lock:
            it = self.inst.get(str(security_id))
            if it is None or it.ltp is None:
                return None
            bid, ask = self.best_bid_ask(it)
            return it.ltp, bid, ask, self.clock.ts() - it.recv_ts

    def snapshot(self, security_id):
        with self.lock:
            it = self.inst.get(str(security_id))
            if it is None:
                return None
            return {"ltp": it.ltp, "oi": it.oi, "atp": it.atp, "volume": it.volume, "recv_ts": it.recv_ts,
                    "packets": it.packets}

    def depth_totals(self, it, now):
        mode = str(self.cfg.DEPTH_SOURCE).lower()
        if mode in ("auto", "20") and it.d20_bid and it.d20_ask and now - it.d20_bid_ts < 5 \
                and now - it.d20_ask_ts < 5:
            return sum(q for _, q, _ in it.d20_bid), sum(q for _, q, _ in it.d20_ask), "20"
        if mode == "totals" and it.total_buy is not None and now - it.recv_ts < 30:
            return float(it.total_buy), float(it.total_sell), "totals"
        if mode in ("auto", "5", "20") and it.bids and now - it.bid_ts < 30:
            return sum(q for _, q, _ in it.bids), sum(q for _, q, _ in it.asks), "5"
        return None

    def sample_depth(self, now=None):
        now = self.clock.ts() if now is None else now
        with self.lock:
            for it in self.inst.values():
                if not it.flow:
                    continue
                tot = self.depth_totals(it, now)
                if tot is None:
                    continue
                bq, aq, src = tot
                b = self._bucket(it, now)
                b.bid_sum += bq
                b.ask_sum += aq
                if aq > 0:
                    b.ratio_sum += bq / aq
                b.n_samples += 1
                if src not in b.depth_src:
                    b.depth_src += src if not b.depth_src else "+" + src

    def start_sampler(self):
        if self._sampler is not None:
            return

        def loop():
            period = float(self.cfg.DEPTH_SAMPLE_SECONDS)
            nxt = time.monotonic()
            while not self._stop.is_set():
                try:
                    self.sample_depth()
                except Exception as e:  # never let the sampler die
                    log.warning("depth sampler error: %s", e)
                nxt += period
                time.sleep(max(0.05, nxt - time.monotonic()))

        self._sampler = threading.Thread(target=loop, name="depth-sampler", daemon=True)
        self._sampler.start()

    def stop(self):
        self._stop.set()

    def minute_bars(self, security_id, since, before):
        """Closed 1-minute bars (start >= since, start + 60 <= before), oldest first; bars stay available."""
        with self.lock:
            it = self.inst.get(str(security_id))
            if it is None:
                return []
            return [{"start": m, "open": b[0], "high": b[1], "low": b[2], "close": b[3], "volume": b[4]}
                    for m, b in sorted(it.minutes.items()) if m >= since and m + 60 <= before]

    def close_candle(self, security_id, start):
        """Pop the bucket for candle `start` and summarise it."""
        with self.lock:
            it = self.inst.get(str(security_id))
            if it is None:
                return None
            b = it.buckets.pop(int(start), None)
            if b is None:
                return {"start": int(start), "present": False, "ltp": it.ltp, "oi": it.oi, "atp": it.atp,
                        "connected": self.feed_connected}
            end_gap = (start + CANDLE) - (b.last_recv or start)
            if self.cfg.DEPTH_IMBALANCE_METHOD == "mean_of_ratios":
                imb = b.ratio_sum / b.n_samples if b.n_samples else float("nan")
            else:
                imb = b.bid_sum / b.ask_sum if b.ask_sum > 0 else float("nan")
            return {
                "start": b.start, "present": b.open is not None,
                "open": b.open, "high": b.high, "low": b.low, "close": b.close,
                "volume": b.volume, "buy_vol": b.buy_vol, "sell_vol": b.sell_vol,
                "delta": b.buy_vol - b.sell_vol, "n_trades": b.n_trades,
                "imbalance": imb, "depth_samples": b.n_samples, "depth_src": b.depth_src,
                "oi": b.oi if b.oi is not None else it.oi, "atp": b.atp if b.atp is not None else it.atp,
                "max_gap": max(b.max_gap, end_gap), "complete": b.complete, "ltp": it.ltp,
                "connected": self.feed_connected,
            }


# --------------------------------------------------------------------------- #
# WebSocket clients
# --------------------------------------------------------------------------- #
class _WSClient(threading.Thread):
    name_ = "ws"

    def __init__(self, url, live, cfg):
        super().__init__(name=self.name_, daemon=True)
        self._url = url                      # contains the token: never log it
        self.live = live
        self.cfg = cfg
        self.stop_event = threading.Event()
        self.pending = deque()
        self.subs = {}
        self.sub_lock = threading.Lock()
        self.ws = None
        self.failures = 0
        self.connected = False
        self.gave_up = False

    def subscribe(self, segment, security_id, mode):
        key = (segment, str(security_id))
        with self.sub_lock:
            if self.subs.get(key) == mode:
                return
            self.subs[key] = mode
            self.pending.append((mode, [key]))

    def _sub_messages(self, mode, keys):
        raise NotImplementedError

    def _handle(self, msg, recv):
        raise NotImplementedError

    def _on_state(self, connected):
        pass

    def run(self):
        from websockets.sync.client import connect
        backoff = 1.0
        while not self.stop_event.is_set():
            try:
                self.ws = connect(self._url, open_timeout=10, close_timeout=2, ping_interval=None,
                                  max_size=2 ** 22, max_queue=4096, compression=None)
                self.connected = True
                self._on_state(True)
                log.info("%s connected", self.name_)
                with self.sub_lock:
                    groups = {}
                    for key, mode in self.subs.items():
                        groups.setdefault(mode, []).append(key)
                    self.pending.clear()
                for mode, keys in groups.items():
                    for m in self._sub_messages(mode, keys):
                        self.ws.send(m)
                backoff = 1.0
                last_msg = time.monotonic()
                while not self.stop_event.is_set():
                    with self.sub_lock:
                        todo = list(self.pending)
                        self.pending.clear()
                    for mode, keys in todo:
                        for m in self._sub_messages(mode, keys):
                            self.ws.send(m)
                    try:
                        msg = self.ws.recv(timeout=1.0)
                    except TimeoutError:
                        if time.monotonic() - last_msg > float(self.cfg.WS_STALE_SECONDS) and self._market_open():
                            raise ConnectionError("no data for %ss" % self.cfg.WS_STALE_SECONDS)
                        continue
                    last_msg = time.monotonic()
                    if isinstance(msg, (bytes, bytearray)):
                        self._handle(bytes(msg), self.live.clock.ts())
                    if self._fatal():
                        raise ConnectionAbortedError("fatal disconnect")
            except Exception as e:
                self.failures += 1
                if self.connected:
                    log.warning("%s disconnected: %s", self.name_, e)
                else:
                    log.warning("%s connect failed (%d): %s", self.name_, self.failures, type(e).__name__)
            finally:
                self.connected = False
                self._on_state(False)
                try:
                    if self.ws is not None:
                        self.ws.close()
                except Exception:
                    pass
                self.ws = None
            if self._fatal() or self._give_up():
                self.gave_up = True
                log.error("%s stopped (fatal=%s failures=%d)", self.name_, self.live.fatal, self.failures)
                return
            self.stop_event.wait(backoff)
            backoff = min(backoff * 2, 30.0)

    def _market_open(self):
        return True

    def _fatal(self):
        return False

    def _give_up(self):
        return False

    def stop(self):
        self.stop_event.set()
        try:
            if self.ws is not None:
                self.ws.close()
        except Exception:
            pass


class MarketFeed(_WSClient):
    name_ = "market-feed"

    def __init__(self, client_id, token, live, cfg, market_open_fn=None):
        url = "wss://api-feed.dhan.co?version=2&token=%s&clientId=%s&authType=2" % (token, client_id)
        super().__init__(url, live, cfg)
        self.market_open_fn = market_open_fn

    def _sub_messages(self, mode, keys):
        for i in range(0, len(keys), 100):
            chunk = keys[i:i + 100]
            yield json.dumps({"RequestCode": int(mode), "InstrumentCount": len(chunk),
                              "InstrumentList": [{"ExchangeSegment": s, "SecurityId": sid} for s, sid in chunk]})

    def _handle(self, msg, recv):
        self.live.on_market_packets(parse_market_feed(msg), recv)

    def _on_state(self, connected):
        self.live.on_connected(connected)

    def _market_open(self):
        return self.market_open_fn() if self.market_open_fn else True

    def _fatal(self):
        return self.live.fatal is not None


class Depth20Feed(_WSClient):
    name_ = "depth20-feed"

    def __init__(self, client_id, token, live, cfg, market_open_fn=None):
        url = "wss://depth-api-feed.dhan.co/twentydepth?token=%s&clientId=%s&authType=2" % (token, client_id)
        super().__init__(url, live, cfg)
        self.market_open_fn = market_open_fn
        self.received = 0

    def _sub_messages(self, mode, keys):
        for i in range(0, len(keys), 50):
            chunk = keys[i:i + 50]
            yield json.dumps({"RequestCode": 23, "InstrumentCount": len(chunk),
                              "InstrumentList": [{"ExchangeSegment": s, "SecurityId": sid} for s, sid in chunk]})

    def _handle(self, msg, recv):
        pk = parse_depth20(msg)
        self.received += len(pk)
        self.live.on_depth20_packets(pk, recv)

    def _market_open(self):
        return self.market_open_fn() if self.market_open_fn else True

    def _give_up(self):
        # Plan without 20-level depth (or endpoint refusing us): stop after a few
        # failures without ever receiving data; the 5-level depth is used instead.
        return self.received == 0 and self.failures >= int(self.cfg.DEPTH20_MAX_FAILURES)


# =============================================================================
# module: kronos_numpy.py
# =============================================================================
"""
kronos_numpy.py - NumPy-only inference port of Kronos (github.com/shiyu-coder/Kronos, MIT).

It reproduces, for inference only, the maths of the vendored reference code in
model/kronos.py and model/module.py:

  KronosTokenizer.encode(half=True) / decode(half=True)
  Kronos.decode_s1 / decode_s2 (8 causal RoPE blocks + dependency-aware layer)
  top-k / top-p sampling (sample_from_logits)
  auto_regressive_inference + KronosPredictor.predict_batch

Why it exists: Dhan Cloud installs packages only from public PyPI, where the
Linux torch wheel pulls several GB of CUDA libraries onto a 1 vCPU / 3 GB box.
This port needs only numpy. tests/test_kronos_equivalence.py checks it against
the official torch code (token ids identical, logits within ~1e-4).

Speed: predict_batch with the SAME input repeated N times (the strategy's 10
paths) shares one context. The context is encoded once and every path only
runs its own new tokens through a key/value cache. With causal attention this
gives the same numbers as recomputing everything, at a fraction of the cost.
If the window would slide past max_context, an exact no-cache path is used.
"""

import json
import math
import struct

import numpy as np

F32 = np.float32

_ST_DTYPES = {
    "F64": "<f8", "F32": "<f4", "F16": "<f2",
    "I64": "<i8", "I32": "<i4", "I16": "<i2", "I8": "i1",
    "U8": "u1", "BOOL": "?",
}


# --------------------------------------------------------------------------- #
# safetensors (tiny reader: 8-byte header length, JSON header, raw tensors)
# --------------------------------------------------------------------------- #
def load_safetensors_bytes(buf):
    """Parse a .safetensors blob held in memory into {name: np.ndarray}."""
    if len(buf) < 8:
        raise ValueError("safetensors blob too small")
    (n,) = struct.unpack_from("<Q", buf, 0)
    if n <= 0 or 8 + n > len(buf):
        raise ValueError("bad safetensors header length")
    header = json.loads(bytes(buf[8:8 + n]).decode("utf-8"))
    base = 8 + n
    out = {}
    for name, info in header.items():
        if name == "__metadata__":
            continue
        dt = info["dtype"]
        start, end = info["data_offsets"]
        shape = tuple(info["shape"])
        if dt == "BF16":
            raw = np.frombuffer(buf, dtype="<u2", count=(end - start) // 2, offset=base + start)
            arr = (raw.astype(np.uint32) << 16).view(np.float32)
        else:
            if dt not in _ST_DTYPES:
                raise ValueError("unsupported safetensors dtype %s" % dt)
            npdt = np.dtype(_ST_DTYPES[dt])
            arr = np.frombuffer(buf, dtype=npdt, count=(end - start) // npdt.itemsize,
                                offset=base + start)
        out[name] = arr.reshape(shape)
    return out


# --------------------------------------------------------------------------- #
# primitives (all float32, matching torch eval-mode semantics)
# --------------------------------------------------------------------------- #
def _f32(a):
    return np.ascontiguousarray(np.asarray(a, dtype=F32))


def _rmsnorm(x, w, eps=1e-5):
    ms = np.mean(x * x, axis=-1, keepdims=True)
    return (x / np.sqrt(ms + F32(eps))) * w


def _silu(x):
    # x * sigmoid(x), written with tanh so large negatives cannot overflow exp()
    return x * (F32(0.5) * (F32(1.0) + np.tanh(F32(0.5) * x)))


def _softmax(x, axis=-1):
    m = np.max(x, axis=axis, keepdims=True)
    m = np.where(np.isfinite(m), m, 0)
    e = np.exp(x - m)
    return e / np.sum(e, axis=axis, keepdims=True)


def _rot_half(x):
    h = x.shape[-1] // 2
    return np.concatenate([-x[..., h:], x[..., :h]], axis=-1)


class _RopeTable:
    def __init__(self, inv_freq, n=1024):
        self.inv_freq = _f32(inv_freq)
        self._build(n)

    def _build(self, n):
        t = np.arange(n, dtype=F32)
        freqs = np.outer(t, self.inv_freq).astype(F32)
        emb = np.concatenate([freqs, freqs], axis=-1)
        self.cos = np.cos(emb).astype(F32)
        self.sin = np.sin(emb).astype(F32)
        self.n = n

    def get(self, pos0, length):
        if pos0 + length > self.n:
            self._build(max(pos0 + length, 2 * self.n))
        return self.cos[pos0:pos0 + length], self.sin[pos0:pos0 + length]


class _Linear:
    __slots__ = ("wt", "b")

    def __init__(self, w, b=None):
        self.wt = _f32(np.asarray(w).T)          # torch Linear: y = x @ W.T + b
        self.b = None if b is None else _f32(b)

    def __call__(self, x):
        y = x @ self.wt
        if self.b is not None:
            y = y + self.b
        return y


class _Block:
    """TransformerBlock: x + Attn(RMSNorm(x)); x + SwiGLU(RMSNorm(x)); causal RoPE attention."""

    def __init__(self, sd, p, n_heads, max_len=1024):
        g = lambda k: sd[p + k]
        self.n1 = _f32(g("norm1.weight"))
        self.n2 = _f32(g("norm2.weight"))
        wq, wk, wv = g("self_attn.q_proj.weight"), g("self_attn.k_proj.weight"), g("self_attn.v_proj.weight")
        bq, bk, bv = g("self_attn.q_proj.bias"), g("self_attn.k_proj.bias"), g("self_attn.v_proj.bias")
        self.d = wq.shape[0]
        self.h = n_heads
        self.hd = self.d // n_heads
        self.qkv = _Linear(np.concatenate([wq, wk, wv], axis=0), np.concatenate([bq, bk, bv], axis=0))
        self.out = _Linear(g("self_attn.out_proj.weight"), g("self_attn.out_proj.bias"))
        w1, w3 = g("ffn.w1.weight"), g("ffn.w3.weight")
        self.ff = w1.shape[0]
        self.w13 = _Linear(np.concatenate([w1, w3], axis=0))
        self.w2 = _Linear(g("ffn.w2.weight"))
        self.rope = _RopeTable(g("self_attn.rotary.inv_freq"), max_len)
        self.scale = F32(1.0 / math.sqrt(self.hd))

    def forward(self, x, pos0, kp=None, vp=None, kc=None, vc=None):
        """x: [B, T, d] new tokens at positions pos0..pos0+T-1.

        kp, vp: shared prefix cache [H, P, hd] (visible to every new token).
        kc, vc: per-path cache [B, H, n, hd] (visible to every new token).
        New tokens attend causally among themselves.
        Returns (y, k_new, v_new) with k_new/v_new [B, H, T, hd] (post-RoPE).
        """
        B, T, _ = x.shape
        h, hd = self.h, self.hd
        a = _rmsnorm(x, self.n1)
        qkv = self.qkv(a).reshape(B, T, 3, h, hd).transpose(2, 0, 3, 1, 4)  # [3, B, H, T, hd]
        q, k, v = qkv[0], qkv[1], qkv[2]
        cos, sin = self.rope.get(pos0, T)
        q = q * cos + _rot_half(q) * sin
        k = k * cos + _rot_half(k) * sin
        q = q * self.scale

        parts_s, parts_v = [], []
        if kp is not None and kp.shape[1] > 0:
            parts_s.append(np.matmul(q, np.swapaxes(kp, -1, -2)[None]))      # [B,H,T,P]
            parts_v.append(("p", vp))
        if kc is not None and kc.shape[2] > 0:
            parts_s.append(np.matmul(q, np.swapaxes(kc, -1, -2)))            # [B,H,T,n]
            parts_v.append(("c", vc))
        s_new = np.matmul(q, np.swapaxes(k, -1, -2))                          # [B,H,T,T]
        if T > 1:
            mask = np.triu(np.ones((T, T), dtype=bool), 1)
            s_new = np.where(mask, F32(-np.inf), s_new)
        parts_s.append(s_new)
        parts_v.append(("n", v))
        s = np.concatenate(parts_s, axis=-1) if len(parts_s) > 1 else parts_s[0]
        p = _softmax(s).astype(F32)

        o = None
        off = 0
        for kind, vv in parts_v:
            n = vv.shape[-2]
            pp = p[..., off:off + n]
            term = np.matmul(pp, vv[None] if kind == "p" else vv)
            o = term if o is None else o + term
            off += n
        o = o.transpose(0, 2, 1, 3).reshape(B, T, self.d)
        x = x + self.out(o)
        hmid = self.w13(_rmsnorm(x, self.n2))
        x = x + self.w2(_silu(hmid[..., :self.ff]) * hmid[..., self.ff:])
        return x, k, v


class _CrossAttn:
    """MultiHeadCrossAttentionWithRoPE in eval mode with a 1-token query.

    RoPE there is built for q_len == 1, i.e. position 0, so it is the identity
    for q and k; attention is non-causal.
    """

    def __init__(self, sd, p, n_heads):
        g = lambda k: sd[p + k]
        self.q = _Linear(g("q_proj.weight"), g("q_proj.bias"))
        self.k = _Linear(g("k_proj.weight"), g("k_proj.bias"))
        self.v = _Linear(g("v_proj.weight"), g("v_proj.bias"))
        self.out = _Linear(g("out_proj.weight"), g("out_proj.bias"))
        self.d = g("q_proj.weight").shape[0]
        self.h = n_heads
        self.hd = self.d // n_heads
        self.scale = F32(1.0 / math.sqrt(self.hd))

    def kv(self, ctx):
        """ctx [..., L, d] -> (K, V) each [..., H, L, hd]."""
        lead = ctx.shape[:-2]
        L = ctx.shape[-2]
        k = self.k(ctx).reshape(lead + (L, self.h, self.hd))
        v = self.v(ctx).reshape(lead + (L, self.h, self.hd))
        return np.swapaxes(k, -2, -3), np.swapaxes(v, -2, -3)

    def attend(self, query, kp, vp, kc=None, vc=None):
        """query [B, d]; kp/vp shared [H, P, hd]; kc/vc per path [B, H, n, hd]."""
        B = query.shape[0]
        q = (self.q(query) * self.scale).reshape(B, self.h, 1, self.hd)
        ss = []
        if kp is not None and kp.shape[-2] > 0:
            ss.append(np.matmul(q, np.swapaxes(kp, -1, -2)[None]))
        if kc is not None and kc.shape[-2] > 0:
            ss.append(np.matmul(q, np.swapaxes(kc, -1, -2)))
        s = np.concatenate(ss, axis=-1) if len(ss) > 1 else ss[0]
        p = _softmax(s).astype(F32)
        o = None
        off = 0
        if kp is not None and kp.shape[-2] > 0:
            n = kp.shape[-2]
            o = np.matmul(p[..., off:off + n], vp[None])
            off += n
        if kc is not None and kc.shape[-2] > 0:
            n = kc.shape[-2]
            t = np.matmul(p[..., off:off + n], vc)
            o = t if o is None else o + t
        return self.out(o.reshape(B, self.d))


# --------------------------------------------------------------------------- #
# Tokenizer
# --------------------------------------------------------------------------- #
class NumpyKronosTokenizer:
    def __init__(self, sd, cfg, max_len=1024):
        self.cfg = dict(cfg)
        self.s1_bits = int(cfg["s1_bits"])
        self.s2_bits = int(cfg["s2_bits"])
        self.codebook_dim = self.s1_bits + self.s2_bits
        nh = int(cfg["n_heads"])
        self.embed = _Linear(sd["embed.weight"], sd["embed.bias"])
        self.head = _Linear(sd["head.weight"], sd["head.bias"])
        self.quant_embed = _Linear(sd["quant_embed.weight"], sd["quant_embed.bias"])
        self.post_quant_embed = _Linear(sd["post_quant_embed.weight"], sd["post_quant_embed.bias"])
        self.encoder = [_Block(sd, "encoder.%d." % i, nh, max_len) for i in range(int(cfg["n_enc_layers"]) - 1)]
        self.decoder = [_Block(sd, "decoder.%d." % i, nh, max_len) for i in range(int(cfg["n_dec_layers"]) - 1)]
        self.q_scale = F32(1.0 / math.sqrt(self.codebook_dim))

    def encode_half(self, x):
        """x [L, d_in] normalised+clipped -> (s1_ids [L], s2_ids [L]) int64."""
        z = self.embed(_f32(x))[None]
        for blk in self.encoder:
            z, _, _ = blk.forward(z, 0)
        z = self.quant_embed(z)[0]                       # [L, codebook]
        bits = (z > 0).astype(np.int64)                  # sign of the BSQ code
        w1 = (1 << np.arange(self.s1_bits, dtype=np.int64))
        w2 = (1 << np.arange(self.s2_bits, dtype=np.int64))
        s1 = (bits[:, :self.s1_bits] * w1).sum(-1)
        s2 = (bits[:, self.s1_bits:] * w2).sum(-1)
        return s1, s2

    def _bits(self, s1, s2):
        m1 = (1 << np.arange(self.s1_bits, dtype=np.int64))
        m2 = (1 << np.arange(self.s2_bits, dtype=np.int64))
        b1 = (np.asarray(s1)[..., None] & m1) != 0
        b2 = (np.asarray(s2)[..., None] & m2) != 0
        b = np.concatenate([b1, b2], axis=-1).astype(F32) * F32(2) - F32(1)
        return b * self.q_scale

    def decode_prefix(self, s1, s2):
        """Run the decoder on shared tokens [P]; returns per-block (K, V) caches."""
        z = self.post_quant_embed(self._bits(s1, s2))[None]
        caches = []
        for blk in self.decoder:
            z, k, v = blk.forward(z, 0)
            caches.append((k[0], v[0]))
        return caches, self.head(z[0])

    def decode_new(self, s1, s2, pos0, caches):
        """New tokens [B, T] at positions pos0.. on top of a shared prefix cache."""
        z = self.post_quant_embed(self._bits(s1, s2))
        for blk, (kp, vp) in zip(self.decoder, caches):
            z, _, _ = blk.forward(z, pos0, kp, vp)
        return self.head(z)                              # [B, T, d_in]

    def decode_full(self, s1, s2):
        z = self.post_quant_embed(self._bits(s1, s2))[None]
        for blk in self.decoder:
            z, _, _ = blk.forward(z, 0)
        return self.head(z[0])


# --------------------------------------------------------------------------- #
# Kronos model
# --------------------------------------------------------------------------- #
class NumpyKronos:
    def __init__(self, sd, cfg, max_len=1024):
        self.cfg = dict(cfg)
        self.d = int(cfg["d_model"])
        self.s1_bits = int(cfg["s1_bits"])
        self.s2_bits = int(cfg["s2_bits"])
        nh = int(cfg["n_heads"])
        self.emb_s1 = _f32(sd["embedding.emb_s1.weight"])
        self.emb_s2 = _f32(sd["embedding.emb_s2.weight"])
        self.fusion = _Linear(sd["embedding.fusion_proj.weight"], sd["embedding.fusion_proj.bias"])
        self.sqrt_d = F32(math.sqrt(self.d))

        def te(name):
            for key in ("time_emb.%s.weight" % name, "time_emb.%s.emb.weight" % name):
                if key in sd:
                    return _f32(sd[key])
            raise KeyError("time embedding %s missing" % name)

        self.t_min, self.t_hour, self.t_wd = te("minute_embed"), te("hour_embed"), te("weekday_embed")
        self.t_day, self.t_mon = te("day_embed"), te("month_embed")
        self.blocks = [_Block(sd, "transformer.%d." % i, nh, max_len) for i in range(int(cfg["n_layers"]))]
        self.norm = _f32(sd["norm.weight"])
        self.dep_norm = _f32(sd["dep_layer.norm.weight"])
        dep_heads = self.d // (sd["dep_layer.cross_attn.rotary.inv_freq"].shape[0] * 2)
        self.cross = _CrossAttn(sd, "dep_layer.cross_attn.", dep_heads)
        self.proj_s1 = _Linear(sd["head.proj_s1.weight"], sd["head.proj_s1.bias"])
        self.proj_s2 = _Linear(sd["head.proj_s2.weight"], sd["head.proj_s2.bias"])

    def embed(self, s1, s2, stamp):
        """s1/s2 int [..., L]; stamp [..., L, 5] (minute, hour, weekday, day, month)."""
        e = np.concatenate([self.emb_s1[s1] * self.sqrt_d, self.emb_s2[s2] * self.sqrt_d], axis=-1)
        x = self.fusion(e)
        st = np.asarray(stamp).astype(np.int64)          # torch .long() truncates
        x = x + (self.t_hour[st[..., 1]] + self.t_wd[st[..., 2]] + self.t_day[st[..., 3]]
                 + self.t_mon[st[..., 4]] + self.t_min[st[..., 0]])
        return x.astype(F32)

    def run(self, x, pos0, caches=None):
        """x [B, T, d]; caches: per block dict(kp, vp, kc, vc) or None. Returns (ctx, new_kv)."""
        new_kv = []
        for i, blk in enumerate(self.blocks):
            c = caches[i] if caches is not None else {}
            x, k, v = blk.forward(x, pos0, c.get("kp"), c.get("vp"), c.get("kc"), c.get("vc"))
            new_kv.append((k, v))
        return _rmsnorm(x, self.norm), new_kv

    def s2_logits(self, ctx_last, s1_ids, kxp, vxp, kxc=None, vxc=None):
        sib = self.emb_s1[s1_ids]                        # decode_s2: emb_s1 (unscaled)
        att = self.cross.attend(sib, kxp, vxp, kxc, vxc)
        x2 = _rmsnorm(ctx_last + att, self.dep_norm)
        return self.proj_s2(x2)


# --------------------------------------------------------------------------- #
# sampling (same rules as sample_from_logits / top_k_top_p_filtering)
# --------------------------------------------------------------------------- #
def sample_tokens(logits, rng, temperature=1.0, top_k=0, top_p=0.9):
    x = np.asarray(logits, dtype=np.float64) / float(temperature)
    if x.ndim == 1:
        x = x[None]
    if top_k and top_k > 0:
        k = min(max(int(top_k), 1), x.shape[-1])
        kth = np.sort(x, axis=-1)[:, -k][:, None]
        x = np.where(x < kth, -np.inf, x)
    elif top_p is not None and top_p < 1.0:
        order = np.argsort(-x, axis=-1, kind="stable")
        xs = np.take_along_axis(x, order, axis=-1)
        cum = np.cumsum(_softmax(xs), axis=-1)
        remove = cum > top_p
        remove[:, 1:] = remove[:, :-1].copy()
        remove[:, 0] = False
        xs = np.where(remove, -np.inf, xs)
        x = np.empty_like(xs)
        np.put_along_axis(x, order, xs, axis=-1)
    p = _softmax(x)
    c = np.cumsum(p, axis=-1)
    u = rng.random(x.shape[0])[:, None] * c[:, -1:]
    idx = (c < u).sum(axis=-1)
    return np.minimum(idx, x.shape[-1] - 1).astype(np.int64)


# --------------------------------------------------------------------------- #
# predictor
# --------------------------------------------------------------------------- #
def calc_time_stamps(ts):
    """ts: pandas Series/DatetimeIndex -> float32 [L, 5] (minute, hour, weekday, day, month)."""
    import pandas as pd
    t = pd.Series(pd.to_datetime(ts)).reset_index(drop=True)
    return np.stack([t.dt.minute, t.dt.hour, t.dt.weekday, t.dt.day, t.dt.month], axis=1).astype(F32)


class NumpyKronosPredictor:
    """Drop-in for KronosPredictor.predict_batch on CPU without torch."""

    price_cols = ["open", "high", "low", "close"]
    vol_col = "volume"
    amt_col = "amount"

    def __init__(self, model, tokenizer, max_context=512, clip=5, seed=None):
        self.model = model
        self.tokenizer = tokenizer
        self.max_context = int(max_context)
        self.clip = float(clip)
        self.rng = np.random.default_rng(seed)

    # -- core: N sampled paths from ONE normalised series ------------------- #
    def generate_paths(self, x_norm, x_stamp, y_stamp, pred_len, n_paths,
                       T=1.0, top_k=0, top_p=0.9):
        x = np.clip(_f32(x_norm), -self.clip, self.clip)
        s1, s2 = self.tokenizer.encode_half(x)
        P = len(s1)
        full_stamp = np.concatenate([_f32(x_stamp), _f32(y_stamp)], axis=0)
        if P + pred_len <= self.max_context:
            gen1, gen2 = self._paths_cached(s1, s2, full_stamp, P, pred_len, n_paths, T, top_k, top_p)
            caches, _ = self.tokenizer.decode_prefix(s1, s2)
            out = self.tokenizer.decode_new(gen1, gen2, P, caches)       # [N, pred_len, 6]
            return out
        return self._paths_exact(s1, s2, full_stamp, P, pred_len, n_paths, T, top_k, top_p)

    def _paths_cached(self, s1, s2, full_stamp, P, pred_len, N, T, top_k, top_p):
        m = self.model
        x = m.embed(s1[None], s2[None], full_stamp[None, :P])
        ctx, kv = m.run(x, 0)                                             # ctx [1, P, d]
        caches = [{"kp": k[0], "vp": v[0], "kc": None, "vc": None} for k, v in kv]
        kxp, vxp = m.cross.kv(ctx[0])                                     # [H, P, hd]
        kxc = vxc = None
        ctx_last = np.repeat(ctx[:, -1], N, axis=0)                       # [N, d]
        gen1 = np.zeros((N, pred_len), dtype=np.int64)
        gen2 = np.zeros((N, pred_len), dtype=np.int64)
        for i in range(pred_len):
            if i > 0:
                stamp = np.repeat(full_stamp[None, P + i - 1:P + i], N, axis=0)
                xi = m.embed(gen1[:, i - 1:i], gen2[:, i - 1:i], stamp)   # [N, 1, d]
                ci, kvi = m.run(xi, P + i - 1, caches)
                for c, (k, v) in zip(caches, kvi):
                    c["kc"] = k if c["kc"] is None else np.concatenate([c["kc"], k], axis=2)
                    c["vc"] = v if c["vc"] is None else np.concatenate([c["vc"], v], axis=2)
                ctx_last = ci[:, -1]
                kn, vn = m.cross.kv(ci)                                   # [N, H, 1, hd]
                kxc = kn if kxc is None else np.concatenate([kxc, kn], axis=2)
                vxc = vn if vxc is None else np.concatenate([vxc, vn], axis=2)
            l1 = m.proj_s1(ctx_last)
            t1 = sample_tokens(l1, self.rng, T, top_k, top_p)
            l2 = m.s2_logits(ctx_last, t1, kxp, vxp, kxc, vxc)
            t2 = sample_tokens(l2, self.rng, T, top_k, top_p)
            gen1[:, i], gen2[:, i] = t1, t2
        return gen1, gen2

    def _paths_exact(self, s1, s2, full_stamp, P, pred_len, N, T, top_k, top_p):
        """Reference-style recompute (used only when the context window slides)."""
        m = self.model
        mc = self.max_context
        outs = []
        for _ in range(N):
            t1s, t2s = list(s1), list(s2)
            for i in range(pred_len):
                cur = P + i
                st = max(0, cur - mc)
                a1 = np.asarray(t1s[st:cur])[None]
                a2 = np.asarray(t2s[st:cur])[None]
                ctx, _ = m.run(m.embed(a1, a2, full_stamp[None, st:cur]), 0)
                kxp, vxp = m.cross.kv(ctx[0])
                last = ctx[:, -1]
                n1 = sample_tokens(m.proj_s1(last), self.rng, T, top_k, top_p)
                n2 = sample_tokens(m.s2_logits(last, n1, kxp, vxp), self.rng, T, top_k, top_p)
                t1s.append(int(n1[0]))
                t2s.append(int(n2[0]))
            tot = P + pred_len
            st = max(0, tot - mc)
            z = self.tokenizer.decode_full(np.asarray(t1s[st:tot]), np.asarray(t2s[st:tot]))
            outs.append(z[-pred_len:])
        return np.stack(outs, axis=0)

    # -- KronosPredictor.predict_batch-compatible wrapper --------------------- #
    def _prep(self, df):
        df = df.copy()
        if self.vol_col not in df.columns:
            df[self.vol_col] = 0.0
            df[self.amt_col] = 0.0
        if self.amt_col not in df.columns and self.vol_col in df.columns:
            df[self.amt_col] = df[self.vol_col] * df[self.price_cols].mean(axis=1)
        cols = self.price_cols + [self.vol_col, self.amt_col]
        if df[cols].isnull().values.any():
            raise ValueError("Input DataFrame contains NaN values in price or volume columns.")
        return df[cols].values.astype(np.float32)

    def predict_batch(self, df_list, x_timestamp_list, y_timestamp_list, pred_len,
                      T=1.0, top_k=0, top_p=0.9, sample_count=1, verbose=False):
        import pandas as pd
        if not (len(df_list) == len(x_timestamp_list) == len(y_timestamp_list)):
            raise ValueError("df_list, x_timestamp_list, y_timestamp_list must have consistent lengths.")
        n = len(df_list)
        sample_count = max(1, int(sample_count))
        prepared = []
        for i in range(n):
            x = self._prep(df_list[i])
            xs = calc_time_stamps(x_timestamp_list[i])
            ys = calc_time_stamps(y_timestamp_list[i])
            if x.shape[0] != xs.shape[0]:
                raise ValueError("x and x_timestamp lengths differ at index %d" % i)
            if ys.shape[0] != pred_len:
                raise ValueError("y_timestamp length must equal pred_len at index %d" % i)
            prepared.append((x, xs, ys))
        # group identical series so they share one context (the strategy's 10 paths)
        groups = []
        for i, (x, xs, ys) in enumerate(prepared):
            for g in groups:
                gx, gxs, gys = prepared[g[0]]
                if gx.shape == x.shape and np.array_equal(gx, x) and np.array_equal(gxs, xs) \
                        and np.array_equal(gys, ys):
                    g.append(i)
                    break
            else:
                groups.append([i])
        results = [None] * n
        for g in groups:
            x, xs, ys = prepared[g[0]]
            mean, std = np.mean(x, axis=0), np.std(x, axis=0)
            xn = np.clip((x - mean) / (std + 1e-5), -self.clip, self.clip)
            raw = self.generate_paths(xn, xs, ys, pred_len, len(g) * sample_count, T, top_k, top_p)
            raw = raw.reshape(len(g), sample_count, pred_len, raw.shape[-1]).mean(axis=1)
            for j, idx in enumerate(g):
                pred = raw[j] * (std + 1e-5) + mean
                results[idx] = pd.DataFrame(pred, columns=self.price_cols + [self.vol_col, self.amt_col],
                                            index=y_timestamp_list[idx])
        return results


def build_numpy_predictor(model_sd, model_cfg, tok_sd, tok_cfg, max_context=512, clip=5, seed=None):
    tok = NumpyKronosTokenizer(tok_sd, tok_cfg)
    mdl = NumpyKronos(model_sd, model_cfg)
    return NumpyKronosPredictor(mdl, tok, max_context=max_context, clip=clip, seed=seed)


# =============================================================================
# module: kronos_gate.py
# =============================================================================
"""
kronos_gate.py - S4: Kronos AI final gate (runs only when S1-S3 agree).

* Kronos-small + Kronos-Tokenizer-base, CPU, loaded ONCE at startup.
* Weights: ./weights first (local runs: tools/run_local.py installs a reader
  for the folder tools/download_weights.py fills), Hugging Face second, at
  pinned revisions with SHA-256 checks, read straight into memory. On Dhan
  Cloud (no filesystem) the weights always come from Hugging Face.
* Engine: "torch" = the vendored official Kronos package (model/) and
  KronosPredictor.predict_batch; "numpy" = kronos_numpy.py (same maths, no
  torch, for Dhan Cloud's PyPI-only installs); "auto" = torch if importable.
* 10 paths = predict_batch with the same input repeated 10 times,
  sample_count=1, T=1.0, top_p=0.9, 3 future candles. Path direction = predicted
  close of candle 3 vs the last actual close. PASS if >= 7/10 paths agree with
  S1-S3 AND the median predicted move is >= 0.10% in that direction.
* Inference runs in a worker thread: > 60 s -> no trade this candle. A load
  failure or an inference error disables new trades (positions still managed).
"""

import concurrent.futures as cf
import hashlib
import json
import logging
import math
import time
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
import requests


log = logging.getLogger("nbcb.kronos")

HF_URL = "https://huggingface.co/%s/resolve/%s/%s"

# Optional hook (local runs only): callable(base_dir, subdir, filename) -> bytes | None.
# tools/run_local.py sets it; it stays None on Dhan Cloud.
LOCAL_WEIGHTS_READER = None


@dataclass
class GateResult:
    ran: bool = False
    passed: bool = False
    agree: int = 0
    total: int = 0
    up: int = 0
    down: int = 0
    median_move_pct: float = float("nan")
    elapsed: float = 0.0
    reason: str = ""
    closes: list = field(default_factory=list)

    def votes(self):
        return "%d/%d" % (self.agree, self.total) if self.ran else "-"


class KronosGate:
    def __init__(self, cfg, calendar):
        self.cfg = cfg
        self.calendar = calendar
        self.ready = False
        self.error = "not loaded"
        self.engine = ""
        self.predictor = None
        self.sources = {}
        self._pool = cf.ThreadPoolExecutor(max_workers=1, thread_name_prefix="kronos")
        self._running = None

    # ------------------------------------------------------------------ loading
    def _http_get(self, url, tries=3):
        last = None
        for i in range(tries):
            try:
                r = requests.get(url, timeout=(15, 180))
                if r.status_code == 200:
                    return r.content
                last = "HTTP %s" % r.status_code
            except requests.RequestException as e:
                last = type(e).__name__
            time.sleep(2 * (i + 1))
        raise IOError("download failed (%s): %s" % (last, url))

    def _fetch(self, repo, revision, sha256, subdir):
        blob = cfg_bytes = None
        reader = LOCAL_WEIGHTS_READER
        if reader is not None and self.cfg.KRONOS_WEIGHTS_DIR:
            blob = reader(self.cfg.KRONOS_WEIGHTS_DIR, subdir, "model.safetensors")
            cfg_bytes = reader(self.cfg.KRONOS_WEIGHTS_DIR, subdir, "config.json")
            if blob and cfg_bytes:
                if sha256 and hashlib.sha256(blob).hexdigest() != sha256:
                    log.warning("Local %s weights hash mismatch; ignoring the local copy", subdir)
                    blob = cfg_bytes = None
                else:
                    self.sources[subdir] = "local ./%s/%s" % (self.cfg.KRONOS_WEIGHTS_DIR, subdir)
            else:
                blob = cfg_bytes = None
        if blob is None:
            blob = self._http_get(HF_URL % (repo, revision, "model.safetensors"))
            got = hashlib.sha256(blob).hexdigest()
            if sha256 and got != sha256:
                raise IOError("%s weights SHA-256 mismatch (%s)" % (repo, got[:12]))
            cfg_bytes = self._http_get(HF_URL % (repo, revision, "config.json"))
            self.sources[subdir] = "huggingface %s@%s" % (repo, revision[:8])
        return json.loads(cfg_bytes.decode("utf-8")), blob

    def load(self):
        c = self.cfg
        t0 = time.time()
        try:
            tok_cfg, tok_blob = self._fetch(c.KRONOS_TOKENIZER_REPO, c.KRONOS_TOKENIZER_REVISION,
                                            c.KRONOS_TOKENIZER_SHA256, "Kronos-Tokenizer-base")
            mdl_cfg, mdl_blob = self._fetch(c.KRONOS_MODEL_REPO, c.KRONOS_MODEL_REVISION,
                                            c.KRONOS_MODEL_SHA256, "Kronos-small")
            engine = str(c.KRONOS_ENGINE).lower()
            if engine in ("auto", "torch"):
                try:
                    self._build_torch(tok_cfg, tok_blob, mdl_cfg, mdl_blob)
                except ImportError as e:
                    if engine == "torch":
                        raise
                    log.info("torch/vendored model not importable (%s); using the NumPy engine", e)
            if self.predictor is None:
                tsd = load_safetensors_bytes(tok_blob)
                msd = load_safetensors_bytes(mdl_blob)
                self.predictor = build_numpy_predictor(msd, mdl_cfg, tsd, tok_cfg, max_context=c.KRONOS_MAX_CONTEXT,
                                                       clip=c.KRONOS_CLIP, seed=c.KRONOS_SEED)
                self.engine = "numpy"
            self.ready = True
            self.error = ""
            log.info("Kronos ready: engine=%s tokenizer=[%s] model=[%s] in %.1fs", self.engine,
                     self.sources.get("Kronos-Tokenizer-base"), self.sources.get("Kronos-small"), time.time() - t0)
        except Exception as e:
            self.ready = False
            self.error = "%s: %s" % (type(e).__name__, e)
            log.critical("Kronos LOAD FAILED (%s). NO NEW TRADES; open positions are still managed.", self.error)
        return self.ready

    def _build_torch(self, tok_cfg, tok_blob, mdl_cfg, mdl_blob):
        import torch
        from model import Kronos, KronosPredictor, KronosTokenizer
        torch.set_num_threads(max(1, int(self.cfg.KRONOS_TORCH_THREADS)))
        if self.cfg.KRONOS_SEED is not None:
            torch.manual_seed(int(self.cfg.KRONOS_SEED))

        def state(blob):
            return {k: torch.from_numpy(np.array(v)) for k, v in load_safetensors_bytes(blob).items()}

        tok = KronosTokenizer(**tok_cfg)
        tok.load_state_dict(state(tok_blob), strict=True)
        tok.train(False)         # inference mode
        mdl = Kronos(**mdl_cfg)
        mdl.load_state_dict(state(mdl_blob), strict=True)
        mdl.train(False)
        self.predictor = KronosPredictor(mdl, tok, device="cpu", max_context=self.cfg.KRONOS_MAX_CONTEXT,
                                         clip=self.cfg.KRONOS_CLIP)
        self.engine = "torch"

    # ---------------------------------------------------------------- inference
    def _predict(self, x_df, x_ts, y_ts):
        c = self.cfg
        n = int(c.KRONOS_PATHS)
        outs = self.predictor.predict_batch([x_df] * n, [x_ts] * n, [y_ts] * n, pred_len=int(c.KRONOS_PRED_LEN),
                                            T=float(c.KRONOS_T), top_k=int(c.KRONOS_TOP_K),
                                            top_p=float(c.KRONOS_TOP_P), sample_count=int(c.KRONOS_SAMPLE_COUNT),
                                            verbose=False)
        return [float(o["close"].iloc[int(c.KRONOS_PRED_LEN) - 1]) for o in outs]

    def busy(self):
        return self._running is not None and not self._running.done()

    def evaluate(self, store, direction):
        c = self.cfg
        if not self.ready:
            return GateResult(reason="Kronos unavailable (%s)" % self.error)
        if self.busy():
            return GateResult(reason="Kronos busy (previous inference still running)")
        lookback = int(c.KRONOS_LOOKBACK)
        if len(store) < lookback:
            return GateResult(reason="Kronos needs %d futures candles, have %d" % (lookback, len(store)))
        x_df, x_ts = store.ohlcv_for_kronos(lookback)
        if x_df.isnull().values.any() or not np.isfinite(x_df.to_numpy(dtype=float)).all():
            return GateResult(reason="Kronos input has NaN/inf candles")
        y_ts = pd.Series(self.calendar.next_candle_starts(x_ts.iloc[-1].to_pydatetime(), int(c.KRONOS_PRED_LEN)))
        last = float(x_df["close"].iloc[-1])
        t0 = time.time()
        fut = self._pool.submit(self._predict, x_df, x_ts, y_ts)
        self._running = fut
        try:
            closes = fut.result(timeout=float(c.KRONOS_TIMEOUT_SECONDS))
        except cf.TimeoutError:
            return GateResult(elapsed=time.time() - t0,
                              reason="Kronos inference > %ss: no trade this candle" % c.KRONOS_TIMEOUT_SECONDS)
        except Exception as e:
            self._on_error("%s: %s" % (type(e).__name__, e))
            return GateResult(elapsed=time.time() - t0, reason="Kronos error: %s" % self.error)
        elapsed = time.time() - t0
        arr = np.asarray(closes, dtype=float)
        if arr.size == 0 or not np.isfinite(arr).all() or last <= 0:
            self._on_error("non-finite prediction")
            return GateResult(elapsed=elapsed, reason="Kronos error: non-finite prediction")
        moves = (arr - last) / last * 100.0
        up = int((moves > 0).sum())
        down = int((moves < 0).sum())
        agree = up if direction > 0 else down
        med = float(np.median(moves))
        ok_votes = agree >= int(c.KRONOS_MIN_AGREE)
        ok_move = direction * med >= float(c.KRONOS_MIN_MEDIAN_MOVE_PCT)
        passed = ok_votes and ok_move
        if passed:
            reason = "PASS"
        elif not ok_votes:
            reason = "only %d/%d paths agree" % (agree, arr.size)
        else:
            reason = "median move %+.3f%% below %.2f%%" % (med, c.KRONOS_MIN_MEDIAN_MOVE_PCT)
        return GateResult(True, passed, agree, int(arr.size), up, down, med, elapsed, reason,
                          [round(x, 2) for x in arr.tolist()])

    def evaluate_either(self, store):
        """Kronos as the only entry signal: (direction, GateResult). Bullish if enough paths end up
        with a large enough median rise, bearish for the mirror case, else (0, result)."""
        c = self.cfg
        r = self.evaluate(store, +1)
        if not r.ran or r.passed:
            return (1 if r.passed else 0), r
        bear_votes = r.down >= int(c.KRONOS_MIN_AGREE)
        bear_move = -r.median_move_pct >= float(c.KRONOS_MIN_MEDIAN_MOVE_PCT)
        if bear_votes and bear_move:
            return -1, GateResult(True, True, r.down, r.total, r.up, r.down, r.median_move_pct, r.elapsed,
                                  "PASS", r.closes)
        r.reason = "no direction: up %d / down %d of %d, median %+.3f%%" % (r.up, r.down, r.total,
                                                                             r.median_move_pct)
        return 0, r

    def _on_error(self, msg):
        log.critical("Kronos inference ERROR (%s)", msg)
        if self.cfg.KRONOS_ERROR_DISABLES_DAY:
            self.ready = False
            self.error = "inference error: %s" % msg
            log.critical("Kronos disabled for the rest of the run: NO NEW TRADES; positions still managed.")

    def shutdown(self):
        try:
            self._pool.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass


# =============================================================================
# module: orders.py
# =============================================================================
"""
orders.py - entry, exchange-side stop-loss, trailing modifications and exits.

STOP_MODE "SL_LIMIT" (default):
  BUY LIMIT at best ask -> wait <= 10 s -> cancel if unfilled (no chase) ->
  right after the fill a SELL STOP_LOSS (stop-limit) order goes to the exchange.
  Trailing = modify that order's trigger/limit. Exit = modify it into a
  marketable LIMIT (falls back to cancel + fresh SELL LIMIT), chasing the bid.
STOP_MODE "SUPER_ORDER" (optional):
  the entry is a Dhan Super Order (LIMIT entry + far target + SL leg); the SL
  leg is re-priced from the fill and trailed with modify_super_order.

Every SELL is preceded by a positions check (net quantity > 0) so the strategy
can never go short. DRY_RUN never calls an order endpoint; fills are simulated
using live quotes and logged as [DRY_RUN].
"""

import logging
import time
from dataclasses import dataclass, field


log = logging.getLogger("nbcb.orders")

LIVE = {"TRANSIT", "PENDING", "TRIGGERED", "PART_TRADED", "MODIFIED"}
DEAD = {"CANCELLED", "REJECTED", "EXPIRED"}


@dataclass
class OrderState:
    status: str = ""
    filled: int = 0
    avg: float = 0.0
    error: str = ""
    raw: dict = field(default_factory=dict)


@dataclass
class Position:
    no: int
    underlying: str
    direction: int
    contract: object
    qty: int
    entry_price: float
    entry_ts: float
    entry_order_id: str = ""
    entry_tag: str = ""
    sl_order_id: str = ""
    sl_trigger: float = 0.0
    sl_limit: float = 0.0
    high_water: float = 0.0
    be_done: bool = False
    status: str = "OPEN"
    exit_price: float = 0.0
    exit_ts: float = 0.0
    exit_reason: str = ""
    mode: str = "SL_LIMIT"
    last_modify_ts: float = 0.0
    last_poll_ts: float = 0.0
    triggered_ts: float = 0.0
    adopted: bool = False
    scalp: object = None              # risk.ScalpPlan when SCALP_MODE is on (futures target / stop / time stop)

    @property
    def side(self):
        return "CE" if self.direction > 0 else "PE"

    @property
    def tick(self):
        return self.contract.tick_size or 0.05


def _state(order):
    if not isinstance(order, dict):
        return OrderState()
    try:
        filled = int(float(order.get("filledQty") or 0))
    except (TypeError, ValueError):
        filled = 0
    try:
        avg = float(order.get("averageTradedPrice") or 0)
    except (TypeError, ValueError):
        avg = 0.0
    return OrderState(str(order.get("orderStatus") or ""), filled, avg,
                      str(order.get("omsErrorDescription") or ""), order)


class OrderManager:
    def __init__(self, broker, cfg, clock, live, dry_run, tag_prefix):
        self.broker = broker
        self.cfg = cfg
        self.clock = clock
        self.live = live
        self.dry = bool(dry_run)
        self.prefix = tag_prefix
        self.seq = 0

    # ---------------------------------------------------------------- helpers
    def tag(self, kind, no):
        self.seq += 1
        t = self.clock.now().strftime("%H%M%S")
        return ("%s-%s%d-%s-%d" % (self.prefix, kind, no, t, self.seq))[:30]

    def quote(self, contract, max_age=3.0):
        """(ltp, bid, ask) from the WebSocket if fresh, else Market Quote REST."""
        q = self.live.quote(contract.security_id) if self.live is not None else None
        if q is not None and q[3] <= max_age and q[0]:
            return q[0], q[1], q[2]
        if self.broker is None:
            return (q[0], q[1], q[2]) if q else (None, None, None)
        r = self.broker.quote(contract.segment, [contract.security_id])
        if not r.ok or contract.security_id not in (r.data or {}):
            return (q[0], q[1], q[2]) if q else (None, None, None)
        d = r.data[contract.security_id]
        depth = d.get("depth") or {}
        buy = (depth.get("buy") or [{}])[0] or {}
        sell = (depth.get("sell") or [{}])[0] or {}
        bid = float(buy.get("price") or 0) or None
        ask = float(sell.get("price") or 0) or None
        return float(d.get("last_price") or 0) or None, bid, ask

    def order_state(self, order_id):
        r = self.broker.order_by_id(order_id)
        if not r.ok:
            return None
        return _state(r.data)

    def wait_order(self, order_id, timeout, done, poll=0.35):
        """Poll until status in `done` (or timeout). Returns the last OrderState."""
        end = time.monotonic() + timeout
        st = OrderState()
        while True:
            s = self.order_state(order_id)
            if s is not None:
                st = s
                if st.status in done:
                    return st
            if time.monotonic() >= end:
                return st
            time.sleep(poll)

    def _resolve_order_id(self, r, tag):
        if r.ok and isinstance(r.data, dict) and r.data.get("orderId"):
            return str(r.data["orderId"])
        if r.kind in ("transient", "unknown", "rate"):
            for _ in range(4):           # the order may exist although the response was lost
                time.sleep(0.5)
                q = self.broker.order_by_tag(tag)
                if q.ok and isinstance(q.data, dict) and q.data.get("orderId"):
                    log.warning("Order %s found by correlationId after an unclear response", tag)
                    return str(q.data["orderId"])
        return ""

    def net_qty(self, security_id, any_product=False, read_in_dry_run=False):
        """Net open quantity for a security (None if positions are unavailable).

        Only INTRADAY positions count unless any_product (the pre-entry "existing
        position" check also counts CNC/MARGIN holdings of the same contract)."""
        if self.dry and not read_in_dry_run:
            return None
        r = self.broker.positions()
        if not r.ok:
            return None
        net = 0
        for p in r.data or []:
            if str(p.get("securityId")) != str(security_id):
                continue
            if any_product or str(p.get("productType", "INTRADAY")) == "INTRADAY":
                try:
                    net += int(float(p.get("netQty") or 0))
                except (TypeError, ValueError):
                    pass
        return net

    def _log_req(self, what, **kw):
        log.info("ORDER REQUEST %s %s", what, " ".join("%s=%s" % (k, v) for k, v in kw.items()))

    def _log_resp(self, what, r):
        log.info("ORDER RESPONSE %s ok=%s data=%s err=%s", what, r.ok, r.data if r.ok else "", "" if r.ok else r.short())

    # ------------------------------------------------------------------ entry
    def enter(self, no, underlying, direction, contract, limit_price, qty, sl_fn):
        """Place the entry. Returns (Position|None, note). sl_fn(fill_price) -> (trigger|None, note)."""
        limit_price = round_tick(limit_price, contract.tick_size, "nearest")
        if str(self.cfg.STOP_MODE).upper() == "SUPER_ORDER":
            return self._enter_super(no, underlying, direction, contract, limit_price, qty, sl_fn)
        tag = self.tag("E", no)
        self._log_req("ENTRY", tag=tag, sym=contract.symbol, sid=contract.security_id, side="BUY", type="LIMIT",
                      qty=qty, price=limit_price, product="INTRADAY", dry_run=self.dry)
        if self.dry:
            log.info("[DRY_RUN] SIMULATED FILL entry %s qty=%d @ %.2f", contract.symbol, qty, limit_price)
            pos = Position(no, underlying, direction, contract, qty, limit_price, self.clock.ts(),
                           "DRY-" + tag, tag, high_water=limit_price)
            return pos, "dry-run fill"
        r = self.broker.place_order(security_id=contract.security_id, exchange_segment="NSE_FNO",
                                    transaction_type="BUY", quantity=int(qty), order_type="LIMIT",
                                    product_type="INTRADAY", price=float(limit_price), trigger_price=0,
                                    validity="DAY", tag=tag)
        self._log_resp("ENTRY", r)
        oid = self._resolve_order_id(r, tag)
        if not oid:
            return None, "entry not placed: %s" % r.short()
        st = self.wait_order(oid, float(self.cfg.ENTRY_FILL_TIMEOUT_SECONDS), {"TRADED"} | DEAD)
        if st.status != "TRADED" and st.status not in DEAD:
            log.info("Entry %s not filled in %ss (status %s): cancelling, no chase", oid,
                     self.cfg.ENTRY_FILL_TIMEOUT_SECONDS, st.status)
            c = self.broker.cancel_order(oid)
            self._log_resp("CANCEL ENTRY", c)
            st = self.wait_order(oid, 6.0, {"TRADED"} | DEAD)
        log.info("ENTRY RESULT order=%s status=%s filled=%d avg=%.2f %s", oid, st.status, st.filled, st.avg,
                 st.error)
        if st.filled <= 0:
            return None, "entry %s (%s)" % (st.status or "unknown", st.error or "not filled")
        fill = st.avg if st.avg > 0 else limit_price
        pos = Position(no, underlying, direction, contract, int(st.filled), fill, self.clock.ts(), oid, tag,
                       high_water=fill)
        if st.status != "TRADED":
            log.warning("Partial entry fill %d/%d; managing the filled quantity", st.filled, qty)
        return pos, "filled %d @ %.2f" % (st.filled, fill)

    # ------------------------------------------------------------------- stops
    def place_stop(self, pos):
        """Exchange-side SELL stop-limit for the whole position. Returns 'OK', 'BREACHED' or 'FAILED'."""
        if pos.mode == "SUPER_ORDER":
            return self._super_modify_sl(pos, pos.sl_trigger)
        ltp, bid, _ = self.quote(pos.contract)
        ref = bid or ltp
        if ref and pos.sl_trigger >= ref:
            log.warning("SL trigger %.2f already at/above market %.2f: stop is breached", pos.sl_trigger, ref)
            return "BREACHED"
        limit = stop_limit_price(pos.sl_trigger, pos.tick, self.cfg)
        tag = self.tag("S", pos.no)
        self._log_req("STOP", tag=tag, sym=pos.contract.symbol, side="SELL", type="STOP_LOSS", qty=pos.qty,
                      trigger=pos.sl_trigger, price=limit, dry_run=self.dry)
        if self.dry:
            pos.sl_order_id, pos.sl_limit = "DRY-" + tag, limit
            return "OK"
        for attempt in range(2):
            r = self.broker.place_order(security_id=pos.contract.security_id, exchange_segment="NSE_FNO",
                                        transaction_type="SELL", quantity=int(pos.qty), order_type="STOP_LOSS",
                                        product_type="INTRADAY", price=float(limit),
                                        trigger_price=float(pos.sl_trigger), validity="DAY", tag=tag)
            self._log_resp("STOP", r)
            oid = self._resolve_order_id(r, tag)
            if oid:
                st = self.wait_order(oid, 4.0, {"PENDING", "TRIGGERED", "TRADED", "PART_TRADED"} | DEAD)
                if st.status not in DEAD:
                    pos.sl_order_id, pos.sl_limit = oid, limit
                    log.info("STOP LIVE order=%s status=%s trigger=%.2f limit=%.2f", oid, st.status,
                             pos.sl_trigger, limit)
                    return "OK"
                log.error("STOP order %s %s: %s", oid, st.status, st.error)
            tag = self.tag("S", pos.no)
            time.sleep(0.3)
        return "FAILED"

    def modify_stop(self, pos, new_trigger):
        if pos.mode == "SUPER_ORDER":
            ok = self._super_modify_sl(pos, new_trigger) == "OK"
            return ok
        ltp, bid, _ = self.quote(pos.contract)
        ref = bid or ltp
        if ref and new_trigger >= ref - pos.tick:
            log.info("Skip SL modify to %.2f: market %.2f too close", new_trigger, ref)
            return False
        limit = stop_limit_price(new_trigger, pos.tick, self.cfg)
        self._log_req("MODIFY STOP", order=pos.sl_order_id, trigger=new_trigger, price=limit, dry_run=self.dry)
        if self.dry:
            pos.sl_trigger, pos.sl_limit = new_trigger, limit
            return True
        r = self.broker.modify_order(pos.sl_order_id, "STOP_LOSS", pos.qty, limit, new_trigger)
        self._log_resp("MODIFY STOP", r)
        if r.ok:
            pos.sl_trigger, pos.sl_limit = new_trigger, limit
            return True
        return False

    def poll_stop(self, pos):
        """'OPEN', 'STOPPED' (exit price recorded), 'TRIGGERED' (stop-limit triggered, not yet
        filled) or 'MISSING' (no live stop order)."""
        if self.dry:
            ltp, bid, _ = self.quote(pos.contract, max_age=10)
            if ltp and ltp <= pos.sl_trigger:
                if pos.mode == "SUPER_ORDER" or ltp >= pos.sl_limit:
                    px = min(ltp, pos.sl_trigger)
                    log.info("[DRY_RUN] SIMULATED STOP FILL %s @ %.2f (ltp %.2f)", pos.contract.symbol, px, ltp)
                    pos.exit_price, pos.exit_ts = px, self.clock.ts()
                    return "STOPPED"
                return "TRIGGERED"        # gapped below the stop-limit price: not filled
            return "OPEN"
        if pos.mode == "SUPER_ORDER":
            return self._super_poll(pos)
        if not pos.sl_order_id:
            return "MISSING"
        st = self.order_state(pos.sl_order_id)
        if st is None:
            return "OPEN"
        if st.status == "TRADED":
            pos.exit_price = st.avg or pos.sl_limit
            pos.exit_ts = self.clock.ts()
            log.info("STOP FILLED order=%s avg=%.2f", pos.sl_order_id, pos.exit_price)
            return "STOPPED"
        if st.status in DEAD:
            log.error("Stop order %s is %s (%s)", pos.sl_order_id, st.status, st.error)
            return "MISSING"
        if st.status in ("TRIGGERED", "PART_TRADED"):
            return "TRIGGERED"
        return "OPEN"

    # -------------------------------------------------------------------- exit
    def _exit_px(self, pos, attempt):
        ltp, bid, _ = self.quote(pos.contract, max_age=2.0)
        if bid:
            px = bid - attempt * pos.tick * max(1, attempt)
        elif ltp:
            px = ltp * (1 - 0.005 * (attempt + 1))
        else:
            px = (pos.sl_limit or pos.entry_price * 0.5)
        return max(pos.tick, round_tick(px, pos.tick, "down")), ltp

    def exit(self, pos, reason):
        """Close the position. Returns True when flat (exit price recorded on pos)."""
        pos.status = "EXITING"
        pos.exit_reason = reason
        log.info("EXIT START %s reason=%s qty=%d", pos.contract.symbol, reason, pos.qty)
        if self.dry:
            px, ltp = self._exit_px(pos, 0)
            pos.exit_price, pos.exit_ts = px, self.clock.ts()
            log.info("[DRY_RUN] SIMULATED EXIT %s qty=%d @ %.2f (ltp %s)", pos.contract.symbol, pos.qty, px, ltp)
            return True
        if pos.mode == "SUPER_ORDER":
            if self._super_exit(pos):
                return True
        else:
            st = self.order_state(pos.sl_order_id) if pos.sl_order_id else None
            if st is not None and st.status == "TRADED":
                pos.exit_price, pos.exit_ts = st.avg or pos.sl_limit, self.clock.ts()
                log.info("EXIT: stop already filled @ %.2f", pos.exit_price)
                return True
            if st is not None and st.status in LIVE:
                for attempt in range(int(self.cfg.EXIT_MAX_ATTEMPTS)):
                    px, _ = self._exit_px(pos, attempt)
                    self._log_req("EXIT VIA STOP->LIMIT", order=pos.sl_order_id, price=px, attempt=attempt)
                    r = self.broker.modify_order(pos.sl_order_id, "LIMIT", pos.qty, px, 0)
                    self._log_resp("EXIT MODIFY", r)
                    if not r.ok:
                        st = self.order_state(pos.sl_order_id) or st
                        if st.status == "TRADED":
                            pos.exit_price, pos.exit_ts = st.avg or pos.sl_limit, self.clock.ts()
                            log.info("EXIT: stop filled @ %.2f while converting", pos.exit_price)
                            return True
                        break                      # cannot convert: cancel it and sell fresh
                    st = self.wait_order(pos.sl_order_id, float(self.cfg.EXIT_CHASE_SECONDS), {"TRADED"} | DEAD)
                    if st.status == "TRADED":
                        pos.exit_price, pos.exit_ts = st.avg or px, self.clock.ts()
                        log.info("EXIT FILLED order=%s avg=%.2f", pos.sl_order_id, pos.exit_price)
                        return True
                    if st.status in DEAD:
                        break
                if st.status not in DEAD:
                    c = self.broker.cancel_order(pos.sl_order_id)
                    self._log_resp("CANCEL STOP", c)
                    st = self.wait_order(pos.sl_order_id, 5.0, {"TRADED"} | DEAD)
                    if st.status == "TRADED":
                        pos.exit_price, pos.exit_ts = st.avg, self.clock.ts()
                        return True
            elif st is None and pos.sl_order_id:
                # status unknown: cancel the stop anyway so a fresh SELL can never double up
                c = self.broker.cancel_order(pos.sl_order_id)
                self._log_resp("CANCEL STOP (status unknown)", c)
                st = self.wait_order(pos.sl_order_id, 4.0, {"TRADED"} | DEAD)
                if st.status == "TRADED":
                    pos.exit_price, pos.exit_ts = st.avg or pos.sl_limit, self.clock.ts()
                    return True
        return self._sell_flat(pos)

    def _sell_flat(self, pos):
        """Fresh SELL LIMIT for whatever is still open, chasing the bid. Never sells more than net qty."""
        net = self.net_qty(pos.contract.security_id)
        if net is None:
            time.sleep(1.0)
            net = self.net_qty(pos.contract.security_id)
        if net is None:
            log.critical("EXIT BLOCKED: positions API unavailable; will retry")
            pos.status = "OPEN"
            return False
        if net <= 0:
            log.info("EXIT: already flat (net qty %d)", net)
            if not pos.exit_price:
                ltp, bid, _ = self.quote(pos.contract)
                pos.exit_price = bid or ltp or pos.sl_limit
            pos.exit_ts = self.clock.ts()
            return True
        tag = self.tag("X", pos.no)
        oid = ""
        for attempt in range(int(self.cfg.EXIT_MAX_ATTEMPTS)):
            px, _ = self._exit_px(pos, attempt)
            if not oid:
                self._log_req("EXIT SELL", tag=tag, sym=pos.contract.symbol, qty=net, price=px)
                r = self.broker.place_order(security_id=pos.contract.security_id, exchange_segment="NSE_FNO",
                                            transaction_type="SELL", quantity=int(net), order_type="LIMIT",
                                            product_type="INTRADAY", price=float(px), trigger_price=0,
                                            validity="DAY", tag=tag)
                self._log_resp("EXIT SELL", r)
                oid = self._resolve_order_id(r, tag)
                if not oid:
                    time.sleep(0.5)
                    continue
            else:
                r = self.broker.modify_order(oid, "LIMIT", net, px, 0)
                self._log_resp("EXIT CHASE", r)
            st = self.wait_order(oid, float(self.cfg.EXIT_CHASE_SECONDS), {"TRADED"} | DEAD)
            if st.status == "TRADED":
                pos.exit_price, pos.exit_ts = st.avg or px, self.clock.ts()
                log.info("EXIT FILLED order=%s avg=%.2f", oid, pos.exit_price)
                return True
            if st.status in DEAD:
                oid = ""
                tag = self.tag("X", pos.no)
                n2 = self.net_qty(pos.contract.security_id)
                if n2 is not None and n2 <= 0:
                    pos.exit_ts = self.clock.ts()
                    return True
                net = n2 or net
        log.critical("EXIT NOT CONFIRMED for %s after %d attempts", pos.contract.symbol, self.cfg.EXIT_MAX_ATTEMPTS)
        pos.status = "OPEN"
        return False

    def cancel_stop(self, pos):
        if self.dry or not pos.sl_order_id or pos.mode == "SUPER_ORDER":
            return
        st = self.order_state(pos.sl_order_id)
        if st is not None and st.status in LIVE:
            r = self.broker.cancel_order(pos.sl_order_id)
            self._log_resp("CANCEL ORPHAN STOP", r)

    # ------------------------------------------------------------ super order
    def _enter_super(self, no, underlying, direction, contract, limit_price, qty, sl_fn):
        tag = self.tag("E", no)
        sl0, note = sl_fn(limit_price)
        if sl0 is None:
            return None, note
        target = round_tick(limit_price * (1 + float(self.cfg.SUPER_ORDER_TARGET_PCT) / 100.0), contract.tick_size,
                            "down")
        self._log_req("SUPER ENTRY", tag=tag, sym=contract.symbol, qty=qty, price=limit_price, target=target,
                      sl=sl0, dry_run=self.dry)
        if self.dry:
            pos = Position(no, underlying, direction, contract, qty, limit_price, self.clock.ts(), "DRY-" + tag, tag,
                           sl_trigger=sl0, high_water=limit_price, mode="SUPER_ORDER")
            pos.sl_limit = sl0
            log.info("[DRY_RUN] SIMULATED SUPER ORDER FILL %s qty=%d @ %.2f", contract.symbol, qty, limit_price)
            return pos, "dry-run fill"
        r = self.broker.place_super_order(security_id=contract.security_id, exchange_segment="NSE_FNO",
                                          transaction_type="BUY", quantity=int(qty), order_type="LIMIT",
                                          product_type="INTRADAY", price=float(limit_price),
                                          targetPrice=float(target), stopLossPrice=float(sl0), trailingJump=0.0,
                                          tag=tag)
        self._log_resp("SUPER ENTRY", r)
        oid = self._resolve_order_id(r, tag)
        if not oid:
            return None, "super order not placed: %s" % r.short()
        st = self.wait_order(oid, float(self.cfg.ENTRY_FILL_TIMEOUT_SECONDS), {"TRADED", "CLOSED"} | DEAD)
        if st.status not in ("TRADED", "CLOSED") and st.status not in DEAD:
            c = self.broker.cancel_super_order(oid, "ENTRY_LEG")
            self._log_resp("CANCEL SUPER ENTRY", c)
            st = self.wait_order(oid, 6.0, {"TRADED", "CLOSED"} | DEAD)
        if st.filled <= 0:
            return None, "super entry %s (%s)" % (st.status or "unknown", st.error or "not filled")
        fill = st.avg if st.avg > 0 else limit_price
        pos = Position(no, underlying, direction, contract, int(st.filled), fill, self.clock.ts(), oid, tag,
                       high_water=fill, mode="SUPER_ORDER")
        pos.sl_order_id = oid
        pos.sl_trigger = pos.sl_limit = sl0
        return pos, "filled %d @ %.2f (super order)" % (st.filled, fill)

    def _super_modify_sl(self, pos, trigger):
        self._log_req("SUPER SL", order=pos.entry_order_id, stopLossPrice=trigger, dry_run=self.dry)
        if self.dry:
            pos.sl_trigger = pos.sl_limit = trigger
            return "OK"
        r = self.broker.modify_super_order(pos.entry_order_id, "STOP_LOSS_LEG", order_type="LIMIT",
                                           stopLossPrice=float(trigger), trailingJump=0.0)
        self._log_resp("SUPER SL", r)
        if r.ok:
            pos.sl_trigger = pos.sl_limit = trigger
            return "OK"
        return "FAILED"

    def _super_legs(self, pos):
        r = self.broker.super_order_list()
        if not r.ok or not isinstance(r.data, list):
            return None
        for so in r.data:
            if str(so.get("orderId")) == str(pos.entry_order_id):
                return {leg.get("legName"): leg for leg in (so.get("legDetails") or [])}
        return None

    def _super_poll(self, pos):
        legs = self._super_legs(pos)
        if legs is None:
            return "OPEN"
        for name in ("STOP_LOSS_LEG", "TARGET_LEG"):
            leg = legs.get(name) or {}
            if leg.get("orderStatus") == "TRADED":
                net = self.net_qty(pos.contract.security_id)
                if net is not None and net <= 0:
                    pos.exit_price = float(leg.get("averageTradedPrice") or 0) or float(leg.get("price") or 0) \
                        or float(leg.get("triggerPrice") or 0) or pos.sl_trigger
                    pos.exit_ts = self.clock.ts()
                    log.info("SUPER ORDER %s filled; exit ~%.2f", name, pos.exit_price)
                    return "STOPPED"
        sl = legs.get("STOP_LOSS_LEG") or {}
        if sl.get("orderStatus") in DEAD:
            return "MISSING"
        return "OPEN"

    def _super_exit(self, pos):
        for attempt in range(int(self.cfg.EXIT_MAX_ATTEMPTS)):
            px, _ = self._exit_px(pos, attempt)
            r = self.broker.modify_super_order(pos.entry_order_id, "TARGET_LEG", order_type="LIMIT",
                                               targetPrice=float(px))
            self._log_resp("SUPER EXIT (target->%.2f)" % px, r)
            time.sleep(float(self.cfg.EXIT_CHASE_SECONDS))
            net = self.net_qty(pos.contract.security_id)
            if net is not None and net <= 0:
                pos.exit_price, pos.exit_ts = px, self.clock.ts()
                return True
        for leg in ("TARGET_LEG", "STOP_LOSS_LEG"):
            r = self.broker.cancel_super_order(pos.entry_order_id, leg)
            self._log_resp("SUPER CANCEL %s" % leg, r)
        return False


# =============================================================================
# module: main.py (strategy)
# =============================================================================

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
        return datetime.fromtimestamp(record.created, IST).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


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
        self.clock = Clock()
        self.cal = Calendar(cfg.NSE_HOLIDAYS, cfg.SESSION_START, cfg.SESSION_END)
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
        return at(d or self.today, hhmm)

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

        self.master = InstrumentMaster(download_master(c.INSTRUMENT_MASTER_URL, c.UNDERLYINGS))
        for name in c.UNDERLYINGS:
            spot = self.master.spot(name)
            fut = self.master.futures(name, self.today, c.FUT_ROLL_ON_EXPIRY_DAY)
            self.u[name] = UState(name, spot, fut, CandleStore(name + "-spot"), CandleStore(name + "-fut"))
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
                df, r = fetch_history(self.broker, us.fut, "FUTIDX", days, self.today, self.clock.ts(), oi=True)
                if df is not None:
                    us.fut_store.merge_api(df)
                if len(us.fut_store) >= c.KRONOS_LOOKBACK:
                    break
            recent = us.fut_store.tail(30)
            us.oi_from_api = bool(len(recent)) and bool((recent["oi"].fillna(0) > 0).mean() > 0.9)
            df, r = fetch_history(self.broker, us.spot, "INDEX", c.HISTORY_DAYS, self.today, self.clock.ts(),
                                    oi=False)
            if df is not None:
                us.spot_store.merge_api(df)
            last = us.fut_store.last_start()
            log.info("%s warm-up: futures %d candles (OI from history API: %s), index %d candles, last %s",
                     us.name, len(us.fut_store), "yes" if us.oi_from_api else "NO -> live snapshots",
                     len(us.spot_store), ist_from_epoch(last) if last else "-")
            if self.use_kronos and len(us.fut_store) < c.KRONOS_LOOKBACK:
                log.warning("%s: only %d futures candles (< %d): Kronos will skip until enough history",
                            us.name, len(us.fut_store), c.KRONOS_LOOKBACK)
            if self.use_vpin:
                self.vpin_warmup(us)

    def vpin_warmup(self, us):
        c = self.cfg
        if us.min_store is None:
            us.min_store = CandleStore(us.name + "-fut1m", max_rows=12000)
        df, r = fetch_history(self.broker, us.fut, "FUTIDX", c.VPIN_HISTORY_DAYS, self.today, self.clock.ts(),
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
        self.master = InstrumentMaster(download_master(c.INSTRUMENT_MASTER_URL, c.UNDERLYINGS))
        days_back = min(89, int(c.VPIN_HISTORY_DAYS) + int(math.ceil(n * 7 / 5.0)) + 4)
        kw = dict(buckets_per_day=c.VPIN_BUCKETS_PER_DAY, window=c.VPIN_WINDOW_BUCKETS, adv_days=c.VPIN_ADV_DAYS,
                  sigma_bars=c.VPIN_SIGMA_BARS, cdf_buckets=c.VPIN_CDF_BUCKETS, flow_buckets=c.VPIN_FLOW_BUCKETS,
                  min_history=c.VPIN_MIN_HISTORY_BUCKETS)
        session = (c.ENTRY_START, c.ENTRY_END, c.SQUARE_OFF_TIME, c.COOLDOWN_CANDLES_AFTER_EXIT, c.MAX_ENTRIES_PER_DAY)
        charges = ChargeModel(c)
        for name in c.UNDERLYINGS:
            fut = self.master.futures(name, self.today, c.FUT_ROLL_ON_EXPIRY_DAY)
            df, r = fetch_history(self.broker, fut, "FUTIDX", days_back, self.today, self.clock.ts(), oi=True,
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
            label = [ist_from_epoch(d * 86400).strftime("%Y-%m-%d") for d in days]
            log.info("REPLAY %s %s: %d one-minute bars, sessions %s .. %s (%d), computed in %.1fs", name, fut.symbol,
                     len(df), label[0] if label else "-", label[-1] if label else "-", len(days), time.time() - t0)
            opt = self.option_replay(name, rd, qty, charges) if c.VPIN_REPLAY_OPTIONS else None
            fills = opt.price_all(trades, off, md) if opt is not None else [(None, "")] * len(trades)
            at_entry = {sg[0]: sg for sg in sigs}
            for t, (f, why) in zip(trades, fills):
                sg = at_entry.get(t.entry_ts)
                log.info("REPLAY %s %s %s in %s @ %.2f -> out %s @ %.2f (%s) | %+.1f pts | at entry VPIN pct %s flow %s%s%s",
                         name, ist_from_epoch(t.entry_ts).strftime("%Y-%m-%d"), "CE" if t.direction > 0 else "PE",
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
        first = ist_from_epoch(rd.replay_days[0] * 86400).date()
        flag, expiries = replay_expiries(listed, first, self.cal)
        step = strike_step(self.master.option_strikes(name, listed[0], "CE"))
        days_back = max(0, (self.today - first).days)

        def why_not(r):
            return "API %s %s" % (r.kind, r.code) if r is not None else "API error"

        def rolling(day, flag_, code, strike, side):
            r = self.broker.rolling_option(spot_c.security_id, flag_, code, strike, "CALL" if side == "CE" else "PUT",
                                           day.isoformat(), (day + timedelta(days=1)).isoformat())
            if not r.ok:
                return None, why_not(r)
            return parse_rolling(r.data, side), "no bars"

        def listed_bars(expiry, strike, side):
            con = self.master.option(name, expiry, strike, side)
            if con is None:
                return None, "contract not in the instrument master"
            df, r = fetch_history(self.broker, con, "OPTIDX", days_back, self.today, self.clock.ts(), oi=False,
                                    interval=1)
            return (bars_dict(df, strike), "no bars") if df is not None else (None, why_not(r))

        def index_bars():
            df, r = fetch_history(self.broker, spot_c, "INDEX", days_back, self.today, self.clock.ts(), oi=False,
                                    interval=1)
            return (bars_dict(df), "no bars") if df is not None else (None, why_not(r))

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
            left = (epoch_from_ist(at(exp, "15:30")) - ts) / 86400.0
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
                us.expiry = choose_expiry(r.data, self.today, md)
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
                 ist_from_epoch(self.risk.last_exit_ts) if self.risk.last_exit_ts else "-", len(open_pos))
        if open_pos:
            self.adopt_position(open_pos[0], ours, num)
        if self.risk.loss_cap_hit():
            self.risk.halt("daily loss cap already reached before restart")

    @staticmethod
    def _order_ts(o):
        for k in ("exchangeTime", "updateTime", "createTime"):
            s = str(o.get(k) or "")
            try:
                return epoch_from_ist(datetime.strptime(s[:19], "%Y-%m-%d %H:%M:%S"))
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
                trig = round_tick(entry * (1 - c.SL_MIN_PCT / 100.0), contract.tick_size, "up")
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
                        log.warning("Skipped stale candle boundary %s", ist_from_epoch(b))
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
        bt = ist_from_epoch(b)
        if bt <= self.t(c.SESSION_START) or bt > self.t(c.SESSION_END):
            return
        t0 = time.time()
        evals = {name: self.evaluate(us, start) for name, us in self.u.items()}

        # exit rule on the open position's index
        if self.position is not None and self.position.status == "OPEN":
            us = self.u.get(self.position.underlying)
            ev = evals.get(self.position.underlying)
            if us is not None and ev is not None and ev.data_ok:
                hit, e9 = ema_exit(us.spot_store.closes(), self.position.direction, c.PRICE_EMA_PERIOD,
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
        ev = CandleEval(us.name, Signal(), Signal(), Signal())
        ev.s5 = Signal()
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
        ev.s1 = s1_oi(fclose, us.fut_store.ois(), c.OI_EMA_PERIOD, c.OI_CROSS_LOOKBACK)
        ev.s2 = s2_price(us.spot_store.closes(), c.PRICE_EMA_PERIOD, c.PRICE_CROSS_LOOKBACK, c.WHIPSAW_WINDOW,
                           c.WHIPSAW_MAX_CROSSES)
        vwap = (fut or {}).get("atp") or session_vwap(us.fut_store, self.today)
        ev.s3 = s3_orderflow(fut, float(fclose[-1]), vwap, c.DELTA_MIN_FRACTION, c.IMBALANCE_BULL,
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
        a = candle_atr(df.index.to_numpy(dtype=np.int64), df["high"].to_numpy(dtype=float),
                         df["low"].to_numpy(dtype=float), df["close"].to_numpy(dtype=float), self.cfg.SCALP_ATR_PERIOD)
        return float(a[-1]) if len(a) else float("nan")

    @staticmethod
    def _vpin_pct(ev):
        cdf = (ev.s5.values if ev.s5 is not None else {}).get("cdf")
        return cdf * 100.0 if cdf is not None and math.isfinite(cdf) else 0.0

    def _needs_prev(self, start):
        return ist_from_epoch(start).time() > parse_hhmm(self.cfg.SESSION_START)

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
                df, r = fetch_history(self.broker, contract, instr, 1 if quick else 3, self.today,
                                        self.clock.ts(), oi=oi)
                if df is not None and len(df):
                    store.merge_api(df[df.index < b])
                elif r is not None and not r.ok:
                    log.warning("history refresh %s: %s", contract.symbol, r.short())
            if self.use_vpin and not quick and us.min_store is not None:
                df, r = fetch_history(self.broker, us.fut, "FUTIDX", 0, self.today, self.clock.ts(), oi=False,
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
        pick = pick_strike(r.data, side, c.OPTION_STRIKE_OFFSET)
        if pick is None:
            return False, "option chain empty" if pick_atm(r.data) is None else \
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
                 ist_from_epoch(p.deadline).strftime("%H:%M:%S") if p.deadline else "off",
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
                          ist_from_epoch(pos.entry_ts).strftime("%H:%M:%S"), pos.entry_price,
                          ist_from_epoch(self.risk.last_exit_ts).strftime("%H:%M:%S"), px, reason, gross,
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


if __name__ != "nbcb_single_file_under_test":
    run()
