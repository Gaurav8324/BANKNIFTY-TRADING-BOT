# =============================================================================
# Overnight Breakout v1  -  Dhan Cloud strategy (Python 3.11, DhanHQ v2, dhanhq SDK)   [single-file build: shared modules merged in]
#
# Buys a NIFTY weekly option that breaks out 50 % from its 09:20 price and holds it overnight:
#   1. at 09:20 pick the CE and the PE whose premium is closest to Rs 62.5, only inside Rs 50-75 (nearest weekly
#      expiry at least one day away, so the option is still alive the next morning);
#   2. place a buy-stop 50 % above each one's 09:20 price (Rs 60 -> buy at Rs 90): an exchange stop-loss BUY order;
#   3. once bought, an exchange stop-loss 50 % below the buy price (Rs 90 -> Rs 45); no target;
#   4. a position that survives the day is carried overnight (product MARGIN) and sold the next trading day at 09:25.
# Each side trades at most once a day: if the CE is stopped out and the PE breaks out later, the PE is bought too.
# Paper mode rebuilds the previous day's position from Dhan's 1-minute history each morning (Dhan Cloud keeps no
# files between runs), so a paper position is settled exactly as the rules would have settled it.
# REPLAY_DAYS > 0 replays the rules over Dhan's history (real 1-minute option prices) instead of trading.
# See README.md (section "Overnight Breakout") for setup, schedule and the replay.
# =============================================================================

# ============================== CONFIG (edit here) ===========================
# Flat assignments only (safe to edit in the Dhan Cloud browser editor).

# --- run mode ------------------------------------------------------------------------------------------
DRY_RUN = True                     # True: paper trading, no order is ever sent. Live orders need False here
                                   #   AND the Global Variable DRY_RUN not "true".
TAG_PREFIX = "OBNB1"               # correlationId prefix of every order (restart recovery finds them by it)
STRATEGY_NAME = "Overnight Breakout v1"
REPLAY_DAYS = 0                    # >0: do not trade; replay the rules over the last N sessions of Dhan's history
                                   #   (real 1-minute option prices), log every trade and a summary, then stop
                                   #   (max 60)

# --- instrument ----------------------------------------------------------------------------------------------
UNDERLYING = "NIFTY"               # index with weekly options (BANKNIFTY has monthly expiries only)
LOTS = 1
PRODUCT_TYPE = "MARGIN"            # carry-forward (NRML) product: the position is held overnight
OPTION_MIN_DAYS_TO_EXPIRY = 1      # nearest expiry at least this many calendar days away (1: on an expiry day the
                                   #   next week's options are used, since today's expire before tomorrow's exit)
INSTRUMENT_MASTER_URL = "https://images.dhan.co/api-data/api-scrip-master-detailed.csv"

# --- the rules ----------------------------------------------------------------------------------------------------
SELECT_TIME = "09:20"              # pick the options on their price at this time (close of the minute before)
TARGET_PREMIUM = 62.5              # the CE / PE whose premium is closest to this ...
PREMIUM_MIN = 50.0                 # ... and inside this range (no option in range: that side is skipped today)
PREMIUM_MAX = 75.0
BREAKOUT_PCT = 50.0                # buy-stop this % above the selection price (Rs 60 -> Rs 90)
STOP_PCT = 50.0                    # stop-loss this % below the buy price (Rs 90 -> Rs 45); no target
ENTRY_END = "15:25"                # buy-stops not filled by then are cancelled
EXIT_TIME = "09:25"                # positions carried overnight are sold the next trading day at this time
TRADE_CE = True
TRADE_PE = True

# --- orders ------------------------------------------------------------------------------------------------------------
BUY_STOP_MODE = "exchange"         # live: exchange = a STOP_LOSS BUY order rests at the exchange from 09:20;
                                   #   watch = the strategy watches the price and buys at the trigger
                                   #   (exchange falls back to watch if Dhan rejects the buy-stop order)
ENTRY_LIMIT_BUFFER_PCT = 3.0       # the buy-stop's limit price this % above its trigger (no fill above it)
ENTRY_MAX_ATTEMPTS = 5             # watch mode: entry orders tried per side before giving up for the day
MAX_SPREAD_PCT = 5.0               # watch mode: option (ask - bid) at most this % of its mid price
ENTRY_FILL_TIMEOUT_SECONDS = 10
BUYSTOP_POLL_SECONDS = 2.0         # live: how often a resting buy-stop's status is read
SL_LIMIT_BUFFER_PCT = 5.0          # stop-limit price this far beyond the trigger
SL_LIMIT_BUFFER_MIN_TICKS = 2
STOP_POLL_SECONDS = 2.0
POSITION_RECONCILE_SECONDS = 30
STOP_TRIGGER_GRACE_SECONDS = 3.0   # a triggered stop-limit not filled after this is chased
EXIT_CHASE_SECONDS = 2.0
EXIT_MAX_ATTEMPTS = 8

# --- risk & switches ---------------------------------------------------------------------------------------------------
DAILY_LOSS_CAP = 0.0               # Rs, >0: no new buy-stop and positions closed once the day's P&L reaches -cap;
                                   #   0 = off (the method's own risk is the 50 % stop on each position)
CHECK_MARGIN = True                # live: ask Dhan's margin calculator before arming a buy-stop
KILL_SWITCH_EXITS = True           # a kill switch also closes open positions

# --- session (IST) ---------------------------------------------------------------------------------------------
SESSION_START = "09:15"
SESSION_END = "15:30"
NO_DATA_CLOSED_AFTER = "09:25"     # no market data by then: holiday, stop
HOLIDAYS = [
    "2026-01-15", "2026-01-26", "2026-03-03", "2026-03-26", "2026-03-31", "2026-04-03",
    "2026-04-14", "2026-05-01", "2026-05-28", "2026-06-26", "2026-09-14", "2026-10-02",
    "2026-10-20", "2026-11-10", "2026-11-24", "2026-12-25",
]                                  # NSE trading holidays; add 2027 when NSE publishes them

# --- replay (REPLAY_DAYS) -----------------------------------------------------------------------------------------------
REPLAY_SLIPPAGE_PCT = 0.3          # option slippage per side, % of premium ...
REPLAY_SLIPPAGE_MIN = 0.05         # ... at least this many rupees
REPLAY_EXPIRY_CODE_NEAREST = 1     # Dhan's expired-options expiryCode of the nearest expiry (set 0 if the replay's
                                   #   expiry check says the premiums look one expiry too far)
REPLAY_MAX_OPTION_CALLS = 1500

# --- API & infrastructure -----------------------------------------------------------------------------------------------
HTTP_TIMEOUT_SECONDS = 8
ORDER_RATE_PER_SEC = 8             # Dhan: 10/s for the account (shared by all strategies)
DATA_RATE_PER_SEC = 1              # history calls per second (Dhan: 5/s for the account)
NON_TRADING_RATE_PER_SEC = 10
QUOTE_MIN_INTERVAL_SECONDS = 1.05
OPTION_CHAIN_MIN_INTERVAL_SECONDS = 3.1
WS_STALE_SECONDS = 20
LOOP_SLEEP_SECONDS = 0.25
EVAL_DELAY_SECONDS = 2.0           # a minute is handled this long after it closes
HISTORY_WAIT_SECONDS = 20          # paper: the 09:19 bars are read from the history API this long after 09:20
CHECK_DHAN_KILL_SWITCH = True
KILL_SWITCH_REFRESH_LEAD_SECONDS = 15

# --- Dhan Cloud variables (filled in when the run starts; never write secrets in) ---------------------------------------
CLIENT_ID = "{{CLIENT_ID}}"
ACCESS_TOKEN = "{{ACCESS_TOKEN}}"
TRADING_ENABLED_VAR = "{{TRADING_ENABLED}}"     # Global Variable: "true" / "false"
KILL_SWITCH_URL_VAR = "{{KILL_SWITCH_URL}}"     # optional live kill switch (see README)
DRY_RUN_VAR = "{{DRY_RUN}}"                     # Global Variable: "true" forces paper trading
# ============================ END OF CONFIG ==================================
_CONFIG = {    # every CONFIG setting above, by name (tests check this list is complete)
    "DRY_RUN": DRY_RUN, "TAG_PREFIX": TAG_PREFIX, "STRATEGY_NAME": STRATEGY_NAME, "REPLAY_DAYS": REPLAY_DAYS,
    "UNDERLYING": UNDERLYING, "LOTS": LOTS, "PRODUCT_TYPE": PRODUCT_TYPE,
    "OPTION_MIN_DAYS_TO_EXPIRY": OPTION_MIN_DAYS_TO_EXPIRY, "INSTRUMENT_MASTER_URL": INSTRUMENT_MASTER_URL,
    "SELECT_TIME": SELECT_TIME, "TARGET_PREMIUM": TARGET_PREMIUM, "PREMIUM_MIN": PREMIUM_MIN,
    "PREMIUM_MAX": PREMIUM_MAX, "BREAKOUT_PCT": BREAKOUT_PCT, "STOP_PCT": STOP_PCT, "ENTRY_END": ENTRY_END,
    "EXIT_TIME": EXIT_TIME, "TRADE_CE": TRADE_CE, "TRADE_PE": TRADE_PE, "BUY_STOP_MODE": BUY_STOP_MODE,
    "ENTRY_LIMIT_BUFFER_PCT": ENTRY_LIMIT_BUFFER_PCT, "ENTRY_MAX_ATTEMPTS": ENTRY_MAX_ATTEMPTS,
    "MAX_SPREAD_PCT": MAX_SPREAD_PCT, "ENTRY_FILL_TIMEOUT_SECONDS": ENTRY_FILL_TIMEOUT_SECONDS,
    "BUYSTOP_POLL_SECONDS": BUYSTOP_POLL_SECONDS, "SL_LIMIT_BUFFER_PCT": SL_LIMIT_BUFFER_PCT,
    "SL_LIMIT_BUFFER_MIN_TICKS": SL_LIMIT_BUFFER_MIN_TICKS, "STOP_POLL_SECONDS": STOP_POLL_SECONDS,
    "POSITION_RECONCILE_SECONDS": POSITION_RECONCILE_SECONDS,
    "STOP_TRIGGER_GRACE_SECONDS": STOP_TRIGGER_GRACE_SECONDS, "EXIT_CHASE_SECONDS": EXIT_CHASE_SECONDS,
    "EXIT_MAX_ATTEMPTS": EXIT_MAX_ATTEMPTS, "DAILY_LOSS_CAP": DAILY_LOSS_CAP, "CHECK_MARGIN": CHECK_MARGIN,
    "KILL_SWITCH_EXITS": KILL_SWITCH_EXITS, "SESSION_START": SESSION_START, "SESSION_END": SESSION_END,
    "NO_DATA_CLOSED_AFTER": NO_DATA_CLOSED_AFTER, "HOLIDAYS": HOLIDAYS, "REPLAY_SLIPPAGE_PCT": REPLAY_SLIPPAGE_PCT,
    "REPLAY_SLIPPAGE_MIN": REPLAY_SLIPPAGE_MIN, "REPLAY_EXPIRY_CODE_NEAREST": REPLAY_EXPIRY_CODE_NEAREST,
    "REPLAY_MAX_OPTION_CALLS": REPLAY_MAX_OPTION_CALLS, "HTTP_TIMEOUT_SECONDS": HTTP_TIMEOUT_SECONDS,
    "ORDER_RATE_PER_SEC": ORDER_RATE_PER_SEC, "DATA_RATE_PER_SEC": DATA_RATE_PER_SEC,
    "NON_TRADING_RATE_PER_SEC": NON_TRADING_RATE_PER_SEC, "QUOTE_MIN_INTERVAL_SECONDS": QUOTE_MIN_INTERVAL_SECONDS,
    "OPTION_CHAIN_MIN_INTERVAL_SECONDS": OPTION_CHAIN_MIN_INTERVAL_SECONDS, "WS_STALE_SECONDS": WS_STALE_SECONDS,
    "LOOP_SLEEP_SECONDS": LOOP_SLEEP_SECONDS, "EVAL_DELAY_SECONDS": EVAL_DELAY_SECONDS,
    "HISTORY_WAIT_SECONDS": HISTORY_WAIT_SECONDS, "CHECK_DHAN_KILL_SWITCH": CHECK_DHAN_KILL_SWITCH,
    "KILL_SWITCH_REFRESH_LEAD_SECONDS": KILL_SWITCH_REFRESH_LEAD_SECONDS, "CLIENT_ID": CLIENT_ID,
    "ACCESS_TOKEN": ACCESS_TOKEN, "TRADING_ENABLED_VAR": TRADING_ENABLED_VAR,
    "KILL_SWITCH_URL_VAR": KILL_SWITCH_URL_VAR, "DRY_RUN_VAR": DRY_RUN_VAR,
}


# =============================================================================
# module: ofcore.py
# =============================================================================
"""
ofcore.py - the order-flow engine shared by the three strategies, their replay mode and the offline backtest.

Everything is computed from 1-minute bars (open, high, low, close, volume, OI), the only order-flow data
Dhan keeps history for. Live, the bars are built from the market feed; in a replay they come from Dhan's
history API. The live strategy and its backtest therefore make the same decisions from the same numbers.
Neither the feed nor the history says which side started a trade, so every delta here is an estimate. The live
strategy also estimates a trade-level delta from the feed (quote rule, else tick rule) and logs it next to the bar
delta for comparison only; decisions use the bar delta.

Per 1-minute bar
  delta     buy minus sell volume, by Bulk Volume Classification (BVC; Easley, Lopez de Prado and O'Hara,
            2016): buy share = N(dP / sigma), dP the bar's close-to-close change, sigma the standard deviation
            of the last 375 such changes (one session; overnight gaps excluded), N the normal distribution.
  profile   the bar's volume spread evenly over the price bins its high-low range covers.

Per session
  VWAP of the typical price, with volume-weighted standard-deviation bands; cumulative delta (CVD);
  the developing volume profile with its POC / VAH / VAL (70 % value area, CBOT method) and the previous
  session's final POC / VAH / VAL / high / low / close.

Per N-minute "order-flow candle" (a footprint candle from 1-minute bars)
  OHLC, volume, delta, the lowest and highest running delta inside the candle (min / max delta), the
  candle's own POC / VAH / VAL and where its POC sits in its range, the CVD at the candle's low and high,
  ATR of the candles, relative volume against the same slot of earlier sessions, OI and its change.

Setups (find_setups), all evaluated on a closed candle, with levels known before that candle opened:
  responsive  price probes a value edge (VAL / VAH, VWAP -/+ k sd, previous session's VAL / VAH), is
              rejected (closes back inside) and the order flow confirms: the candle's delta turned the
              other way, the CVD diverged from price at the new extreme, or selling / buying was absorbed.
              Target: back to value (VWAP or POC). The classic auction-market "fade the edge" trade.
  initiative  a trend day (price above a rising VWAP, CVD rising, value migrating with it) pulls back
              into the VWAP zone and the order flow defends it (delta with the trend on the pullback
              candle). Target: a multiple of the risk.
"""

import math
from collections import deque

SQRT2 = math.sqrt(2.0)


def norm_cdf(x):
    return 0.5 * (1.0 + math.erf(x / SQRT2))


def hhmm(minute):
    """Minute of the day -> 'HH:MM'."""
    return "%02d:%02d" % (int(minute) // 60, int(minute) % 60)


def parse_hhmm(text):
    h, m = str(text).strip().split(":")
    return int(h) * 60 + int(m)


# --------------------------------------------------------------------------- #
# volume profile helpers
# --------------------------------------------------------------------------- #
def spread_volume(profile, low, high, vol, bin_size):
    """Add `vol` spread evenly over the bins [low, high] covers (dict bin index -> volume)."""
    if vol <= 0:
        return
    a = int(math.floor(low / bin_size))
    b = int(math.floor(high / bin_size))
    if b < a:
        b = a
    share = vol / (b - a + 1)
    for k in range(a, b + 1):
        profile[k] = profile.get(k, 0.0) + share


def value_area(profile, bin_size, pct=0.70):
    """(poc, vah, val) prices of a profile, or None. POC = centre of the busiest bin (ties: the one nearer the
    profile's middle); the value area grows from the POC one bin at a time towards the busier side until it
    holds `pct` of the volume. VAH / VAL are the outer edges of the value area's top / bottom bins."""
    if not profile:
        return None
    lo_k = min(profile)
    hi_k = max(profile)
    n = hi_k - lo_k + 1
    vols = [0.0] * n
    total = 0.0
    for k, vv in profile.items():
        vols[k - lo_k] = vv
        total += vv
    if total <= 0:
        return None
    mid = (n - 1) / 2.0
    best = 0
    for i in range(1, n):
        if vols[i] > vols[best] + 1e-12 or (abs(vols[i] - vols[best]) <= 1e-12 and abs(i - mid) < abs(best - mid)):
            best = i
    lo = hi = best
    acc = vols[best]
    target = pct * total
    while acc < target - 1e-9 and (lo > 0 or hi < n - 1):
        up = vols[hi + 1] if hi < n - 1 else -1.0
        dn = vols[lo - 1] if lo > 0 else -1.0
        if up >= dn:
            hi += 1
            acc += up
        else:
            lo -= 1
            acc += dn
    poc = (lo_k + best + 0.5) * bin_size
    return poc, (lo_k + hi + 1) * bin_size, (lo_k + lo) * bin_size


def default_bin_size(price, tick=0.05, pct=0.0005):
    """A price bin of about `pct` of the price (5 bps), a whole number of ticks, at least one tick."""
    if price <= 0:
        return max(tick, 0.05)
    raw = price * pct
    n = max(1, int(round(raw / tick)))
    return round(n * tick, 6)


# --------------------------------------------------------------------------- #
# candle record
# --------------------------------------------------------------------------- #
class Candle:
    """One closed N-minute order-flow candle and the session state at its close."""

    __slots__ = ("day", "slot", "start", "end", "o", "h", "l", "c", "v", "delta", "dmin", "dmax", "nbars",
                 "cvd", "cvd_lo", "cvd_hi", "vwap", "sd", "spoc", "svah", "sval", "ppoc", "pvah", "pval",
                 "phigh", "plow", "pclose", "shigh", "slow", "sopen", "orh", "orl", "atr", "rvol", "oi", "doi",
                 "cpoc", "cvah", "cval", "first", "tick_delta", "bin")

    def __init__(self):
        self.day = self.slot = self.start = self.end = None
        self.o = self.h = self.l = self.c = self.v = None
        self.delta = self.dmin = self.dmax = self.nbars = None
        self.cvd = self.cvd_lo = self.cvd_hi = self.vwap = self.sd = None
        self.spoc = self.svah = self.sval = self.ppoc = self.pvah = self.pval = None
        self.phigh = self.plow = self.pclose = self.shigh = self.slow = self.sopen = None
        self.orh = self.orl = self.atr = self.rvol = self.oi = self.doi = None
        self.cpoc = self.cvah = self.cval = self.first = self.tick_delta = self.bin = None

    @property
    def dpct(self):
        return self.delta / self.v if self.v else 0.0

    @property
    def clv(self):
        """Close location in the candle's range: 0 = at the low, 1 = at the high."""
        rng = self.h - self.l
        return (self.c - self.l) / rng if rng > 0 else 0.5

    @property
    def poc_pos(self):
        rng = self.h - self.l
        return (self.cpoc - self.l) / rng if (rng > 0 and self.cpoc is not None) else 0.5

    def brief(self):
        """One log line: the candle's order flow and the session's levels."""
        return ("%s-%s O%.2f H%.2f L%.2f C%.2f V%.0f delta %+.0f (%+.0f%%, min %+.0f max %+.0f) CVD %+.0f "
                "VWAP %.2f sd %.2f POC %.2f VA %.2f-%.2f ATR %s rvol %s%s"
                % (_hm(self.start), _hm(self.end), self.o, self.h, self.l, self.c, self.v, self.delta,
                   100.0 * self.dpct, self.dmin, self.dmax, self.cvd, self.vwap, self.sd or 0.0, self.spoc,
                   self.sval, self.svah, ("%.2f" % self.atr) if self.atr else "-",
                   ("%.2f" % self.rvol) if self.rvol else "-",
                   (" tick-delta %+.0f" % self.tick_delta) if self.tick_delta is not None else ""))


def _hm(minute):
    return "%02d:%02d" % (int(minute) // 60, int(minute) % 60) if minute is not None else "--:--"


# --------------------------------------------------------------------------- #
# the engine
# --------------------------------------------------------------------------- #
class FlowEngine:
    """Feed 1-minute bars in time order with add_bar(); it returns a Candle whenever one closes.

    session_start: minute of the day the session (and the candle grid) starts, e.g. 555 for 09:15.
    bin_size: price bin of the volume profiles; None = default_bin_size() of the session's first price.
    """

    def __init__(self, candle_minutes=5, session_start=555, bin_size=None, tick=0.05, sigma_bars=375,
                 atr_period=14, rvol_sessions=10, value_area_pct=0.70, or_minutes=15, keep_candles=600):
        self.n = int(candle_minutes)
        self.session_start = int(session_start)
        self.fixed_bin = bin_size
        self.tick = tick
        self.sigma_bars = int(sigma_bars)
        self.atr_period = int(atr_period)
        self.rvol_sessions = int(rvol_sessions)
        self.va_pct = value_area_pct
        self.or_minutes = int(or_minutes)
        self.candles = deque(maxlen=keep_candles)
        self._dps = deque()
        self._s1 = 0.0
        self._s2 = 0.0
        self._trs = deque(maxlen=self.atr_period)
        self._slot_vol = {}
        self.day = None
        self.prev_levels = None          # (poc, vah, val, high, low, close) of the previous session
        self._reset_session(None)
        self._cur = None

    # ----- session -----
    def _reset_session(self, day):
        self.day = day
        self.bin = self.fixed_bin
        self.last_close = None
        self.pv = self.vv = self.p2v = 0.0
        self.cvd = 0.0
        self.profile = {}
        self.shigh = None
        self.slow = None
        self.sopen = None
        self.orh = None
        self.orl = None
        self.session_candles = 0
        self.last_oi = None
        self.last_candle_close = None
        self.prev_candle_oi = None

    def _end_session(self):
        if self.day is None or not self.profile:
            return
        va = value_area(self.profile, self.bin, self.va_pct)
        if va:
            self.prev_levels = (va[0], va[1], va[2], self.shigh, self.slow, self.last_close)

    # ----- sigma of 1-minute changes (BVC) -----
    def _add_dp(self, dp):
        self._dps.append(dp)
        self._s1 += dp
        self._s2 += dp * dp
        if len(self._dps) > self.sigma_bars:
            old = self._dps.popleft()
            self._s1 -= old
            self._s2 -= old * old

    def sigma(self):
        n = len(self._dps)
        if n < 30:
            return 0.0
        mean = self._s1 / n
        var = self._s2 / n - mean * mean
        return math.sqrt(var) if var > 0 else 0.0

    def bar_delta(self, o, c, v):
        """BVC delta of a bar (uses the sigma *before* this bar is added)."""
        dp = c - (self.last_close if self.last_close is not None else o)
        s = self.sigma()
        if v <= 0:
            return 0.0, dp
        if s <= 0:
            return (v if dp > 0 else -v if dp < 0 else 0.0), dp
        return v * (2.0 * norm_cdf(dp / s) - 1.0), dp

    # ----- candle grid -----
    def slot_of(self, minute):
        return (int(minute) - self.session_start) // self.n

    def slot_end(self, slot):
        """Minute of the day at which candle `slot` closes (its last minute + 1)."""
        return self.session_start + (slot + 1) * self.n

    # ----- main entry point -----
    def add_bar(self, day, minute, o, h, l, c, v, oi=0.0, tick_delta=None):
        """Add the 1-minute bar starting at `minute` of `day`. Returns the list of candles that closed (0, 1,
        or 2 when a gap skipped a candle's last minute: the older candle is closed first)."""
        out = []
        if day != self.day:
            if self._cur is not None:
                out.append(self._close_candle())
            self._end_session()
            self._reset_session(day)
        if self.bin is None:
            self.bin = default_bin_size(c, self.tick)
        slot = self.slot_of(minute)
        if slot < 0:
            return out
        if self._cur is not None and slot != self._cur["slot"]:
            out.append(self._close_candle())
        delta, dp = self.bar_delta(o, c, v)
        if self.last_close is not None:
            self._add_dp(dp)
        self.last_close = c
        # session
        tp = (h + l + c) / 3.0
        self.pv += tp * v
        self.p2v += tp * tp * v
        self.vv += v
        before = self.cvd
        self.cvd += delta
        spread_volume(self.profile, l, h, v, self.bin)
        if self.sopen is None:
            self.sopen = o
        self.shigh = h if self.shigh is None else max(self.shigh, h)
        self.slow = l if self.slow is None else min(self.slow, l)
        if minute < self.session_start + self.or_minutes:
            self.orh = h if self.orh is None else max(self.orh, h)
            self.orl = l if self.orl is None else min(self.orl, l)
        if oi:
            self.last_oi = oi
        # candle
        cur = self._cur
        if cur is None:
            cur = self._cur = {"slot": slot, "start": minute, "o": o, "h": h, "l": l, "c": c, "v": 0.0,
                               "delta": 0.0, "run": 0.0, "dmin": 0.0, "dmax": 0.0, "nbars": 0, "prof": {},
                               "cvd0": before, "tick": None}
        cur["h"] = max(cur["h"], h)
        cur["l"] = min(cur["l"], l)
        cur["c"] = c
        cur["v"] += v
        cur["delta"] += delta
        cur["run"] += delta
        cur["dmin"] = min(cur["dmin"], cur["run"])
        cur["dmax"] = max(cur["dmax"], cur["run"])
        cur["nbars"] += 1
        spread_volume(cur["prof"], l, h, v, self.bin)
        if tick_delta is not None:
            cur["tick"] = (cur["tick"] or 0.0) + tick_delta
        if minute + 1 >= self.slot_end(slot):
            out.append(self._close_candle())
        return out

    def close_if_due(self, minute_now):
        """Live: close the open candle once its end time has passed (when its last minute had no bar)."""
        if self._cur is not None and minute_now >= self.slot_end(self._cur["slot"]):
            return self._close_candle()
        return None

    def _close_candle(self):
        cur = self._cur
        self._cur = None
        k = Candle()
        k.day = self.day
        k.slot = cur["slot"]
        k.start = self.session_start + cur["slot"] * self.n
        k.end = self.slot_end(cur["slot"])
        k.o, k.h, k.l, k.c, k.v = cur["o"], cur["h"], cur["l"], cur["c"], cur["v"]
        k.delta, k.dmin, k.dmax, k.nbars = cur["delta"], cur["dmin"], cur["dmax"], cur["nbars"]
        k.tick_delta = cur["tick"]
        k.cvd = self.cvd
        k.cvd_lo = cur["cvd0"] + cur["dmin"]
        k.cvd_hi = cur["cvd0"] + cur["dmax"]
        if self.vv > 0:
            vwap = self.pv / self.vv
            var = self.p2v / self.vv - vwap * vwap
            k.vwap, k.sd = vwap, (math.sqrt(var) if var > 0 else 0.0)
        else:
            k.vwap, k.sd = k.c, 0.0
        va = value_area(self.profile, self.bin, self.va_pct)
        k.spoc, k.svah, k.sval = va if va else (k.c, k.h, k.l)
        cva = value_area(cur["prof"], self.bin, self.va_pct)
        k.cpoc, k.cvah, k.cval = cva if cva else (k.c, k.h, k.l)
        if self.prev_levels:
            k.ppoc, k.pvah, k.pval, k.phigh, k.plow, k.pclose = self.prev_levels
        k.shigh, k.slow, k.sopen, k.orh, k.orl = self.shigh, self.slow, self.sopen, self.orh, self.orl
        # ATR (the session's first candle uses its own range: no overnight gap)
        first = self.session_candles == 0
        if first or self.last_candle_close is None:
            tr = k.h - k.l
        else:
            pc = self.last_candle_close
            tr = max(k.h - k.l, abs(k.h - pc), abs(k.l - pc))
        self._trs.append(tr)
        k.atr = sum(self._trs) / len(self._trs) if len(self._trs) >= min(5, self.atr_period) else None
        # relative volume against the same slot of earlier sessions
        hist = self._slot_vol.get(k.slot)
        if hist and len(hist) >= 3:
            avg = sum(hist) / len(hist)
            k.rvol = k.v / avg if avg > 0 else None
        else:
            k.rvol = None
        if hist is None:
            hist = self._slot_vol[k.slot] = deque(maxlen=self.rvol_sessions)
        hist.append(k.v)
        k.oi = self.last_oi
        k.doi = (self.last_oi - self.prev_candle_oi) if (self.last_oi and self.prev_candle_oi) else 0.0
        self.prev_candle_oi = self.last_oi
        k.first = first
        k.bin = self.bin
        self.session_candles += 1
        self.last_candle_close = k.c
        self.candles.append(k)
        return k

    def session_history(self):
        """Today's closed candles, oldest first."""
        out = []
        for k in reversed(self.candles):
            if k.day != self.day:
                break
            out.append(k)
        out.reverse()
        return out


# --------------------------------------------------------------------------- #
# setups
# --------------------------------------------------------------------------- #
class Signal:
    __slots__ = ("side", "kind", "level", "ref", "stop", "target", "score", "why")

    def __init__(self, side, kind, level, ref, stop, target, score, why):
        self.side, self.kind, self.level, self.ref = side, kind, level, ref
        self.stop, self.target, self.score, self.why = stop, target, score, why

    @property
    def risk(self):
        return abs(self.ref - self.stop)

    @property
    def rr(self):
        r = self.risk
        return abs(self.target - self.ref) / r if r > 0 else 0.0

    def __repr__(self):
        return "Signal(%s %s @%s ref=%.2f stop=%.2f tgt=%.2f rr=%.2f | %s)" % (
            self.side, self.kind, self.level, self.ref, self.stop, self.target, self.rr, self.why)


DEFAULT_SETUP = {
    # which setups
    "responsive": True,
    "initiative": True,
    # responsive: value edges probed
    "r_levels": ("VA", "SD", "PVA"),     # developing VA edges, VWAP -/+ k sd, previous session's VA edges
    "r_sd_k": 2.0,
    "r_va_min_candles": 6,               # developing VA counts only after this many candles of the session
    "r_flow": "any",                     # delta | div | absorb | any | all2 (at least two) | none
    "r_delta_min": 0.05,                 # candle delta / volume in the trade's direction
    "r_absorb_k": 1.5,                   # |min (or max) running delta| >= k x the average |candle delta|
    "r_div_lookback": 6,                 # candles searched for the prior extreme (CVD divergence)
    "r_clv_min": 0.5,                    # close in the upper half (long) / lower half (short) of the candle
    "r_target": "near",                  # vwap | poc | near (the nearer of the two in the trade's direction)
    # initiative
    "i_slope_candles": 6,                # VWAP / CVD / POC compared with this many candles ago
    "i_zone_sd": 0.25,                   # the pullback must reach VWAP + this many sd (long; minus for short)
    "i_delta_min": 0.10,
    "i_need_poc_migration": True,
    "i_rr": 1.2,
    # momentum: the session trends away from VWAP and the order flow is with it
    "momentum": False,
    "m_z_min": 0.5,                      # close at least this many sd beyond VWAP ...
    "m_z_max": 2.0,                      # ... and at most this many (not chasing the extreme)
    "m_slope_candles": 6,
    "m_slope_min": 0.1,                  # VWAP moved at least this many ATR over m_slope_candles
    "m_cvd_min": 0.03,                   # session CVD / session volume at least this, in the trade's direction
    "m_or_break": True,                  # close beyond the opening range
    "m_delta_min": 0.0,                  # the candle's delta / volume at least this, in the trade's direction
    "m_pullback": "none",                # none | ret3 (the last 3 candles moved against the trend) | vwapzone
    "m_zone_sd": 0.75,                   # vwapzone: the candle reached VWAP +- this many sd
    "m_stop": "candle",                  # candle (beyond the candle's extreme) | vwap (beyond the VWAP)
    "m_rr": 1.0,
    # shared
    "stop_buf_atr": 0.15,                # stop beyond the candle's extreme by this many ATR
    "stop_min_atr": 0.4,                 # stop distance at least this many ATR (widened up to it)
    "stop_max_atr": 1.6,                 # ... and at most this many (else no trade)
    "min_rr": 0.8,                       # target at least this many times the risk (else no trade)
    "max_rr": 2.0,                       # target capped at this many times the risk
    "min_rvol": 0.0,                     # candle volume at least this many times its slot's average
    "max_vwap_atr": 0.0,                 # > 0: no responsive trade further than this many ATR from VWAP ...
}


def _avg_abs_delta(hist, n=20):
    vals = [abs(k.delta) for k in list(hist)[-n - 1:-1]]
    return sum(vals) / len(vals) if vals else 0.0


def _bounded_stop(side, ref, raw_stop, atr, p):
    """Clamp the stop distance to [stop_min_atr, stop_max_atr] x ATR; None when it is too wide."""
    dist = (ref - raw_stop) if side == "LONG" else (raw_stop - ref)
    lo, hi = p["stop_min_atr"] * atr, p["stop_max_atr"] * atr
    if dist > hi:
        return None
    dist = max(dist, lo)
    return ref - dist if side == "LONG" else ref + dist


def _flow_confirms(side, k, hist, p):
    """Which order-flow confirmations the candle shows for a responsive trade; returns a list of names."""
    got = []
    sgn = 1.0 if side == "LONG" else -1.0
    if k.v > 0 and sgn * k.dpct >= p["r_delta_min"]:
        got.append("delta")
    avg = _avg_abs_delta(hist)
    if avg > 0:
        if side == "LONG" and k.dmin <= -p["r_absorb_k"] * avg and k.clv >= 0.6:
            got.append("absorb")
        if side == "SHORT" and k.dmax >= p["r_absorb_k"] * avg and k.clv <= 0.4:
            got.append("absorb")
    look = [x for x in list(hist)[-p["r_div_lookback"] - 1:-1] if x.day == k.day]
    if look:
        if side == "LONG":
            j = min(look, key=lambda x: x.l)
            if k.l < j.l and k.cvd_lo > j.cvd_lo:
                got.append("div")
        else:
            j = max(look, key=lambda x: x.h)
            if k.h > j.h and k.cvd_hi < j.cvd_hi:
                got.append("div")
    return got


def _flow_ok(got, mode):
    if mode == "none":
        return True
    if mode == "any":
        return bool(got)
    if mode == "all2":
        return len(got) >= 2
    return mode in got


def find_setups(hist, p=None):
    """Signals on the last candle of `hist` (a sequence of Candle, oldest first). Levels come from the
    candle before it, so nothing the candle itself moved is used as its own level."""
    p = p or DEFAULT_SETUP
    if len(hist) < 3:
        return []
    k = hist[-1]
    prev = hist[-2]
    if k.atr is None or k.atr <= 0 or prev.day != k.day or k.v <= 0:
        return []
    if p["min_rvol"] > 0 and (k.rvol is None or k.rvol < p["min_rvol"]):
        return []
    out = []
    ses = [x for x in hist if x.day == k.day]
    ncand = len(ses)
    atr = k.atr

    # ---------------- responsive: fade a value edge back into value ----------------
    if p["responsive"]:
        for side in ("LONG", "SHORT"):
            levels = []
            if "VA" in p["r_levels"] and ncand - 1 >= p["r_va_min_candles"]:
                levels.append(("VAL" if side == "LONG" else "VAH", prev.sval if side == "LONG" else prev.svah))
            if "SD" in p["r_levels"] and prev.sd and prev.sd > 0:
                lvl = prev.vwap - p["r_sd_k"] * prev.sd if side == "LONG" else prev.vwap + p["r_sd_k"] * prev.sd
                levels.append(("VWAP%s%gsd" % ("-" if side == "LONG" else "+", p["r_sd_k"]), lvl))
            if "PVA" in p["r_levels"] and k.pval is not None:
                levels.append(("pVAL" if side == "LONG" else "pVAH", k.pval if side == "LONG" else k.pvah))
            hit = None
            for name, lvl in levels:
                if lvl is None:
                    continue
                if side == "LONG" and k.l <= lvl < k.c:
                    hit = (name, lvl) if hit is None or lvl < hit[1] else hit       # the deepest level probed
                if side == "SHORT" and k.h >= lvl > k.c:
                    hit = (name, lvl) if hit is None or lvl > hit[1] else hit
            if hit is None:
                continue
            if side == "LONG" and k.clv < p["r_clv_min"]:
                continue
            if side == "SHORT" and k.clv > 1.0 - p["r_clv_min"]:
                continue
            if p["max_vwap_atr"] > 0 and abs(k.c - prev.vwap) > p["max_vwap_atr"] * atr:
                continue
            got = _flow_confirms(side, k, hist, p)
            if not _flow_ok(got, p["r_flow"]):
                continue
            ref = k.c
            raw = (k.l - p["stop_buf_atr"] * atr) if side == "LONG" else (k.h + p["stop_buf_atr"] * atr)
            stop = _bounded_stop(side, ref, raw, atr, p)
            if stop is None:
                continue
            risk = abs(ref - stop)
            cands = []
            if p["r_target"] in ("vwap", "near"):
                cands.append(k.vwap)
            if p["r_target"] in ("poc", "near"):
                cands.append(k.spoc)
            cands = [t for t in cands if (t > ref if side == "LONG" else t < ref)]
            if not cands:
                continue
            tgt = min(cands) if side == "LONG" else max(cands)
            if abs(tgt - ref) < p["min_rr"] * risk:
                continue
            cap = p["max_rr"] * risk
            tgt = min(tgt, ref + cap) if side == "LONG" else max(tgt, ref - cap)
            score = (abs(tgt - ref) / risk) * (1.0 + 0.5 * len(got))
            out.append(Signal(side, "responsive", hit[0], ref, stop, tgt, score,
                              "%s probed %.2f, closed back inside; flow: %s" % (hit[0], hit[1], ",".join(got) or "-")))

    # ---------------- initiative: trend-day pullback to VWAP, defended by the flow ----------------
    if p["initiative"]:
        m = p["i_slope_candles"]
        if ncand > m:
            back = ses[-1 - m]
            for side in ("LONG", "SHORT"):
                sgn = 1.0 if side == "LONG" else -1.0
                if sgn * (k.c - k.vwap) <= 0:
                    continue
                if sgn * (k.vwap - back.vwap) <= 0 or sgn * (k.cvd - back.cvd) <= 0:
                    continue
                if p["i_need_poc_migration"] and sgn * (k.spoc - back.spoc) < 0:
                    continue
                zone = prev.vwap + sgn * p["i_zone_sd"] * (prev.sd or 0.0)
                if side == "LONG" and not (k.l <= zone and k.c > prev.vwap):
                    continue
                if side == "SHORT" and not (k.h >= zone and k.c < prev.vwap):
                    continue
                if sgn * k.dpct < p["i_delta_min"]:
                    continue
                ref = k.c
                raw = (k.l - p["stop_buf_atr"] * atr) if side == "LONG" else (k.h + p["stop_buf_atr"] * atr)
                stop = _bounded_stop(side, ref, raw, atr, p)
                if stop is None:
                    continue
                risk = abs(ref - stop)
                tgt = ref + sgn * p["i_rr"] * risk
                score = p["i_rr"] * (1.0 + abs(k.dpct))
                out.append(Signal(side, "initiative", "VWAP", ref, stop, tgt, score,
                                  "trend %s: pullback to VWAP %.2f held, delta %+.0f%%"
                                  % ("up" if side == "LONG" else "down", prev.vwap, 100 * k.dpct)))

    # ---------------- momentum: trend away from VWAP with the session's order flow behind it ----------------
    if p.get("momentum"):
        m = p["m_slope_candles"]
        if ncand > m and k.sd and k.sd > 0:
            back = ses[-1 - m]
            sv = sum(x.v for x in ses)
            for side in ("LONG", "SHORT"):
                sgn = 1.0 if side == "LONG" else -1.0
                z = sgn * (k.c - k.vwap) / k.sd
                if not (p["m_z_min"] <= z <= p["m_z_max"]):
                    continue
                if sgn * (k.vwap - back.vwap) < p["m_slope_min"] * atr:
                    continue
                if sv <= 0 or sgn * k.cvd / sv < p["m_cvd_min"]:
                    continue
                if p["m_or_break"] and (k.orh is None or (k.c <= k.orh if side == "LONG" else k.c >= k.orl)):
                    continue
                if sgn * k.dpct < p["m_delta_min"]:
                    continue
                if p["m_pullback"] == "ret3":
                    b3 = ses[-4] if ncand >= 4 else ses[0]
                    if sgn * (k.c - b3.c) >= 0:
                        continue
                elif p["m_pullback"] == "vwapzone":
                    zone = prev.vwap + sgn * p["m_zone_sd"] * (prev.sd or 0.0)
                    if (side == "LONG" and k.l > zone) or (side == "SHORT" and k.h < zone):
                        continue
                ref = k.c
                if p["m_stop"] == "vwap":
                    raw = (k.vwap - p["stop_buf_atr"] * atr) if side == "LONG" else (k.vwap + p["stop_buf_atr"] * atr)
                else:
                    raw = (k.l - p["stop_buf_atr"] * atr) if side == "LONG" else (k.h + p["stop_buf_atr"] * atr)
                stop = _bounded_stop(side, ref, raw, atr, p)
                if stop is None:
                    continue
                risk = abs(ref - stop)
                tgt = ref + sgn * p["m_rr"] * risk
                score = z * (1.0 + sgn * k.cvd / sv)
                out.append(Signal(side, "momentum", "VWAP%+.1fsd" % (sgn * z), ref, stop, tgt, score,
                                  "trend %s: %.1f sd %s VWAP %.2f, VWAP %+.1f ATR in %d candles, session delta %+.0f%%, "
                                  "candle delta %+.0f%%" % ("up" if side == "LONG" else "down", z,
                                                            "above" if side == "LONG" else "below", k.vwap,
                                                            (k.vwap - back.vwap) / atr, m, 100 * k.cvd / sv,
                                                            100 * k.dpct)))
    return out


def best_signal(signals):
    if not signals:
        return None
    return max(signals, key=lambda s: s.score)


# --------------------------------------------------------------------------- #
# exits on the underlying, minute by minute (shared by the replay / backtest and the live position check)
# --------------------------------------------------------------------------- #
class ExitPlan:
    """Underlying-price exits of one trade: stop, target, optional breakeven, time stop."""

    __slots__ = ("side", "entry", "stop", "target", "risk", "be_at_r", "be_done", "deadline", "best")

    def __init__(self, side, entry, stop, target, deadline_minute=None, be_at_r=0.0):
        self.side = side
        self.entry = entry
        self.stop = stop
        self.target = target
        self.risk = abs(entry - stop)
        self.be_at_r = be_at_r
        self.be_done = False
        self.deadline = deadline_minute
        self.best = entry

    def check_bar(self, minute, o, h, l, c):
        """Walk one 1-minute bar (assumed path: open, the adverse extreme, the favourable extreme, close).
        Returns (reason, price) when the trade ends in this bar, else None."""
        long_ = self.side == "LONG"
        # gap through a level at the open
        if long_:
            if o <= self.stop:
                return ("breakeven" if self.be_done else "stop"), o
            if o >= self.target:
                return "target", o
        else:
            if o >= self.stop:
                return ("breakeven" if self.be_done else "stop"), o
            if o <= self.target:
                return "target", o
        # adverse first (conservative)
        if long_ and l <= self.stop:
            return ("breakeven" if self.be_done else "stop"), self.stop
        if (not long_) and h >= self.stop:
            return ("breakeven" if self.be_done else "stop"), self.stop
        if long_ and h >= self.target:
            return "target", self.target
        if (not long_) and l <= self.target:
            return "target", self.target
        # breakeven after the bar (it can only act from the next bar on)
        fav = h if long_ else l
        self.best = max(self.best, fav) if long_ else min(self.best, fav)
        if self.be_at_r > 0 and not self.be_done and self.risk > 0:
            if (self.best - self.entry if long_ else self.entry - self.best) >= self.be_at_r * self.risk:
                self.stop = self.entry
                self.be_done = True
        if self.deadline is not None and minute + 1 >= self.deadline:
            return "time", c
        return None

    def check_price(self, price):
        """Live check on a single price (stop first). Returns the reason or None."""
        if self.side == "LONG":
            if price <= self.stop:
                return "breakeven" if self.be_done else "stop"
            if price >= self.target:
                return "target"
            self.best = max(self.best, price)
            fav = self.best - self.entry
        else:
            if price >= self.stop:
                return "breakeven" if self.be_done else "stop"
            if price <= self.target:
                return "target"
            self.best = min(self.best, price)
            fav = self.entry - self.best
        if self.be_at_r > 0 and not self.be_done and self.risk > 0 and fav >= self.be_at_r * self.risk:
            self.stop = self.entry
            self.be_done = True
        return None


# --------------------------------------------------------------------------- #
# option pricing (Black-Scholes; used to size, to estimate premium moves and in the offline backtest)
# --------------------------------------------------------------------------- #
def bs_price(spot, strike, t_years, vol, right, rate=0.0):
    """European option price. right 'CE' / 'PE'. Intrinsic value when t or vol is 0."""
    if t_years <= 0 or vol <= 0:
        return max(0.0, spot - strike) if right == "CE" else max(0.0, strike - spot)
    sq = vol * math.sqrt(t_years)
    d1 = (math.log(spot / strike) + (rate + 0.5 * vol * vol) * t_years) / sq
    d2 = d1 - sq
    if right == "CE":
        return spot * norm_cdf(d1) - strike * math.exp(-rate * t_years) * norm_cdf(d2)
    return strike * math.exp(-rate * t_years) * norm_cdf(-d2) - spot * norm_cdf(-d1)


def bs_delta(spot, strike, t_years, vol, right, rate=0.0):
    if t_years <= 0 or vol <= 0:
        if right == "CE":
            return 1.0 if spot > strike else 0.0
        return -1.0 if spot < strike else 0.0
    sq = vol * math.sqrt(t_years)
    d1 = (math.log(spot / strike) + (rate + 0.5 * vol * vol) * t_years) / sq
    return norm_cdf(d1) if right == "CE" else norm_cdf(d1) - 1.0


def implied_vol(price, spot, strike, t_years, right, lo=0.01, hi=3.0):
    """Bisection implied volatility, None when the price is outside the no-arbitrage range."""
    if price <= 0 or t_years <= 0:
        return None
    intrinsic = max(0.0, spot - strike) if right == "CE" else max(0.0, strike - spot)
    if price < intrinsic - 1e-9:
        return None
    if bs_price(spot, strike, t_years, hi, right) < price:
        return None
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if bs_price(spot, strike, t_years, mid, right) > price:
            hi = mid
        else:
            lo = mid
    return 0.5 * (lo + hi)


# --------------------------------------------------------------------------- #
# charges
# --------------------------------------------------------------------------- #
CHARGE_RATES = {
    # brokerage per order (Rs), plus % rates of turnover: stt/ctt on sells, stamp on buys, txn, sebi, ipft
    "NSE_OPT": {"brokerage": 20.0, "brokerage_pct": None, "stt_sell": 0.15, "stamp_buy": 0.003,
                "txn": 0.03503, "sebi": 0.0001, "ipft": 0.0005, "gst": 18.0},
    "MCX_OPT": {"brokerage": 20.0, "brokerage_pct": None, "stt_sell": 0.05, "stamp_buy": 0.003,
                "txn": 0.0418, "sebi": 0.0001, "ipft": 0.0, "gst": 18.0},
    "NSE_EQ_INTRADAY": {"brokerage": 20.0, "brokerage_pct": 0.03, "stt_sell": 0.025, "stamp_buy": 0.003,
                        "txn": 0.00297, "sebi": 0.0001, "ipft": 0.0001, "gst": 18.0},
}


class Charges:
    """Estimated broker + statutory charges of one executed order (rates in % of turnover)."""

    def __init__(self, rates):
        self.r = dict(rates)

    def order(self, side, turnover):
        if turnover <= 0:
            return 0.0
        r = self.r
        brk = r["brokerage"]
        if r.get("brokerage_pct"):
            brk = min(brk, turnover * r["brokerage_pct"] / 100.0)
        txn = turnover * r["txn"] / 100.0
        sebi = turnover * r["sebi"] / 100.0
        ipft = turnover * r.get("ipft", 0.0) / 100.0
        stt = turnover * r["stt_sell"] / 100.0 if side == "SELL" else 0.0
        stamp = turnover * r["stamp_buy"] / 100.0 if side == "BUY" else 0.0
        gst = (brk + txn + sebi + ipft) * r["gst"] / 100.0
        return brk + txn + sebi + ipft + stt + stamp + gst

    def round_trip(self, buy_turnover, sell_turnover):
        return self.order("BUY", buy_turnover) + self.order("SELL", sell_turnover)


# =============================================================================
# module: rules.py
# =============================================================================
"""
rules.py - the trading decisions of the three strategies as pure functions (no network, no orders, no clock).

The live strategies, their replay mode (REPLAY_DAYS) and the offline backtest (research/final_bt.py) all call
these functions, so all three take the same decisions from the same numbers.

  index options   momentum on 5-minute order-flow candles of the index FUTURE, confirmed by the other index;
                  the option is SOLD (default) or BOUGHT, exits on the option premium.
  crude options   the same momentum setup on CRUDEOIL futures candles, CRUDEOILM option bought (or sold).
  stocks          a cross-sectional order-flow score of every stock at a checkpoint; bullish / bearish top 5;
                  one stock a side; stop in daily ATR; held to the square-off.
"""

import math

import numpy as np



def tick_round(price, tick, mode="nearest"):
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


# --------------------------------------------------------------------------- #
# momentum setup (index futures and crude futures)
# --------------------------------------------------------------------------- #
def momentum_setup(z_min, z_max, slope_min, cvd_min, or_break, delta_min, slope_candles=6, stop_mode="vwap",
                   stop_buf_atr=0.1, stop_min_atr=0.8, stop_max_atr=2.5, rr=1.0):
    """ofcore.find_setups parameters of the momentum setup alone: the session trends away from its VWAP (close
    z_min..z_max sd beyond it, the VWAP itself moved slope_min ATR in slope_candles candles, the opening range is
    broken) and the order flow is behind it (session CVD at least cvd_min of the session volume, the candle's own
    delta at least delta_min of its volume)."""
    p = dict(DEFAULT_SETUP)
    p.update({"responsive": False, "initiative": False, "momentum": True, "m_z_min": float(z_min),
              "m_z_max": float(z_max), "m_slope_candles": int(slope_candles), "m_slope_min": float(slope_min),
              "m_cvd_min": float(cvd_min), "m_or_break": bool(or_break), "m_delta_min": float(delta_min),
              "m_pullback": "none", "m_stop": stop_mode, "m_rr": float(rr), "stop_buf_atr": float(stop_buf_atr),
              "stop_min_atr": float(stop_min_atr), "stop_max_atr": float(stop_max_atr)})
    return p


def candle_flow(hist):
    """(z, cvd share) of the last candle of `hist`: its close in VWAP standard deviations and the session's
    cumulative delta as a share of the session's volume. None without a usable candle."""
    if not hist:
        return None
    k = hist[-1]
    if k.vwap is None:
        return None
    sv = sum(x.v for x in hist if x.day == k.day)
    z = (k.c - k.vwap) / k.sd if k.sd else 0.0
    return z, (k.cvd / sv if sv > 0 else 0.0)


def flow_signal(hist, p):
    """(Signal or None, reason) of the momentum setup on the last candle of `hist`."""
    sigs = find_setups(hist, p)
    if not sigs:
        return None, "no setup"
    return best_signal(sigs), ""


def confirm_ok(side, other, z_min=0.0, cvd_min=0.0):
    """The other index agrees: its close is on the same side of its VWAP and its session delta points the same
    way (at least z_min sd / cvd_min of its volume)."""
    if other is None:
        return False
    z, cv = other
    sg = 1.0 if side == "LONG" else -1.0
    return sg * z >= z_min and sg * cv >= cvd_min


def option_right(side, mode):
    """Option traded for a LONG / SHORT view: buying CE / PE, or selling PE / CE."""
    if str(mode).upper() == "SELL":
        return "PE" if side == "LONG" else "CE"
    return "CE" if side == "LONG" else "PE"


def in_windows(minute, windows):
    return any(a <= minute < b for a, b in windows)


def parse_windows(text):
    """'19:45-21:30, 12:00-12:30' -> [(1185, 1290), (720, 750)] (minutes of the day). ValueError on bad text."""
    out = []
    for part in str(text or "").replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        a, sep, b = part.partition("-")
        try:
            ha, ma = a.strip().split(":")
            hb, mb = b.strip().split(":")
            x, y = int(ha) * 60 + int(ma), int(hb) * 60 + int(mb)
        except ValueError:
            raise ValueError("bad time window %r (want HH:MM-HH:MM)" % part)
        if not sep or not (0 <= x < y <= 24 * 60):
            raise ValueError("bad time window %r (want HH:MM-HH:MM, start before end)" % part)
        out.append((x, y))
    return out


# --------------------------------------------------------------------------- #
# option premium exits
# --------------------------------------------------------------------------- #
def trade_budget(day_budget, per_trade):
    """Loss budget of one trade: the day's remaining budget, capped at per_trade rupees when that is > 0."""
    day_budget = max(0.0, float(day_budget))
    per_trade = float(per_trade or 0)
    return min(day_budget, per_trade) if per_trade > 0 else day_budget


def premium_plan(fill, short, target_pct, stop_pct, min_stop_pct, budget, units, est_charges, tick,
                 budget_label="daily budget"):
    """(stop, target, note) of an option position entered at `fill`, or (None, None, reason) when the remaining
    daily loss budget only allows a stop tighter than min_stop_pct of the premium.

    Long (bought) option: stop below the fill, target above. Short (sold) option: stop above, target below.
    The stop distance is stop_pct of the premium, cut to what the budget allows:
    (budget - estimated round-trip charges) / units."""
    dist = fill * stop_pct
    note = "%.0f%% of premium" % (100.0 * stop_pct)
    if budget is not None and units > 0:
        room = (float(budget) - float(est_charges)) / float(units)
        if room < dist:
            dist, note = room, "%s Rs %.0f" % (budget_label, budget)
    if dist <= 0 or dist < fill * min_stop_pct - 1e-9:
        return None, None, ("stop %.2f (%.1f%% of premium) would be tighter than %.0f%% (budget Rs %.0f)"
                            % (max(dist, 0.0), 100.0 * max(dist, 0.0) / fill if fill else 0.0,
                               100.0 * min_stop_pct, budget or 0.0))
    if short:
        stop = tick_round(fill + dist, tick, "down")
        target = tick_round(fill * (1.0 - target_pct), tick, "nearest")
    else:
        stop = tick_round(fill - dist, tick, "up")
        target = tick_round(fill * (1.0 + target_pct), tick, "nearest")
    if stop <= tick or (not short and stop >= fill) or (short and stop <= fill):
        return None, None, "stop price invalid (%.2f)" % stop
    return stop, max(tick, target), "stop %.2f (%s), target %.2f" % (stop, note, target)


def premium_bar_exit(o, h, l, short, stop, target):
    """('stop' | 'target', price) when a 1-minute option bar ends the trade, else None. A gap through a level at
    the open fills at the open; inside the bar the stop is checked before the target (conservative)."""
    if short:
        if o >= stop:
            return "stop", o
        if o <= target:
            return "target", o
        if h >= stop:
            return "stop", stop
        if l <= target:
            return "target", target
    else:
        if o <= stop:
            return "stop", o
        if o >= target:
            return "target", o
        if l <= stop:
            return "stop", stop
        if h >= target:
            return "target", target
    return None


def slip_price(price, pct, floor, against_buy):
    """Price after slippage: higher for a buy, lower for a sell."""
    s = max(float(floor), float(price) * float(pct))
    return price + s if against_buy else max(0.05, price - s)


# --------------------------------------------------------------------------- #
# stocks: cross-sectional order-flow score
# --------------------------------------------------------------------------- #
STOCK_FEATS = ["ret_pc", "rs_pc", "ret_open", "z_vwap", "vwap_atr", "cvd_share", "cvd30", "rvol", "or_pos",
               "rng_pos", "slope30", "turnover", "atr_pct", "close"]


def bvc_delta(o, c, v, sigma):
    """Bulk-volume-classified delta of 1-minute bars (numpy arrays of one session): buy share N(dP / sigma)."""
    dc = np.diff(np.concatenate([[o[0]], c]))
    if sigma and sigma > 0:
        erf = np.vectorize(math.erf)
        return v * (2.0 * (0.5 * (1.0 + erf(dc / (sigma * math.sqrt(2.0))))) - 1.0)
    return np.zeros_like(v)


def stock_features(minute, o, h, l, c, v, cp, prev_close, atr, sigma, nifty_ret=float("nan"), cum_hist=None,
                   session_start=555, or_minutes=15):
    """The features of one stock at checkpoint `cp` (minute of the day the checkpoint bar ENDS, e.g. 690 = 11:30:
    bars up to the one ending at 11:30) from its session's 1-minute bars (numpy arrays, minute = bar start).
    None when the data is not sufficient. cum_hist: cumulative volumes at this checkpoint on earlier days."""
    if prev_close is None or atr is None or not sigma or len(c) == 0:
        return None
    ends = minute + 1
    idx = int(np.searchsorted(ends, cp, side="right")) - 1
    if idx < 0:
        return None
    delta = bvc_delta(o, c, v, sigma)
    tp = (h + l + c) / 3.0
    cv = np.cumsum(v)
    cpv = np.cumsum(tp * v)
    cp2v = np.cumsum(tp * tp * v)
    vw = cpv[idx] / cv[idx] if cv[idx] > 0 else tp[idx]
    var = max(0.0, cp2v[idx] / cv[idx] - vw * vw) if cv[idx] > 0 else 0.0
    sd = math.sqrt(var)
    cdel = np.cumsum(delta)
    orm = ends <= session_start + or_minutes
    orh, orl = (h[orm].max(), l[orm].min()) if orm.any() else (h[0], l[0])
    j30 = int(np.searchsorted(ends, cp - 30, side="right")) - 1
    vw30 = (cpv[j30] / cv[j30] if cv[j30] > 0 else tp[j30]) if j30 >= 0 else (tp[0])
    cl = float(c[idx])
    hist = [x for x in (cum_hist or [])[-10:] if x]
    rvol = float(cv[idx] / np.mean(hist)) if len(hist) >= 3 else float("nan")
    vol30 = cv[idx] - (cv[j30] if j30 >= 0 else 0.0)
    hh, ll = float(h[:idx + 1].max()), float(l[:idx + 1].min())
    ret_pc = cl / prev_close - 1.0
    return {"ret_pc": ret_pc, "rs_pc": ret_pc - nifty_ret if math.isfinite(nifty_ret) else float("nan"),
            "ret_open": cl / float(o[0]) - 1.0, "z_vwap": (cl - vw) / sd if sd > 0 else 0.0,
            "vwap_atr": (cl - vw) / atr, "cvd_share": float(cdel[idx] / cv[idx]) if cv[idx] > 0 else 0.0,
            "cvd30": float((cdel[idx] - (cdel[j30] if j30 >= 0 else 0.0)) / vol30) if vol30 > 0 else 0.0,
            "rvol": rvol, "or_pos": 1.0 if cl > orh else (-1.0 if cl < orl else 0.0),
            "rng_pos": (cl - ll) / (hh - ll) if hh > ll else 0.5, "slope30": (vw - vw30) / atr,
            "turnover": float(cpv[idx]), "atr_pct": atr / cl, "close": cl, "vwap": vw,
            "cum_vol": float(cv[idx])}


def zscores(values):
    a = np.asarray(values, dtype=float)
    ok = ~np.isnan(a)
    out = np.full(a.shape, np.nan)
    if ok.sum() > 5:
        m, s = a[ok].mean(), a[ok].std()
        out[ok] = (a[ok] - m) / s if s > 0 else 0.0
    return out


def stock_candidates(rows, components, top=5, min_turnover=2e8, align=True, min_vwap_atr=0.0, max_vwap_atr=9.0,
                     min_rvol=0.0):
    """rows: list of feature dicts (None = no data). Returns (bull, bear, score): lists of (score, row index),
    best first, at most `top` each, and the composite score of every row (the average cross-sectional z-score of
    `components`). Bullish: score > 0, and with `align` price above VWAP, CVD > 0 and up since the open."""
    n = len(rows)
    nan = float("nan")
    zs = [zscores([r[c] if r is not None else nan for r in rows]) for c in components]
    with np.errstate(all="ignore"):
        stack = np.vstack(zs)
        cnt = (~np.isnan(stack)).sum(axis=0)
        comp = np.where(cnt > 0, np.nansum(stack, axis=0) / np.maximum(cnt, 1), np.nan)
    bull, bear = [], []
    for i in range(n):
        r = rows[i]
        if r is None or np.isnan(comp[i]) or r["turnover"] < min_turnover:
            continue
        if min_rvol and not (r["rvol"] >= min_rvol):
            continue
        va, cv, ro = r["vwap_atr"], r["cvd_share"], r["ret_open"]
        if comp[i] > 0 and (not align or (va > 0 and cv > 0 and ro > 0)) and min_vwap_atr <= va <= max_vwap_atr:
            bull.append((float(comp[i]), i))
        if comp[i] < 0 and (not align or (va < 0 and cv < 0 and ro < 0)) and min_vwap_atr <= -va <= max_vwap_atr:
            bear.append((float(-comp[i]), i))
    bull.sort(reverse=True)
    bear.sort(reverse=True)
    return bull[:top], bear[:top], comp


def stock_pick_order(rows, lst, rule="score"):
    """Row indices of a top-5 list in the order they are tried: best score first (default), strongest session
    delta (cvd), highest relative volume (rvol) or least stretched from VWAP (least_extended)."""
    if rule == "score":
        return [i for _, i in lst]
    if rule == "cvd":
        return [i for _, i in sorted(lst, key=lambda x: -abs(rows[x[1]]["cvd_share"]))]
    if rule == "rvol":
        return [i for _, i in sorted(lst, key=lambda x: -float(np.nan_to_num(rows[x[1]]["rvol"])))]
    if rule == "least_extended":
        return [i for _, i in sorted(lst, key=lambda x: abs(rows[x[1]]["vwap_atr"]))]
    raise ValueError("PICK_RULE must be score, cvd, rvol or least_extended (got %r)" % rule)


def stock_pick(rows, lst, rule="score"):
    """Row index of the one stock traded from a top-5 list (see stock_pick_order), None for an empty list."""
    order = stock_pick_order(rows, lst, rule)
    return order[0] if order else None


def market_side(rows, mode="breadth"):
    """(side the market allows, breadth): with mode "breadth" the median move since the open of every stock with
    data decides - up: only LONG, down: only SHORT; "off" allows both (None)."""
    vals = [r["ret_open"] for r in rows if r is not None and math.isfinite(r["ret_open"])]
    br = float(np.median(vals)) if vals else float("nan")
    if mode == "off":
        return None, br
    if mode != "breadth":
        raise ValueError("MARKET_FILTER must be breadth or off (got %r)" % mode)
    if not math.isfinite(br) or br == 0:
        return "NONE", br
    return ("LONG" if br > 0 else "SHORT"), br


def stock_size(entry, side, atr, stop_atr, risk, cap, tick=0.05):
    """(qty, stop) of a stock trade: the stop stop_atr x daily ATR from the entry, quantity = risk / stop
    distance capped by the exposure cap. qty 0 when not even one share fits."""
    stop_d = stop_atr * atr
    if not (stop_d > 0 and entry > 0):
        return 0, None
    qty = int(min(risk / stop_d, cap / entry))
    if side == "LONG":
        stop = tick_round(entry - stop_d, tick, "up")
    else:
        stop = tick_round(entry + stop_d, tick, "down")
    return max(0, qty), stop


def price_bar_exit(o, h, l, side, stop, target=None):
    """('stop' | 'target', price) when a 1-minute bar of the traded stock ends the trade, else None."""
    if side == "LONG":
        if o <= stop:
            return "stop", o
        if l <= stop:
            return "stop", stop
        if target is not None and h >= target:
            return "target", max(o, target)
    else:
        if o >= stop:
            return "stop", o
        if h >= stop:
            return "stop", stop
        if target is not None and l <= target:
            return "target", min(o, target)
    return None


class StockState:
    """What a stock's features need from earlier sessions, built session by session exactly like the backtest
    panel: previous close, daily ATR(14) of the TRUE ranges of full sessions (>= min_bars 1-minute bars, at least
    5 of them), sigma of the 1-minute close changes of the last 375 minutes of earlier full sessions (at least
    100) and the cumulative volume at the checkpoint of earlier full sessions (relative volume)."""

    def __init__(self, cp, min_bars=300):
        self.cp = int(cp)
        self.min_bars = int(min_bars)
        self.prev_close = None
        self.trs = []
        self.diffs = []
        self.cum_hist = []
        self.sessions = 0

    def atr(self):
        return float(np.mean(self.trs[-14:])) if len(self.trs) >= 5 else None

    def sigma(self):
        return float(np.std(self.diffs[-375:])) if len(self.diffs) >= 100 else None

    def add_day(self, minute, o, h, l, c, v):
        """A finished session (numpy arrays of its 1-minute bars, minute = bar start)."""
        if len(c) == 0:
            return
        if len(c) < self.min_bars:
            self.prev_close = float(c[-1])
            return
        idx = int(np.searchsorted(minute + 1, self.cp, side="right")) - 1
        cv = np.cumsum(v)
        self.cum_hist.append(float(cv[idx]) if idx >= 0 else None)
        hi, lo, pc = float(h.max()), float(l.min()), self.prev_close
        self.trs.append(max(hi, pc if pc is not None else hi) - min(lo, pc if pc is not None else lo))
        self.diffs.extend(np.diff(c).tolist())
        self.diffs = self.diffs[-400:]
        self.prev_close = float(c[-1])
        self.sessions += 1

    def features(self, minute, o, h, l, c, v, nifty_ret=float("nan"), session_start=555, or_minutes=15):
        """Features at the checkpoint from the current session's bars (only bars that end by the checkpoint are
        used)."""
        return stock_features(minute, o, h, l, c, v, self.cp, self.prev_close, self.atr(), self.sigma(), nifty_ret,
                              self.cum_hist, session_start, or_minutes)


def day_groups(bars, s0, s1):
    """fetch_bars output -> [(day, minute, o, h, l, c, v)] per session (numpy arrays, bars s0 <= minute < s1)."""
    out = []
    cur, rows = None, []

    def flush():
        if rows:
            a = np.array(rows, dtype=float)
            out.append((cur, a[:, 0].astype(int), a[:, 1], a[:, 2], a[:, 3], a[:, 4], a[:, 5]))
    for b in bars:
        if b[1] < s0 or b[1] >= s1:
            continue
        if b[0] != cur:
            flush()
            cur, rows = b[0], []
        rows.append((b[1], b[2], b[3], b[4], b[5], b[6]))
    flush()
    return out


def stock_trade(minute, o, h, l, c, cp, side, atr, stop_atr, risk, cap, slip, squareoff, charges, target_r=0.0,
                tick=0.05):
    """Backtest of one stock trade on its session's 1-minute bars: entry at the open of the first bar starting at
    or after the checkpoint (+ slippage), exchange stop stop_atr x ATR away, optional target in R, exit at the
    open of the square-off bar (or the last close). dict or None."""
    j0 = int(np.searchsorted(minute, cp, side="left"))
    if j0 >= len(minute) or minute[j0] > cp + 2:
        return None
    sg = 1 if side == "LONG" else -1
    e = float(o[j0]) * (1 + sg * slip)
    qty, stop = stock_size(e, side, atr, stop_atr, risk, cap, tick)
    if qty < 1:
        return None
    stop_d = abs(e - stop)
    target = e + sg * target_r * stop_d if target_r else None
    reason, x, xm = None, None, None
    for j in range(j0, len(minute)):
        if minute[j] >= squareoff:
            reason, x, xm = "square-off", float(o[j]), int(minute[j])
            break
        hit = price_bar_exit(float(o[j]), float(h[j]), float(l[j]), side, stop, target)
        if hit is not None:
            reason, x, xm = hit[0], float(hit[1]), int(minute[j])
            break
    if reason is None:
        reason, x, xm = "last close", float(c[-1]), int(minute[-1])
    x = x * (1 - sg * slip)
    buy_v, sell_v = (e * qty, x * qty) if side == "LONG" else (x * qty, e * qty)
    ch = charges.round_trip(buy_v, sell_v)
    gross = sg * (x - e) * qty
    return {"side": side, "entry_min": int(minute[j0]), "entry": e, "qty": qty, "stop": stop, "exit_min": xm,
            "exit": x, "reason": reason, "gross": gross, "charges": ch, "net": gross - ch,
            "r": sg * (x - e) / stop_d if stop_d > 0 else 0.0}


# --------------------------------------------------------------------------- #
# summaries (replay logs)
# --------------------------------------------------------------------------- #
def summarize(trades):
    """dict of trade statistics of a list of dicts with 'net' (Rs) and 'day'."""
    n = len(trades)
    if not n:
        return {"trades": 0}
    x = np.array([t["net"] for t in trades], dtype=float)
    w, lo = x[x > 0], x[x <= 0]
    by_day = {}
    for t in trades:
        by_day[t["day"]] = by_day.get(t["day"], 0.0) + t["net"]
    eq = np.cumsum(x)
    peak = np.maximum.accumulate(np.concatenate([[0.0], eq]))[1:]
    return {"trades": n, "win_pct": 100.0 * len(w) / n, "avg_win": float(w.mean()) if len(w) else 0.0,
            "avg_loss": float(lo.mean()) if len(lo) else 0.0,
            "pf": float(w.sum() / -lo.sum()) if lo.sum() < 0 else float("inf"), "net": float(x.sum()),
            "per_trade": float(x.mean()), "se": float(x.std(ddof=1) / math.sqrt(n)) if n > 1 else float("nan"),
            "max_dd": float(np.max(peak - eq)), "days": len(by_day),
            "win_days_pct": 100.0 * sum(1 for v in by_day.values() if v > 0) / len(by_day)}


def summary_line(s):
    if not s.get("trades"):
        return "no trades"
    return ("%d trades | win %.1f%% | avg win %+.0f / avg loss %+.0f | PF %.2f | net Rs %+.0f (%+.1f a trade, "
            "SE %.1f) | max drawdown Rs %.0f | %d days, %.0f%% of them up"
            % (s["trades"], s["win_pct"], s["avg_win"], s["avg_loss"], s["pf"], s["net"], s["per_trade"],
               s["se"], s["max_dd"], s["days"], s["win_days_pct"]))


# =============================================================================
# module: broker.py
# =============================================================================
"""
broker.py - rate-limited, retrying wrapper around the official `dhanhq` SDK (2.3.x).

* Every REST call goes through the SDK. Its HTTP parser is wrapped so failures keep their HTTP status and
  error body.
* Per-category token buckets keep the strategy under Dhan's limits (orders 10/s, data 5/s, quotes 1/s,
  option chain 1 per 3 s, other 20/s), well below them by default because up to five strategies share one
  account's limits.
* Idempotent calls (reads, cancel, modify) retry with backoff on rate-limit and transient errors. Order
  placement is never blindly retried: after an unclear failure the caller looks the order up by its
  correlation id first.
"""

import logging
import random
import threading
import time

blog = logging.getLogger("ofs.broker")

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


class ApiResult:
    __slots__ = ("ok", "data", "err_no", "message", "http_status", "kind")

    def __init__(self, ok, data=None, err_no="", message="", http_status=0, kind=""):
        self.ok, self.data, self.err_no, self.message = ok, data, err_no, message
        self.http_status, self.kind = http_status, kind   # kind: auth|rate|transient|not_subscribed|input|...

    def short(self):
        if self.ok:
            return "ok"
        return "%s %s %s (http %s)" % (self.kind, self.err_no, (self.message or "")[:160], self.http_status)


def _first(x):
    if isinstance(x, list):
        return x[0] if x else None
    return x


def _as_list(x):
    if isinstance(x, list):
        return x
    if isinstance(x, dict) and x:
        return [x]
    return []


class Broker:
    def __init__(self, dhan, cfg, now=time.time):
        self.dhan = dhan
        self.cfg = cfg
        self.now = now                  # the strategy's clock (epoch seconds)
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
        self.auth_failed = False        # Dhan refused the token at least once in this run
        self.auth_streak = 0            # refusals in a row, no call succeeding in between
        self.auth_streak_since = 0.0    # when the current run of refusals started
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
        """Pull (error number, message) out of the various Dhan error shapes."""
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
                err_no, msg = self._error_fields(data)
                return self._classify(err_no, msg or str(data)[:300], hs)
            return ApiResult(True, data, http_status=hs)
        err_no, msg = self._error_fields(resp.get("raw"))
        if not err_no:
            err_no, msg2 = self._error_fields({"remarks": resp.get("remarks")})
            msg = msg or msg2
        if not msg:
            msg = str(resp.get("remarks") or resp.get("raw") or "")[:300]
        return self._classify(err_no, msg, hs)

    def _classify(self, err_no, msg, hs):
        err_no = (err_no or "").strip()
        if err_no in AUTH_CODES or hs in (401, 403):
            kind = "auth"
        elif err_no in RATE_CODES or hs == 429:
            kind = "rate"
        elif err_no in NOT_SUBSCRIBED_CODES:
            kind = "not_subscribed"
        elif err_no in TRANSIENT_CODES or hs >= 500 or hs == 0:
            kind = "transient"          # hs == 0: network error / timeout inside the SDK
        elif err_no == "DH-905":
            kind = "input"
        elif err_no == "DH-906":
            kind = "order"
        elif err_no == "DH-907":
            kind = "data"
        else:
            kind = "unknown"
        return ApiResult(False, None, err_no, msg, hs, kind)

    def call(self, category, fn, *args, idempotent=True, retries=3, **kwargs):
        attempt = 0
        while True:
            self.lim[category].acquire()
            self.calls[category] += 1
            try:
                resp = fn(*args, **kwargs)
            except Exception as e:  # the SDK raises on local validation errors
                resp = {"status": "failure", "remarks": "%s: %s" % (type(e).__name__, e), "data": "",
                        "http_status": -1}
            res = self._to_result(resp)
            if res.ok:
                self.auth_streak = 0
                return res
            if res.kind == "auth":
                self.auth_failed = True
                self.auth_streak += 1
                if self.auth_streak == 1:       # once per run of refusals, not once per call
                    self.auth_streak_since = self.now()
                    blog.critical("AUTH error from Dhan (%s). Token expired/invalid? New orders impossible.",
                                  res.short())
                else:
                    blog.debug("AUTH error again (%d in a row): %s", self.auth_streak, res.short())
                return res
            if res.kind == "not_subscribed":
                self.not_subscribed = True
            if res.http_status == -1:
                res.kind = "input"
                return res
            retryable = res.kind == "rate" or (idempotent and res.kind == "transient")
            if not retryable or attempt >= retries:
                return res
            delay = (1.0 if res.kind == "rate" else 0.4) * (2 ** attempt) + random.uniform(0, 0.3)
            blog.warning("API retry %d in %.1fs: %s", attempt + 1, delay, res.short())
            time.sleep(delay)
            attempt += 1

    # ------------------------------------------------------------- accounts
    def fund_limits(self):
        return self.call("other", self.dhan.get_fund_limits)

    def positions(self):
        r = self.call("other", self.dhan.get_positions)
        if r.ok:
            r.data = _as_list(r.data)
        return r

    def order_list(self):
        r = self.call("other", self.dhan.get_order_list)
        if r.ok:
            r.data = _as_list(r.data)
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

    def kill_switch_status(self):
        return self.call("other", self.dhan.status_kill_switch, retries=1)

    # ---------------------------------------------------------------- orders
    def place_order(self, **kw):
        return self.call("order", self.dhan.place_order, idempotent=False, **kw)

    def modify_order(self, order_id, order_type, quantity, price, trigger_price, validity="DAY", leg_name="NA"):
        return self.call("order", self.dhan.modify_order, str(order_id), order_type, leg_name, int(quantity),
                         float(price), float(trigger_price), 0, validity, retries=2)

    def cancel_order(self, order_id):
        return self.call("order", self.dhan.cancel_order, str(order_id), retries=2)

    # ------------------------------------------------------------ market data
    def intraday(self, security_id, segment, instrument, from_date, to_date, interval=1, oi=False):
        return self.call("data", self.dhan.intraday_minute_data, str(security_id), segment, instrument,
                         from_date, to_date, interval=int(interval), oi=bool(oi))

    def daily(self, security_id, segment, instrument, from_date, to_date):
        return self.call("data", self.dhan.historical_daily_data, str(security_id), segment, instrument,
                         from_date, to_date)

    def rolling_option(self, under_id, segment, instrument, expiry_flag, expiry_code, strike, option_type,
                       from_date, to_date, interval=1):
        """Expired options data (/charts/rollingoption): 1-minute bars of the option `strike` ("ATM", "ATM+1",
        ...) of the underlying's `expiry_code` WEEK / MONTH expiry; option_type CALL / PUT."""
        try:
            fn = self.dhan.expired_options_data
        except AttributeError:
            return ApiResult(False, kind="input", message="this dhanhq version has no expired_options_data")
        return self.call("data", fn, str(under_id), segment, instrument, expiry_flag, int(expiry_code), strike,
                         option_type, ["open", "high", "low", "close", "iv", "spot", "strike", "volume"],
                         from_date, to_date, interval=int(interval))

    def expiry_list(self, under_id, under_segment):
        return self.call("chain", self.dhan.expiry_list, int(under_id), under_segment)

    def option_chain(self, under_id, under_segment, expiry):
        return self.call("chain", self.dhan.option_chain, int(under_id), under_segment, expiry)

    def quote(self, segment, ids, retries=3):
        """Full market quote of up to 1000 instruments of one segment: {security_id(str): quote_dict}."""
        r = self.call("quote", self.dhan.quote_data, {segment: [int(i) for i in ids]}, retries=retries)
        if r.ok:
            seg = (r.data or {}).get(segment, {}) if isinstance(r.data, dict) else {}
            r.data = {str(k): v for k, v in seg.items()}
        return r


# =============================================================================
# module: data.py
# =============================================================================
"""
data.py - clock, sessions, the instrument master, history parsing and option-expiry helpers.

Nothing here writes to disk: Dhan Cloud blocks file access, so the instrument master is downloaded into
memory (the SDK's fetch_security_list() would write a CSV file).
"""

import io
import logging
import math
import time
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import requests

dlog = logging.getLogger("ofs.data")

IST = timezone(timedelta(hours=5, minutes=30))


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


def minute_of(dt):
    return dt.hour * 60 + dt.minute


def day_int(d):
    return d.year * 10000 + d.month * 100 + d.day


def int_day(n):
    return date(n // 10000, (n // 100) % 100, n % 100)


def mhhmm(minute):
    return "%02d:%02d" % (int(minute) // 60, int(minute) % 60)


def to_minute(text):
    h, m = str(text).strip().split(":")[:2]
    return int(h) * 60 + int(m)


# --------------------------------------------------------------------------- #
# trading calendar
# --------------------------------------------------------------------------- #
class Calendar:
    def __init__(self, holidays):
        self.holidays = set()
        for h in holidays or []:
            try:
                self.holidays.add(date.fromisoformat(str(h)))
            except ValueError:
                dlog.warning("Ignoring bad holiday date %r", h)

    def is_trading_day(self, d):
        return d.weekday() < 5 and d not in self.holidays

    def next_trading_day(self, d):
        d = d + timedelta(days=1)
        while not self.is_trading_day(d):
            d += timedelta(days=1)
        return d

    def prev_trading_day(self, d):
        d = d - timedelta(days=1)
        while not self.is_trading_day(d):
            d -= timedelta(days=1)
        return d

    def trading_days_between(self, d0, d1):
        """Trading days after d0 up to and including d1."""
        n, d = 0, d0 + timedelta(days=1)
        while d <= d1:
            if self.is_trading_day(d):
                n += 1
            d += timedelta(days=1)
        return n


def us_dst(d):
    """True when US daylight saving time is in force on date d (second Sunday of March to the first Sunday of
    November): MCX then closes at 23:30 and the US EIA report is out at 20:00 IST (else 23:55 and 21:00)."""
    def nth_sunday(y, m, n):
        x = date(y, m, 1)
        x += timedelta(days=(6 - x.weekday()) % 7)
        return x + timedelta(days=7 * (n - 1))
    return nth_sunday(d.year, 3, 2) <= d < nth_sunday(d.year, 11, 1)


# --------------------------------------------------------------------------- #
# instrument master
# --------------------------------------------------------------------------- #
MASTER_COLS = ["EXCH_ID", "SEGMENT", "SECURITY_ID", "INSTRUMENT", "UNDERLYING_SECURITY_ID", "UNDERLYING_SYMBOL",
               "SYMBOL_NAME", "DISPLAY_NAME", "LOT_SIZE", "SM_EXPIRY_DATE", "STRIKE_PRICE", "OPTION_TYPE",
               "TICK_SIZE", "SERIES"]
SEGMENTS = {("NSE", "I"): "IDX_I", ("NSE", "D"): "NSE_FNO", ("NSE", "E"): "NSE_EQ", ("MCX", "M"): "MCX_COMM",
            ("MCX", "D"): "MCX_COMM", ("MCX", "C"): "MCX_COMM"}


class Contract:
    __slots__ = ("security_id", "segment", "instrument", "symbol", "display", "underlying", "lot_size",
                 "tick_size", "expiry", "strike", "option_type", "series")

    def __init__(self, security_id, segment, instrument, symbol, display="", underlying="", lot_size=1,
                 tick_size=0.05, expiry=None, strike=0.0, option_type="", series=""):
        self.security_id, self.segment, self.instrument = str(security_id), segment, instrument
        self.symbol, self.display, self.underlying = symbol, display, underlying
        self.lot_size, self.tick_size, self.expiry = int(lot_size or 1), float(tick_size or 0.05), expiry
        self.strike, self.option_type, self.series = float(strike or 0.0), option_type, series

    def label(self):
        return self.display or self.symbol

    def __repr__(self):
        return "Contract(%s %s %s)" % (self.label(), self.segment, self.security_id)


def normalise_tick(raw):
    """Dhan's master gives F&O / equity / MCX tick sizes in paise (5.0 = Rs 0.05) and index ticks in rupees."""
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return 0.05
    if v <= 0:
        return 0.05
    return v / 100.0 if v >= 1.0 else v


def download_master(url, keep, timeout=120, tries=3):
    """Download the detailed instrument master into memory; keep(df) -> boolean mask of the rows to keep."""
    last = None
    for i in range(tries):
        try:
            r = requests.get(url, timeout=timeout)
            r.raise_for_status()
            df = pd.read_csv(io.BytesIO(r.content), usecols=lambda c: c in MASTER_COLS, dtype=str,
                             low_memory=False)
            del r
            for c in MASTER_COLS:
                if c not in df.columns:
                    df[c] = ""
            df = df.fillna("")
            return df[keep(df)].reset_index(drop=True)
        except (requests.RequestException, ValueError) as e:
            last = e
            dlog.warning("Instrument master download failed (%d/%d): %s", i + 1, tries, type(e).__name__)
            time.sleep(5 * (i + 1))
    raise IOError("instrument master unavailable: %s" % last)


class InstrumentMaster:
    def __init__(self, df):
        self.df = df.copy()
        self.df["_expiry"] = pd.to_datetime(self.df["SM_EXPIRY_DATE"].astype(str).str.slice(0, 10),
                                            format="%Y-%m-%d", errors="coerce").dt.date
        self.df["_strike"] = pd.to_numeric(self.df["STRIKE_PRICE"], errors="coerce")
        self.by_id = {}
        for i in range(len(self.df)):
            row = self.df.iloc[i]
            self.by_id[(str(row["SECURITY_ID"]), str(row["EXCH_ID"]))] = row

    def contract(self, row):
        seg = SEGMENTS.get((str(row["EXCH_ID"]), str(row["SEGMENT"])), "")
        if not seg:
            seg = "MCX_COMM" if str(row["EXCH_ID"]) == "MCX" else "NSE_FNO"
        exp = row["_expiry"]
        exp = exp if isinstance(exp, date) and exp.year > 1900 else None
        strike = float(row["_strike"]) if not pd.isna(row["_strike"]) else 0.0
        try:
            lot = int(float(row["LOT_SIZE"]))
        except (TypeError, ValueError):
            lot = 1
        name = str(row["SYMBOL_NAME"])
        if seg == "NSE_EQ":
            # Dhan's detailed master keeps a stock's trading symbol (RELIANCE) in UNDERLYING_SYMBOL and its
            # company name (RELIANCE INDUSTRIES LTD) in SYMBOL_NAME
            name = str(row["UNDERLYING_SYMBOL"]) or name
            und = name
        else:
            und = str(row["UNDERLYING_SYMBOL"]) if seg != "IDX_I" else name
        opt = str(row["OPTION_TYPE"]) if str(row["OPTION_TYPE"]) in ("CE", "PE") else ""
        return Contract(str(row["SECURITY_ID"]), seg, str(row["INSTRUMENT"]), name,
                        str(row["DISPLAY_NAME"]), und or str(row["SYMBOL_NAME"]), lot,
                        normalise_tick(row["TICK_SIZE"]), exp, strike, opt, str(row["SERIES"]))

    def rows(self, exch=None, instrument=None, underlying=None, symbol=None, segment=None):
        d = self.df
        if exch is not None:
            d = d[d["EXCH_ID"] == exch]
        if segment is not None:
            d = d[d["SEGMENT"] == segment]
        if instrument is not None:
            d = d[d["INSTRUMENT"].isin(instrument if isinstance(instrument, (list, tuple, set)) else [instrument])]
        if underlying is not None:
            d = d[d["UNDERLYING_SYMBOL"] == underlying]
        if symbol is not None:
            d = d[d["SYMBOL_NAME"] == symbol]
        return d

    def index(self, symbol):
        rows = self.rows("NSE", segment="I", symbol=symbol)
        if rows.empty:
            raise LookupError("index %s not found in the instrument master" % symbol)
        return self.contract(rows.iloc[0])

    def future(self, underlying, today, exch="NSE", instrument="FUTIDX", roll_on_expiry_day=True, min_days=0):
        """Nearest future of `underlying` expiring after today (or on/after it), at least min_days away."""
        rows = self.rows(exch, instrument, underlying)
        rows = rows[rows["_expiry"].notna()]
        rows = rows[rows["_expiry"] > today] if roll_on_expiry_day else rows[rows["_expiry"] >= today]
        if min_days:
            rows = rows[[(e - today).days >= min_days for e in rows["_expiry"]]]
        if rows.empty:
            raise LookupError("no live %s %s future" % (exch, underlying))
        return self.contract(rows.sort_values("_expiry").iloc[0])

    def by_security(self, security_id, exch="NSE"):
        row = self.by_id.get((str(security_id), exch))
        return None if row is None else self.contract(row)

    def option_expiries(self, underlying, exch="NSE", instrument="OPTIDX"):
        rows = self.rows(exch, instrument, underlying)
        return sorted({d for d in rows["_expiry"] if isinstance(d, date) and d.year > 1900})

    def option_strikes(self, underlying, expiry, option_type, exch="NSE", instrument="OPTIDX"):
        rows = self.rows(exch, instrument, underlying)
        rows = rows[(rows["_expiry"] == expiry) & (rows["OPTION_TYPE"] == option_type)]
        return sorted({float(s) for s in rows["_strike"] if not pd.isna(s)})

    def option(self, underlying, expiry, strike, option_type, exch="NSE", instrument="OPTIDX"):
        rows = self.rows(exch, instrument, underlying)
        rows = rows[(rows["_expiry"] == expiry) & (rows["OPTION_TYPE"] == option_type)
                    & ((rows["_strike"] - float(strike)).abs() < 1e-6)]
        return None if rows.empty else self.contract(rows.iloc[0])

    def equity(self, symbol):
        """NSE stock by trading symbol. Dhan's detailed master has it in UNDERLYING_SYMBOL (SYMBOL_NAME holds the
        company name); SYMBOL_NAME is tried too, for masters that put the symbol there."""
        rows = self.rows("NSE", "EQUITY", underlying=symbol)
        if rows.empty:
            rows = self.rows("NSE", "EQUITY", symbol=symbol)
        if "SERIES" in rows and (rows["SERIES"] == "EQ").any():
            rows = rows[rows["SERIES"] == "EQ"]
        return None if rows.empty else self.contract(rows.iloc[0])

    def fno_stocks(self):
        """Symbols of NSE stocks with listed stock futures (the F&O list)."""
        return sorted(set(self.rows("NSE", "FUTSTK")["UNDERLYING_SYMBOL"]) - {""})


def atm_strike(price, strikes):
    """Listed strike nearest to price (ties: the lower)."""
    if not strikes:
        return None
    return min(strikes, key=lambda s: (abs(s - price), s))


def strike_step(strikes):
    """The usual gap between listed strikes (the most common one; ties: the smaller)."""
    s = sorted(set(float(x) for x in strikes))
    count = {}
    for a, b in zip(s, s[1:]):
        g = round(b - a, 2)
        if g > 0:
            count[g] = count.get(g, 0) + 1
    return float(max(count, key=lambda g: (count[g], -g))) if count else 0.0


def choose_expiry(expiries, today, min_days=1):
    """Nearest expiry at least `min_days` (>= 1) calendar days away: on an expiry's own day, the next one."""
    for d in sorted(expiries or []):
        if (d - today).days >= max(1, int(min_days)):
            return d
    return None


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


# --------------------------------------------------------------------------- #
# history
# --------------------------------------------------------------------------- #
_note = {"shift": False}


def epoch_shift(starts, lo_min=9 * 60, hi_min=23 * 60 + 59):
    """0 if the API's timestamps are true UTC epochs, 19800 if they are IST wall-clock epochs (decided from the
    data: real bars fall inside market hours, IST)."""
    a = np.asarray(starts, dtype=np.int64)
    if a.size == 0:
        return 0
    lo, hi = lo_min * 60, hi_min * 60

    def share(x):
        tod = x % 86400
        return ((tod >= lo) & (tod < hi)).mean()
    if share(a + 19800) >= 0.9:
        return 0
    if share(a) >= 0.9:
        if not _note["shift"]:
            _note["shift"] = True
            dlog.warning("History API timestamps look IST-shifted; correcting by -19800 s")
        return 19800
    return 0


def parse_bars(payload, now_ts=None, bar_seconds=60):
    """Dhan /charts/intraday arrays -> list of bars (day_int, minute, o, h, l, c, v, oi), oldest first, closed only
    (bar start + bar_seconds <= now_ts when now_ts is given). minute = IST minute of the day the bar STARTS."""
    if not isinstance(payload, dict) or not payload.get("timestamp"):
        return []
    ts = payload["timestamp"]
    n = len(ts)

    def col(name):
        v = payload.get(name)
        return v if isinstance(v, list) and len(v) == n else [0.0] * n
    o, h, l, c, v, oi = col("open"), col("high"), col("low"), col("close"), col("volume"), col("open_interest")
    starts = np.array([int(float(t)) for t in ts], dtype=np.int64)
    starts = starts - epoch_shift(starts)
    out = {}
    for i in range(n):
        s = int(starts[i])
        if now_ts is not None and s + bar_seconds > now_ts + 0.001:
            continue
        try:
            row = (float(o[i]), float(h[i]), float(l[i]), float(c[i]), float(v[i] or 0.0), float(oi[i] or 0.0))
        except (TypeError, ValueError):
            continue
        if not all(math.isfinite(x) for x in row[:4]) or row[3] <= 0:
            continue
        dt = ist_from_epoch(s)
        out[s] = (day_int(dt.date()), minute_of(dt)) + row
    return [out[k] for k in sorted(out)]


def fetch_bars(broker, contract, from_day, to_day, now_ts=None, interval=1, oi=False, chunk_days=85):
    """1-minute (or `interval`) bars of a contract from from_day to to_day inclusive, in chunks the API accepts
    (about 90 days a call). Returns (bars, last ApiResult)."""
    bars, res = [], None
    d0 = from_day
    while d0 <= to_day:
        d1 = min(to_day, d0 + timedelta(days=chunk_days))
        r = broker.intraday(contract.security_id, contract.segment, contract.instrument, d0.isoformat(),
                            (d1 + timedelta(days=1)).isoformat(), interval=interval, oi=oi)
        res = r
        if r.ok:
            bars.extend(parse_bars(r.data, now_ts, 60 * int(interval)))
        else:
            dlog.warning("history %s %s..%s: %s", contract.label(), d0, d1, r.short())
        d0 = d1 + timedelta(days=1)
    seen, out = set(), []
    for b in bars:
        if (b[0], b[1]) not in seen:
            seen.add((b[0], b[1]))
            out.append(b)
    out.sort(key=lambda b: (b[0], b[1]))
    return out, res


def parse_rolling(payload, side):
    """One leg ("CE" / "PE") of a /charts/rollingoption answer -> dict of numpy arrays, oldest first: day, minute
    (bar start, IST), open, high, low, close, strike, iv, spot, volume. None when empty."""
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
    out = {k: col(k) for k in ("open", "high", "low", "close", "strike", "iv", "spot", "volume")}
    c = out["close"]
    ok = np.isfinite(c) & (c > 0) & np.isfinite(out["strike"])
    order = np.argsort(ts[ok], kind="stable")
    res = {"ts": ts[ok][order]}
    for k, v in out.items():
        res[k] = v[ok][order]
    if not len(res["ts"]):
        return None
    dts = [ist_from_epoch(t) for t in res["ts"]]
    res["day"] = np.array([day_int(x.date()) for x in dts], dtype=np.int64)
    res["minute"] = np.array([minute_of(x) for x in dts], dtype=np.int64)
    c = res["close"]
    res["open"] = np.where(np.isfinite(res["open"]) & (res["open"] > 0), res["open"], c)
    res["high"] = np.fmax(np.fmax(res["high"], res["open"]), c)
    res["low"] = np.fmin(np.fmin(res["low"], res["open"]), c)
    return res


def expiry_rank(expiries, day, min_days=1):
    """(expiry, rank) of the option traded on `day`: the nearest expiry at least `min_days` (>= 1) calendar days
    after it, and its rank among the expiries on or after `day` (1 = nearest; the rolling-option expiryCode)."""
    upcoming = sorted(e for e in expiries if e >= day)
    for k, e in enumerate(upcoming):
        if (e - day).days >= max(1, int(min_days)):
            return e, k + 1
    return None, 0


def past_expiries(kind, weekday, first, last, cal, monthday=None):
    """Expiry dates from `first` to `last`: every week's `weekday` (WEEK), the last `weekday` of each month
    (MONTH), or day `monthday` of each month (MONTHDAY, e.g. 17 for MCX crude options), each moved back to the
    previous trading day when it is a holiday."""
    nominal = []
    if kind == "WEEK":
        d = first - timedelta(days=(first.weekday() - weekday) % 7)
        while d <= last + timedelta(days=7):
            nominal.append(d)
            d += timedelta(days=7)
    else:
        y, m = first.year, first.month
        while date(y, m, 1) <= last + timedelta(days=31):
            nxt = date(y + (m == 12), m % 12 + 1, 1)
            if kind == "MONTHDAY":
                nominal.append(date(y, m, int(monthday)))
            else:
                d = nxt - timedelta(days=1)
                nominal.append(d - timedelta(days=(d.weekday() - weekday) % 7))
            y, m = nxt.year, nxt.month
    out = set()
    for d in nominal:
        while not cal.is_trading_day(d):
            d -= timedelta(days=1)
        if first <= d <= last + timedelta(days=40):
            out.add(d)
    return sorted(out)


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


# =============================================================================
# module: feed.py
# =============================================================================
"""
feed.py - DhanHQ v2 market feed (WebSocket) and the live per-minute order-flow state.

* MarketFeed: wss://api-feed.dhan.co (binary, little-endian). Full packets (type 8, 162 bytes: LTP, LTQ, LTT,
  ATP, volume, total buy / sell quantity, OI, 5-level depth) for everything traded or measured; Ticker
  packets (type 2) for indices.
* LiveState: latest quote per instrument and, for the instruments that need them, closed 1-minute bars
  built from the feed: OHLC, volume (from the cumulative day volume in each packet, so a short disconnect
  loses no volume: it lands in the first minute after it), and the TICK delta: every traded quantity is
  classified by the quote rule (at or above the previous best ask = buyer-initiated, at or below the
  previous best bid = seller-initiated, in between: tick rule). Option "tapes" keep the recent classified
  trades so a strategy can read who is aggressive in the option it is about to trade.

The feed runs in a daemon thread, reconnects with backoff and re-subscribes. Packets can arrive stacked in one
WebSocket message; they are split by packet size.
"""

import json
import logging
import struct
import threading
import time
from collections import deque

flog = logging.getLogger("ofs.feed")

SEG_NAME = {0: "IDX_I", 1: "NSE_EQ", 2: "NSE_FNO", 3: "NSE_CURRENCY", 4: "BSE_EQ", 5: "MCX_COMM",
            7: "BSE_CURRENCY", 8: "BSE_FNO"}
FEED_SIZES = {2: 16, 4: 50, 5: 12, 6: 16, 7: 8, 8: 162, 50: 10}
REQ_TICKER, REQ_QUOTE, REQ_FULL = 15, 17, 21
UNSUB = {REQ_TICKER: 16, REQ_QUOTE: 18, REQ_FULL: 22}
DISCONNECT_REASONS = {805: "too many connections/requests", 806: "Data APIs not subscribed",
                      807: "access token expired", 808: "authentication failed", 809: "access token invalid",
                      810: "client id invalid"}
FATAL_DISCONNECTS = {806, 807, 808, 809, 810}

_TICK = struct.Struct("<fi")
_QUOTE = struct.Struct("<fHifiiiffff")
_FULL = struct.Struct("<fHifiiiiiiffff")
_DEPTH5 = struct.Struct("<iiHHff")


def parse_market_feed(buf):
    """Split one WebSocket message of the market feed into packets."""
    out = []
    i, n = 0, len(buf)
    while i + 8 <= n:
        pkt = buf[i]
        seg = buf[i + 3]
        sid = struct.unpack_from("<i", buf, i + 4)[0]
        size = FEED_SIZES.get(pkt)
        if size is None:
            hdr_len = struct.unpack_from("<H", buf, i + 1)[0]
            size = hdr_len if 8 <= hdr_len <= n - i else 0
            if not size:
                break
        if i + size > n:
            break
        p = {"pkt": pkt, "segment": SEG_NAME.get(seg, str(seg)), "security_id": str(sid)}
        if pkt == 2:
            p["ltp"], p["ltt"] = _TICK.unpack_from(buf, i + 8)
        elif pkt == 4:
            (p["ltp"], p["ltq"], p["ltt"], p["atp"], p["volume"], p["total_sell"], p["total_buy"],
             p["day_open"], p["day_close"], p["day_high"], p["day_low"]) = _QUOTE.unpack_from(buf, i + 8)
        elif pkt == 5:
            p["oi"] = struct.unpack_from("<i", buf, i + 8)[0]
        elif pkt == 6:
            p["prev_close"], p["prev_oi"] = _TICK.unpack_from(buf, i + 8)
        elif pkt == 8:
            (p["ltp"], p["ltq"], p["ltt"], p["atp"], p["volume"], p["total_sell"], p["total_buy"], p["oi"],
             p["oi_high"], p["oi_low"], p["day_open"], p["day_close"], p["day_high"],
             p["day_low"]) = _FULL.unpack_from(buf, i + 8)
            bids, asks = [], []
            for k in range(5):
                bq, aq, bo, ao, bp, ap = _DEPTH5.unpack_from(buf, i + 62 + 20 * k)
                bids.append((bp, bq, bo))
                asks.append((ap, aq, ao))
            p["bids"], p["asks"] = bids, asks
        elif pkt == 50:
            p["reason"] = struct.unpack_from("<h", buf, i + 8)[0]
        out.append(p)
        i += size
    return out


class Inst:
    __slots__ = ("security_id", "segment", "bars", "tape", "ltp", "ltt", "atp", "volume", "oi", "bid", "ask",
                 "bid_qty", "ask_qty", "total_buy", "total_sell", "last_trade_px", "last_side", "recv_ts",
                 "packets", "minutes", "trades", "day_high", "day_low", "day_open", "prev_close", "first_ts",
                 "base_ts")

    def __init__(self, security_id, segment, bars, tape):
        self.security_id, self.segment, self.bars, self.tape = security_id, segment, bars, tape
        self.ltp = self.ltt = self.atp = self.volume = self.oi = None
        self.bid = self.ask = None
        self.bid_qty = self.ask_qty = None
        self.total_buy = self.total_sell = None
        self.last_trade_px = None
        self.last_side = 0
        self.recv_ts = 0.0
        self.packets = 0
        self.minutes = {}                     # minute start epoch -> [o, h, l, c, v, buy, sell, n]
        self.trades = deque(maxlen=4000)      # (ts, side, qty, px) for tape instruments
        self.day_high = self.day_low = self.day_open = self.prev_close = None
        self.first_ts = 0.0                   # first packet received
        self.base_ts = 0.0                    # first packet with a cumulative volume (volume counted from then)


class LiveState:
    """Thread-safe store fed by the WebSocket thread, read by the strategy loop."""

    def __init__(self, clock, keep_minutes=90):
        self.clock = clock
        self.keep_minutes = keep_minutes
        self.lock = threading.RLock()
        self.inst = {}
        self.session_open_ts = 0.0     # epoch of the session's first minute: a day's first cumulative volume seen
        #                                inside that minute is the opening volume and counts in it
        self.ltt_offset = None        # 0 if LTT is a true epoch, 19800 if IST-shifted; detected at run time
        self._ltt_votes = deque(maxlen=31)
        self.fatal = None
        self.connected = False
        self.down_since = None
        self.gaps = deque(maxlen=200)  # (from_ts, to_ts) of feed outages

    def register(self, security_id, segment, bars=False, tape=False):
        with self.lock:
            sid = str(security_id)
            it = self.inst.get(sid)
            if it is None:
                it = self.inst[sid] = Inst(sid, segment, bars, tape)
            else:
                it.bars = it.bars or bars
                it.tape = it.tape or tape
            return it

    def on_connected(self, connected):
        with self.lock:
            now = self.clock.ts()
            if connected and not self.connected and self.down_since is not None:
                self.gaps.append((self.down_since, now))
            if not connected and self.connected:
                self.down_since = now
            if connected:
                self.down_since = None
            self.connected = connected

    def _event_ts(self, ltt, recv):
        if ltt and ltt > 0:
            if self.ltt_offset is None:
                d = ltt - recv
                if abs(d - 19800) < 900:
                    self._ltt_votes.append(19800)
                elif abs(d) < 900:
                    self._ltt_votes.append(0)
                if len(self._ltt_votes) >= 15:
                    votes = list(self._ltt_votes)
                    self.ltt_offset = max(set(votes), key=votes.count)
                    flog.info("Feed LTT epoch offset detected: %+d s", self.ltt_offset)
            if self.ltt_offset is not None:
                ev = ltt - self.ltt_offset
                if abs(ev - recv) <= 3.0:
                    return ev
        return recv

    def on_packets(self, packets, recv=None):
        recv = self.clock.ts() if recv is None else recv
        with self.lock:
            for p in packets:
                pkt = p["pkt"]
                if pkt == 50:
                    reason = int(p.get("reason", 0))
                    flog.error("Market feed disconnect packet: %s %s", reason, DISCONNECT_REASONS.get(reason, ""))
                    if reason in FATAL_DISCONNECTS:
                        self.fatal = reason
                    continue
                it = self.inst.get(p["security_id"])
                if it is None:
                    continue
                it.packets += 1
                it.recv_ts = recv
                if not it.first_ts:
                    it.first_ts = recv
                if pkt == 2:
                    ltp = float(p["ltp"])
                    if ltp > 0:
                        it.ltp, it.ltt = ltp, p["ltt"]
                        if it.bars:
                            self._minute(it, self._event_ts(p["ltt"], recv), ltp, 0.0, 0)
                elif pkt in (4, 8):
                    self._on_trade_packet(it, p, recv)
                elif pkt == 5:
                    it.oi = p["oi"]
                elif pkt == 6:
                    it.prev_close = p["prev_close"]

    def _on_trade_packet(self, it, p, recv):
        ltp = float(p["ltp"])
        vol = p.get("volume")
        prev_vol = it.volume
        ev = self._event_ts(p.get("ltt"), recv)
        if vol is not None and prev_vol is not None and vol > prev_vol and ltp > 0:
            dv = float(vol - prev_vol)
            if it.ask and ltp >= it.ask:
                side = 1
            elif it.bid and ltp <= it.bid:
                side = -1
            elif it.last_trade_px is not None and ltp > it.last_trade_px:
                side = 1
            elif it.last_trade_px is not None and ltp < it.last_trade_px:
                side = -1
            else:
                side = it.last_side
            it.last_trade_px = ltp
            it.last_side = side
            if it.bars:
                self._minute(it, ev, ltp, dv, side)
            if it.tape:
                it.trades.append((ev, side, dv, ltp))
        elif it.bars and ltp > 0 and prev_vol is None:
            opening = (vol and self.session_open_ts and self.session_open_ts <= ev < self.session_open_ts + 60)
            self._minute(it, ev, ltp, float(vol) if opening else 0.0, 0)
        if ltp > 0:
            it.ltp = ltp
        it.ltt = p.get("ltt")
        if vol is not None:
            if prev_vol is None:
                it.base_ts = recv
            it.volume = vol
        if p.get("atp"):
            it.atp = float(p["atp"])
        if p.get("oi"):
            it.oi = p["oi"]
        if p.get("total_buy") is not None:
            it.total_buy, it.total_sell = p["total_buy"], p["total_sell"]
        if p.get("day_high"):
            it.day_high = float(p["day_high"])
        if p.get("day_low"):
            it.day_low = float(p["day_low"])
        if p.get("day_open"):
            it.day_open = float(p["day_open"])
        if p.get("bids"):
            b0, a0 = p["bids"][0], p["asks"][0]
            it.bid = b0[0] if b0[0] > 0 else None
            it.ask = a0[0] if a0[0] > 0 else None
            it.bid_qty = sum(q for _, q, _ in p["bids"])
            it.ask_qty = sum(q for _, q, _ in p["asks"])

    def _minute(self, it, ev, px, dv, side):
        m = int(ev // 60) * 60
        mb = it.minutes.get(m)
        if mb is None:
            mb = it.minutes[m] = [px, px, px, px, 0.0, 0.0, 0.0, 0]
            if len(it.minutes) > self.keep_minutes:
                for k in sorted(it.minutes)[:-self.keep_minutes]:
                    del it.minutes[k]
        mb[1] = max(mb[1], px)
        mb[2] = min(mb[2], px)
        mb[3] = px
        if dv > 0:
            mb[4] += dv
            mb[7] += 1
            if side > 0:
                mb[5] += dv
            elif side < 0:
                mb[6] += dv

    # ------------------------------------------------------------- readers
    def quote(self, security_id):
        """Latest (ltp, bid, ask, age_seconds) or None."""
        with self.lock:
            it = self.inst.get(str(security_id))
            if it is None or it.ltp is None:
                return None
            return it.ltp, it.bid, it.ask, self.clock.ts() - it.recv_ts

    def snapshot(self, security_id):
        with self.lock:
            it = self.inst.get(str(security_id))
            if it is None:
                return None
            return {"ltp": it.ltp, "oi": it.oi, "atp": it.atp, "volume": it.volume, "recv_ts": it.recv_ts,
                    "packets": it.packets, "bid": it.bid, "ask": it.ask, "bid_qty": it.bid_qty,
                    "ask_qty": it.ask_qty, "total_buy": it.total_buy, "total_sell": it.total_sell,
                    "day_open": it.day_open, "day_high": it.day_high, "day_low": it.day_low,
                    "prev_close": it.prev_close}

    def minute_bars(self, security_id, since, before):
        """Closed 1-minute bars with since <= start and start + 60 <= before, oldest first:
        (start_epoch, o, h, l, c, v, buy, sell, n)."""
        with self.lock:
            it = self.inst.get(str(security_id))
            if it is None:
                return []
            return [(m,) + tuple(b) for m, b in sorted(it.minutes.items()) if since <= m and m + 60 <= before]

    def tape(self, security_id, since_ts):
        """(buy_qty, sell_qty, trades) of the classified trades of a tape instrument since since_ts."""
        with self.lock:
            it = self.inst.get(str(security_id))
            if it is None:
                return 0.0, 0.0, 0
            b = s = 0.0
            n = 0
            for ts, side, q, _ in reversed(it.trades):
                if ts < since_ts:
                    break
                n += 1
                if side > 0:
                    b += q
                elif side < 0:
                    s += q
            return b, s, n

    def had_gap(self, t0, t1):
        """True if the feed was down at any time between t0 and t1."""
        with self.lock:
            if not self.connected and (self.down_since is None or self.down_since <= t1):
                return True
            return any(a <= t1 and b >= t0 for a, b in self.gaps)

    def complete_bar(self, security_id, start):
        """The feed-built 1-minute bar starting at `start`, as (o, h, l, c, v, buy, sell, n), when the feed
        covered that whole minute (its volume count had started before the minute and the connection held);
        else None."""
        with self.lock:
            it = self.inst.get(str(security_id))
            if it is None or not it.base_ts or it.base_ts >= start:
                return None
            b = it.minutes.get(int(start))
            if b is None:
                return None
            if self.had_gap(start, start + 60):
                return None
            return tuple(b)

    def covered(self, security_id, start):
        """True when the feed counted the instrument's volume from before `start` and the connection held through
        that minute: a minute without a feed bar then had no trade."""
        with self.lock:
            it = self.inst.get(str(security_id))
            return bool(it is not None and it.base_ts and it.base_ts < start and not self.had_gap(start, start + 60))

    def first_packet(self, security_id):
        with self.lock:
            it = self.inst.get(str(security_id))
            return it.first_ts if it is not None else 0.0


class MarketFeed(threading.Thread):
    """Dhan v2 market feed client. Never logs its URL (it carries the token)."""

    def __init__(self, client_id, token, live, stale_seconds=20, market_open_fn=None):
        super().__init__(name="market-feed", daemon=True)
        self._url = "wss://api-feed.dhan.co?version=2&token=%s&clientId=%s&authType=2" % (token, client_id)
        self.live = live
        self.stale = float(stale_seconds)
        self.market_open_fn = market_open_fn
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

    def unsubscribe(self, segment, security_id):
        key = (segment, str(security_id))
        with self.sub_lock:
            mode = self.subs.pop(key, None)
            if mode is not None:
                self.pending.append((UNSUB[mode], [key]))

    @staticmethod
    def _messages(mode, keys):
        for i in range(0, len(keys), 100):
            chunk = keys[i:i + 100]
            yield json.dumps({"RequestCode": int(mode), "InstrumentCount": len(chunk),
                              "InstrumentList": [{"ExchangeSegment": s, "SecurityId": sid} for s, sid in chunk]})

    def run(self):
        from websockets.sync.client import connect
        backoff = 1.0
        while not self.stop_event.is_set():
            try:
                self.ws = connect(self._url, open_timeout=10, close_timeout=2, ping_interval=None,
                                  max_size=2 ** 22, max_queue=8192, compression=None)
                self.connected = True
                self.live.on_connected(True)
                flog.info("market feed connected")
                with self.sub_lock:
                    groups = {}
                    for key, mode in self.subs.items():
                        groups.setdefault(mode, []).append(key)
                    self.pending.clear()
                for mode, keys in groups.items():
                    for m in self._messages(mode, keys):
                        self.ws.send(m)
                backoff = 1.0
                last_msg = time.monotonic()
                while not self.stop_event.is_set():
                    with self.sub_lock:
                        todo = list(self.pending)
                        self.pending.clear()
                    for mode, keys in todo:
                        for m in self._messages(mode, keys):
                            self.ws.send(m)
                    try:
                        msg = self.ws.recv(timeout=1.0)
                    except TimeoutError:
                        open_now = self.market_open_fn() if self.market_open_fn else True
                        if time.monotonic() - last_msg > self.stale and open_now:
                            raise ConnectionError("no data for %ss" % self.stale)
                        continue
                    last_msg = time.monotonic()
                    if isinstance(msg, (bytes, bytearray)):
                        self.live.on_packets(parse_market_feed(bytes(msg)), self.live.clock.ts())
                    if self.live.fatal is not None:
                        raise ConnectionAbortedError("fatal disconnect")
            except Exception as e:
                self.failures += 1
                if self.connected:
                    flog.warning("market feed disconnected: %s", e)
                else:
                    flog.warning("market feed connect failed (%d): %s", self.failures, type(e).__name__)
            finally:
                self.connected = False
                self.live.on_connected(False)
                try:
                    if self.ws is not None:
                        self.ws.close()
                except Exception:
                    pass
                self.ws = None
            if self.live.fatal is not None:
                self.gave_up = True
                flog.error("market feed stopped (fatal=%s)", self.live.fatal)
                return
            self.stop_event.wait(backoff)
            backoff = min(backoff * 2, 30.0)

    def stop(self):
        self.stop_event.set()
        try:
            if self.ws is not None:
                self.ws.close()
        except Exception:
            pass


# =============================================================================
# module: risk.py
# =============================================================================
"""
risk.py - the day's limits (daily loss cap, entries, open positions, cooldown), charge estimates and the trade
log shared by the three strategies.

The daily loss cap counts realised P&L, the open positions' mark-to-market and the estimated charges of every
order placed and still to place. Once it is reached no new entry is taken that day and open positions are
closed.
"""

import logging


rklog = logging.getLogger("ofs.risk")


class TradeRecord:
    __slots__ = ("no", "key", "symbol", "side", "units", "entry_time", "entry_price", "exit_time", "exit_price",
                 "reason", "gross", "charges", "note")

    def __init__(self, no, key, symbol, side, units, entry_time, entry_price, exit_time="", exit_price=0.0,
                 reason="", gross=0.0, charges=0.0, note=""):
        self.no, self.key, self.symbol, self.side, self.units = no, key, symbol, side, units
        self.entry_time, self.entry_price, self.exit_time, self.exit_price = entry_time, entry_price, exit_time, \
            exit_price
        self.reason, self.gross, self.charges, self.note = reason, gross, charges, note

    @property
    def net(self):
        return self.gross - self.charges


def charge_model(kind):
    """Charges of one executed order for NSE_OPT, MCX_OPT or NSE_EQ_INTRADAY (ofcore.CHARGE_RATES)."""
    return Charges(CHARGE_RATES[kind])


class DayRisk:
    def __init__(self, loss_cap, max_entries, max_open, cooldown_seconds, charges):
        self.loss_cap = float(loss_cap)
        self.max_entries = int(max_entries)
        self.max_open = int(max_open)
        self.cooldown = float(cooldown_seconds)
        self.ch = charges
        self.entries = 0
        self.realized_gross = 0.0
        self.charges = 0.0
        self.last_exit_ts = 0.0
        self.halted = False
        self.halt_reason = ""
        self.trades = []

    def realized_net(self):
        return self.realized_gross - self.charges

    def remaining_budget(self):
        """Loss still allowed today before the cap (never negative)."""
        return max(0.0, self.loss_cap + self.realized_net())

    def total_pnl(self, open_mtm=0.0, open_exit_charges=0.0):
        return self.realized_net() + open_mtm - open_exit_charges

    def loss_cap_hit(self, open_mtm=0.0, open_exit_charges=0.0):
        return self.total_pnl(open_mtm, open_exit_charges) <= -self.loss_cap

    def halt(self, reason):
        if not self.halted:
            self.halted = True
            self.halt_reason = reason
            rklog.warning("ENTRIES HALTED for the day: %s", reason)

    def entry_block_reason(self, now_ts, open_positions):
        if self.halted:
            return "halted: %s" % self.halt_reason
        if open_positions >= self.max_open:
            return "max open positions (%d)" % self.max_open
        if self.entries >= self.max_entries:
            return "max entries a day (%d) reached" % self.max_entries
        if self.last_exit_ts and now_ts < self.last_exit_ts + self.cooldown:
            return "cooldown %.0f s after the last exit" % self.cooldown
        if self.loss_cap_hit():
            return "daily loss cap reached"
        return ""


# =============================================================================
# module: orders.py
# =============================================================================
"""
orders.py - entries, the exchange-side stop-loss order, and exits, for long (bought) and short (sold) positions
in NSE options, MCX options and NSE cash stocks.

  entry  LIMIT at the touch (BUY at the best ask, SELL at the best bid); wait up to ENTRY_FILL_TIMEOUT_SECONDS;
         cancel what is not filled (no chasing). A partial fill is managed as it is.
  stop   right after the fill a STOP_LOSS (stop-limit) order goes to the exchange on the closing side: a SELL
         stop below a long position, a BUY stop above a short one; its limit is a buffer beyond the trigger.
  exit   the stop order is modified into a marketable LIMIT and chased tick by tick; if that is not possible it
         is cancelled and a fresh closing LIMIT is chased. A fresh closing order is only sent after the
         positions API confirms the position is still open on that side, so the strategy can never reverse a
         position by mistake.

DRY_RUN never calls an order endpoint (nor the positions API): fills are simulated from live quotes (a BUY at
the ask, a SELL at the bid) and logged as [DRY_RUN].
"""

import logging
import time


olog = logging.getLogger("ofs.orders")

LIVE = {"TRANSIT", "PENDING", "TRIGGERED", "PART_TRADED", "MODIFIED"}
DEAD = {"CANCELLED", "REJECTED", "EXPIRED"}


class OrderState:
    __slots__ = ("status", "filled", "avg", "error", "raw")

    def __init__(self, status="", filled=0, avg=0.0, error="", raw=None):
        self.status, self.filled, self.avg, self.error, self.raw = status, filled, avg, error, raw or {}


class Position:
    """One open position. side: the opening order's side, BUY (long) or SELL (short). order_qty: the quantity
    sent with orders (shares / option units; lots on MCX unless MCX_ORDER_QTY_MODE is units); units: the
    quantity the P&L is counted in (shares, option units, barrels)."""

    __slots__ = ("no", "key", "contract", "side", "order_qty", "units", "entry_price", "entry_ts",
                 "entry_order_id", "entry_tag", "sl_order_id", "sl_trigger", "sl_limit", "target", "status",
                 "exit_price", "exit_ts", "exit_reason", "last_poll_ts", "triggered_ts", "adopted", "deadline_ts",
                 "meta", "last_ltp", "last_ltp_ts")

    def __init__(self, no, key, contract, side, order_qty, units, entry_price, entry_ts, entry_order_id="",
                 entry_tag=""):
        self.no, self.key, self.contract, self.side = no, key, contract, side
        self.order_qty, self.units = int(order_qty), int(units)
        self.entry_price, self.entry_ts = float(entry_price), float(entry_ts)
        self.entry_order_id, self.entry_tag = entry_order_id, entry_tag
        self.sl_order_id = ""
        self.sl_trigger = 0.0
        self.sl_limit = 0.0
        self.target = None
        self.status = "OPEN"
        self.exit_price = 0.0
        self.exit_ts = 0.0
        self.exit_reason = ""
        self.last_poll_ts = 0.0
        self.triggered_ts = 0.0
        self.adopted = False
        self.deadline_ts = 0.0
        self.meta = {}
        self.last_ltp = None
        self.last_ltp_ts = 0.0

    @property
    def long(self):
        return self.side == "BUY"

    @property
    def exit_side(self):
        return "SELL" if self.side == "BUY" else "BUY"

    @property
    def tick(self):
        return self.contract.tick_size or 0.05

    def mtm(self, price):
        """Open P&L in rupees at `price` (before charges)."""
        return (price - self.entry_price) * self.units * (1 if self.long else -1)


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
    return OrderState(str(order.get("orderStatus") or ""), filled, avg, str(order.get("omsErrorDescription") or ""),
                      order)


def stop_limit_for(trigger, tick, long_position, buffer_pct, min_ticks):
    """Limit price of the stop-limit order: below the trigger for a SELL stop (long position), above it for a
    BUY stop (short position), by buffer_pct % of the trigger and at least min_ticks ticks."""
    buf = max(trigger * float(buffer_pct) / 100.0, tick * int(min_ticks))
    if long_position:
        return max(tick, tick_round(trigger - buf, tick, "down"))
    return tick_round(trigger + buf, tick, "up")


class OrderManager:
    def __init__(self, broker, cfg, clock, live, dry_run, tag_prefix, product="INTRADAY"):
        self.broker = broker
        self.cfg = cfg
        self.clock = clock
        self.live = live
        self.dry = bool(dry_run)
        self.prefix = tag_prefix
        self.product = product
        self.seq = 0

    # ---------------------------------------------------------------- helpers
    def tag(self, kind, no):
        self.seq += 1
        t = self.clock.now().strftime("%H%M%S")
        return ("%s-%s%d-%s-%d" % (self.prefix, kind, no, t, self.seq))[:30]

    def quote(self, contract, max_age=3.0, need_depth=True, retries=3):
        """(ltp, bid, ask) from the WebSocket when fresh (and, with need_depth, when it has a bid / ask), else from
        the Market Quote API (an instrument streamed in Quote mode has no bid / ask on the feed). retries=0 for a
        quote the caller can do without: no waiting on a rate-limit error (the Quote API allows 1 call / s per
        account, shared with every strategy running on it)."""
        q = self.live.quote(contract.security_id) if self.live is not None else None
        if q is not None and q[3] <= max_age and q[0] and (not need_depth or q[1] or q[2] or self.broker is None):
            return q[0], q[1], q[2]
        if self.broker is None:
            return (q[0], q[1], q[2]) if q else (None, None, None)
        r = self.broker.quote(contract.segment, [contract.security_id], retries=retries)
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
            for _ in range(4):           # the order may exist although its response was lost
                time.sleep(0.5)
                q = self.broker.order_by_tag(tag)
                if q.ok and isinstance(q.data, dict) and q.data.get("orderId"):
                    olog.warning("Order %s found by its correlation id after an unclear response", tag)
                    return str(q.data["orderId"])
        return ""

    def product_names(self):
        """productType values the positions API may report for this manager's product."""
        if str(self.product).upper() == "INTRADAY":
            return ("INTRADAY", "INTRA", "MIS")
        return (str(self.product).upper(), "MARGIN", "NRML", "CARRYFORWARD")

    def net_qty(self, security_id):
        """Signed net quantity of the position in a security for this manager's product (INTRADAY, or MARGIN for
        carry-forward), None when positions are unavailable or in DRY_RUN. Positive: long, negative: short."""
        if self.dry:
            return None
        r = self.broker.positions()
        if not r.ok:
            return None
        net = 0
        names = self.product_names()
        for p in r.data or []:
            if str(p.get("securityId")) != str(security_id):
                continue
            if str(p.get("productType", "INTRADAY")).upper() not in names:
                continue
            try:
                net += int(float(p.get("netQty") or 0))
            except (TypeError, ValueError):
                pass
        return net

    def _log_req(self, what, **kw):
        olog.info("ORDER REQUEST %s %s", what, " ".join("%s=%s" % (k, v) for k, v in kw.items()))

    def _log_resp(self, what, r):
        olog.info("ORDER RESPONSE %s ok=%s %s", what, r.ok, r.data if r.ok else r.short())

    # ------------------------------------------------------------------ entry
    def entry_price(self, contract, side):
        """Marketable limit price for an entry: the ask for a BUY, the bid for a SELL (LTP -/+ 2 ticks without a
        quote). None when there is no price at all."""
        ltp, bid, ask = self.quote(contract)
        tick = contract.tick_size or 0.05
        if side == "BUY":
            px = ask or (ltp + 2 * tick if ltp else None)
        else:
            px = bid or (ltp - 2 * tick if ltp else None)
        return (tick_round(px, tick, "nearest") if px else None), ltp, bid, ask

    def enter(self, no, key, contract, side, order_qty, units, limit_price):
        """Place the entry and wait for it. Returns (Position or None, note)."""
        tick = contract.tick_size or 0.05
        limit_price = tick_round(limit_price, tick, "nearest")
        tag = self.tag("E", no)
        self._log_req("ENTRY", tag=tag, sym=contract.label(), sid=contract.security_id, seg=contract.segment,
                      side=side, type="LIMIT", qty=order_qty, price=limit_price, product=self.product,
                      dry_run=self.dry)
        if self.dry:
            olog.info("[DRY_RUN] SIMULATED FILL entry %s %s qty=%d @ %.2f", side, contract.label(), order_qty,
                      limit_price)
            return Position(no, key, contract, side, order_qty, units, limit_price, self.clock.ts(), "DRY-" + tag,
                            tag), "dry-run fill"
        r = self.broker.place_order(security_id=contract.security_id, exchange_segment=contract.segment,
                                    transaction_type=side, quantity=int(order_qty), order_type="LIMIT",
                                    product_type=self.product, price=float(limit_price), trigger_price=0,
                                    validity="DAY", tag=tag)
        self._log_resp("ENTRY", r)
        oid = self._resolve_order_id(r, tag)
        if not oid:
            return None, "entry not placed: %s" % r.short()
        st = self.wait_order(oid, float(self.cfg.ENTRY_FILL_TIMEOUT_SECONDS), {"TRADED"} | DEAD)
        if st.status != "TRADED" and st.status not in DEAD:
            olog.info("Entry %s not filled in %ss (status %s): cancelling, no chase", oid,
                      self.cfg.ENTRY_FILL_TIMEOUT_SECONDS, st.status)
            c = self.broker.cancel_order(oid)
            self._log_resp("CANCEL ENTRY", c)
            st = self.wait_order(oid, 6.0, {"TRADED"} | DEAD)
        olog.info("ENTRY RESULT order=%s status=%s filled=%d avg=%.2f %s", oid, st.status, st.filled, st.avg,
                  st.error)
        if st.filled <= 0:
            return None, "entry %s (%s)" % (st.status or "unknown", st.error or "not filled")
        fill = st.avg if st.avg > 0 else limit_price
        filled_units = int(round(units * st.filled / float(order_qty))) if order_qty else units
        pos = Position(no, key, contract, side, int(st.filled), filled_units, fill, self.clock.ts(), oid, tag)
        if st.status != "TRADED":
            olog.warning("Partial entry fill %d/%d; managing the filled quantity", st.filled, order_qty)
        return pos, "filled %d @ %.2f" % (st.filled, fill)

    # ------------------------------------------------------------------- stops
    def place_stop(self, pos):
        """Exchange-side stop-limit order for the whole position. 'OK', 'BREACHED' (the market is already
        beyond the trigger) or 'FAILED'."""
        ltp, bid, ask = self.quote(pos.contract)
        if pos.long:
            ref = bid or ltp
            breached = ref is not None and pos.sl_trigger >= ref
        else:
            ref = ask or ltp
            breached = ref is not None and pos.sl_trigger <= ref
        if breached:
            olog.warning("Stop trigger %.2f already reached by the market (%.2f): stop is breached", pos.sl_trigger,
                         ref)
            return "BREACHED"
        limit = stop_limit_for(pos.sl_trigger, pos.tick, pos.long, self.cfg.SL_LIMIT_BUFFER_PCT,
                               self.cfg.SL_LIMIT_BUFFER_MIN_TICKS)
        tag = self.tag("S", pos.no)
        self._log_req("STOP", tag=tag, sym=pos.contract.label(), side=pos.exit_side, type="STOP_LOSS",
                      qty=pos.order_qty, trigger=pos.sl_trigger, price=limit, dry_run=self.dry)
        if self.dry:
            pos.sl_order_id, pos.sl_limit = "DRY-" + tag, limit
            return "OK"
        for _ in range(2):
            r = self.broker.place_order(security_id=pos.contract.security_id, exchange_segment=pos.contract.segment,
                                        transaction_type=pos.exit_side, quantity=int(pos.order_qty),
                                        order_type="STOP_LOSS", product_type=self.product, price=float(limit),
                                        trigger_price=float(pos.sl_trigger), validity="DAY", tag=tag)
            self._log_resp("STOP", r)
            oid = self._resolve_order_id(r, tag)
            if oid:
                st = self.wait_order(oid, 4.0, {"PENDING", "TRIGGERED", "TRADED", "PART_TRADED"} | DEAD)
                if st.status not in DEAD:
                    pos.sl_order_id, pos.sl_limit = oid, limit
                    olog.info("STOP LIVE order=%s status=%s trigger=%.2f limit=%.2f", oid, st.status,
                              pos.sl_trigger, limit)
                    return "OK"
                olog.error("STOP order %s %s: %s", oid, st.status, st.error)
            tag = self.tag("S", pos.no)
            time.sleep(0.3)
        return "FAILED"

    def poll_stop(self, pos, ltp=None):
        """'OPEN', 'STOPPED' (exit price recorded), 'TRIGGERED' (triggered, limit not filled yet) or 'MISSING'.
        DRY_RUN simulates the stop on `ltp` (the caller's latest price), else on the feed or a Market Quote."""
        if self.dry:
            if not ltp:
                ltp = self.quote(pos.contract, max_age=10, need_depth=False)[0]
            if not ltp:
                return "OPEN"
            if pos.long and ltp <= pos.sl_trigger:
                if ltp >= pos.sl_limit:
                    px = min(ltp, pos.sl_trigger)
                    olog.info("[DRY_RUN] SIMULATED STOP FILL %s @ %.2f (ltp %.2f)", pos.contract.label(), px, ltp)
                    pos.exit_price, pos.exit_ts = px, self.clock.ts()
                    return "STOPPED"
                return "TRIGGERED"
            if not pos.long and ltp >= pos.sl_trigger:
                if ltp <= pos.sl_limit:
                    px = max(ltp, pos.sl_trigger)
                    olog.info("[DRY_RUN] SIMULATED STOP FILL %s @ %.2f (ltp %.2f)", pos.contract.label(), px, ltp)
                    pos.exit_price, pos.exit_ts = px, self.clock.ts()
                    return "STOPPED"
                return "TRIGGERED"
            return "OPEN"
        if not pos.sl_order_id:
            return "MISSING"
        st = self.order_state(pos.sl_order_id)
        if st is None:
            return "OPEN"
        if st.status == "TRADED":
            pos.exit_price = st.avg or pos.sl_limit
            pos.exit_ts = self.clock.ts()
            olog.info("STOP FILLED order=%s avg=%.2f", pos.sl_order_id, pos.exit_price)
            return "STOPPED"
        if st.status in DEAD:
            olog.error("Stop order %s is %s (%s)", pos.sl_order_id, st.status, st.error)
            return "MISSING"
        if st.status in ("TRIGGERED", "PART_TRADED"):
            return "TRIGGERED"
        return "OPEN"

    # -------------------------------------------------------------------- exit
    def _exit_px(self, pos, attempt):
        ltp, bid, ask = self.quote(pos.contract, max_age=2.0)
        step = attempt * pos.tick * max(1, attempt)
        if pos.long:
            if bid:
                px = bid - step
            elif ltp:
                px = ltp * (1 - 0.005 * (attempt + 1))
            else:
                px = pos.sl_limit or pos.entry_price * 0.5
            return max(pos.tick, tick_round(px, pos.tick, "down")), ltp
        if ask:
            px = ask + step
        elif ltp:
            px = ltp * (1 + 0.005 * (attempt + 1))
        else:
            px = pos.sl_limit or pos.entry_price * 1.5
        return tick_round(px, pos.tick, "up"), ltp

    def exit(self, pos, reason):
        """Close the position. True when flat (exit price recorded on pos)."""
        pos.status = "EXITING"
        pos.exit_reason = reason
        olog.info("EXIT START %s %s reason=%s qty=%d", pos.exit_side, pos.contract.label(), reason, pos.order_qty)
        if self.dry:
            px, ltp = self._exit_px(pos, 0)
            pos.exit_price, pos.exit_ts = px, self.clock.ts()
            olog.info("[DRY_RUN] SIMULATED EXIT %s %s qty=%d @ %.2f (ltp %s)", pos.exit_side, pos.contract.label(),
                      pos.order_qty, px, ltp)
            return True
        st = self.order_state(pos.sl_order_id) if pos.sl_order_id else None
        if st is not None and st.status == "TRADED":
            pos.exit_price, pos.exit_ts = st.avg or pos.sl_limit, self.clock.ts()
            olog.info("EXIT: stop already filled @ %.2f", pos.exit_price)
            return True
        if st is not None and st.status in LIVE:
            for attempt in range(int(self.cfg.EXIT_MAX_ATTEMPTS)):
                px, _ = self._exit_px(pos, attempt)
                self._log_req("EXIT VIA STOP->LIMIT", order=pos.sl_order_id, price=px, attempt=attempt)
                r = self.broker.modify_order(pos.sl_order_id, "LIMIT", pos.order_qty, px, 0)
                self._log_resp("EXIT MODIFY", r)
                if not r.ok:
                    st = self.order_state(pos.sl_order_id) or st
                    if st.status == "TRADED":
                        pos.exit_price, pos.exit_ts = st.avg or pos.sl_limit, self.clock.ts()
                        olog.info("EXIT: stop filled @ %.2f while converting", pos.exit_price)
                        return True
                    break                          # cannot convert: cancel it and close with a fresh order
                st = self.wait_order(pos.sl_order_id, float(self.cfg.EXIT_CHASE_SECONDS), {"TRADED"} | DEAD)
                if st.status == "TRADED":
                    pos.exit_price, pos.exit_ts = st.avg or px, self.clock.ts()
                    olog.info("EXIT FILLED order=%s avg=%.2f", pos.sl_order_id, pos.exit_price)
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
            c = self.broker.cancel_order(pos.sl_order_id)       # status unknown: never leave a second closer
            self._log_resp("CANCEL STOP (status unknown)", c)
            st = self.wait_order(pos.sl_order_id, 4.0, {"TRADED"} | DEAD)
            if st.status == "TRADED":
                pos.exit_price, pos.exit_ts = st.avg or pos.sl_limit, self.clock.ts()
                return True
        return self._close_fresh(pos)

    def _still_open(self, pos):
        """(open?, quantity to close) from the positions API; (None, 0) when it is unavailable."""
        net = self.net_qty(pos.contract.security_id)
        if net is None:
            time.sleep(1.0)
            net = self.net_qty(pos.contract.security_id)
        if net is None:
            return None, 0
        if (pos.long and net <= 0) or (not pos.long and net >= 0):
            return False, 0
        if pos.contract.segment == "MCX_COMM":
            return True, pos.order_qty          # MCX: never size an order from the positions' units
        return True, min(abs(net), pos.order_qty)

    def _close_fresh(self, pos):
        """Fresh closing LIMIT for what is still open, chased tick by tick."""
        open_, qty = self._still_open(pos)
        if open_ is None:
            olog.critical("EXIT BLOCKED: positions API unavailable; will retry")
            pos.status = "OPEN"
            return False
        if not open_:
            olog.info("EXIT: already flat")
            if not pos.exit_price:
                ltp, bid, ask = self.quote(pos.contract)
                pos.exit_price = (bid if pos.long else ask) or ltp or pos.sl_limit
            pos.exit_ts = self.clock.ts()
            return True
        tag = self.tag("X", pos.no)
        oid = ""
        for attempt in range(int(self.cfg.EXIT_MAX_ATTEMPTS)):
            px, _ = self._exit_px(pos, attempt)
            if not oid:
                self._log_req("EXIT ORDER", tag=tag, sym=pos.contract.label(), side=pos.exit_side, qty=qty, price=px)
                r = self.broker.place_order(security_id=pos.contract.security_id, exchange_segment=pos.contract.segment,
                                            transaction_type=pos.exit_side, quantity=int(qty), order_type="LIMIT",
                                            product_type=self.product, price=float(px), trigger_price=0,
                                            validity="DAY", tag=tag)
                self._log_resp("EXIT ORDER", r)
                oid = self._resolve_order_id(r, tag)
                if not oid:
                    time.sleep(0.5)
                    continue
            else:
                r = self.broker.modify_order(oid, "LIMIT", qty, px, 0)
                self._log_resp("EXIT CHASE", r)
            st = self.wait_order(oid, float(self.cfg.EXIT_CHASE_SECONDS), {"TRADED"} | DEAD)
            if st.status == "TRADED":
                pos.exit_price, pos.exit_ts = st.avg or px, self.clock.ts()
                olog.info("EXIT FILLED order=%s avg=%.2f", oid, pos.exit_price)
                return True
            if st.status in DEAD:
                oid = ""
                tag = self.tag("X", pos.no)
                open_, q2 = self._still_open(pos)
                if open_ is False:
                    pos.exit_ts = self.clock.ts()
                    return True
                if q2:
                    qty = q2
        olog.critical("EXIT NOT CONFIRMED for %s after %d attempts", pos.contract.label(), self.cfg.EXIT_MAX_ATTEMPTS)
        pos.status = "OPEN"
        return False

    def cancel_stop(self, pos):
        if self.dry or not pos.sl_order_id:
            return
        st = self.order_state(pos.sl_order_id)
        if st is not None and st.status in LIVE:
            r = self.broker.cancel_order(pos.sl_order_id)
            self._log_resp("CANCEL LEFTOVER STOP", r)


# =============================================================================
# module: runtime.py
# =============================================================================
"""
runtime.py - what the three strategies share at run time: Dhan Cloud variables, logging, start-up checks, kill
switches, restart recovery, the minute loop, position management, the end-of-day report and shutdown.

A strategy subclasses Runtime and fills in the hooks:
  master_keep(df)          rows of the instrument master it needs
  setup_instruments()      resolve contracts, register them with the live state; False = nothing to do today
  warmup()                 history before the first live minute
  on_minute(b)             every minute, EVAL_DELAY_SECONDS after the minute that started at epoch b - 60 closed
  exit_reason(pos, ts, px) its own exits (target, time stop, ...); "" = hold
  max_hold_minutes()       its time stop (None: positions are held to the square-off); with the access token's
                           expiry it decides the last entry a token allows
  adopt_plan(pos)          (stop, target) for a position found open after a restart without a live stop
  units_for(contract, q)   P&L units of q order units
  eod_extra()              extra lines for the end-of-day report
  replay(days)             REPLAY_DAYS mode
"""

import base64
import json
import logging
import math
import signal
import sys
import time
from datetime import datetime
from types import SimpleNamespace

import requests


rtlog = logging.getLogger("ofs")
FALSE_WORDS = {"false", "0", "no", "off", "disable", "disabled", "stop", "n"}
TRUE_WORDS = {"true", "1", "yes", "on", "enable", "enabled", "y"}
EXIT_KINDS = ("target", "stop-loss", "time stop", "EOD square-off", "daily loss cap", "kill switch", "signal")
NO_DATA_GRACE_SECONDS = 120.0      # the feed's time to send its first ticks before "no data -> market closed"
TOKEN_EXIT_MARGIN_SECONDS = 300.0  # a new position must be closable this long before the access token expires
AUTH_DEAD_SECONDS = 120.0          # Dhan refusing the token this long, nothing succeeding: it is gone for this run
TOKEN_FEED_CODES = (807, 808, 809, 810)   # feed disconnects that mean the token or client id no longer works


# ----------------------------------------------------------------------------- helpers
def token_expiry(token):
    """Expiry (epoch seconds) of a Dhan access token, read from the 'exp' claim of its JWT payload; None when it
    cannot be read. Nothing else is taken from the token, and nothing from it is logged."""
    try:
        part = str(token).split(".")[1]
        raw = base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))
        exp = float(json.loads(raw.decode("utf-8")).get("exp"))
    except Exception:
        return None
    if exp > 1e11:                     # milliseconds
        exp /= 1000.0
    return exp if exp > 1e9 else None


def hhmm_of(ts):
    return ist_from_epoch(ts).strftime("%H:%M")


def resolve_var(raw):
    """Value of a Dhan Cloud variable placeholder, or None when it was not substituted or is empty."""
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


def build_config(defaults, overrides=None):
    """The CONFIG block as an object (overrides: dict of the same names, for tests and local runs)."""
    cfg = dict(defaults)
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


# ----------------------------------------------------------------------------- 1-minute bars for the engine
class FlowBars:
    """Closed 1-minute bars of one instrument, handed out in time order: built from the live feed when it covered
    the whole minute, otherwise taken from Dhan's 1-minute history (refreshed at most every
    API_REFRESH_SECONDS, first API_REFRESH_DELAY_SECONDS after the minute). A minute neither source has after
    API_BAR_WAIT_SECONDS is skipped. Bars before the session start or from its end on are not handed out."""

    def __init__(self, rt, contract, session_start, session_end):
        self.rt = rt
        self.contract = contract
        self.s0, self.s1 = int(session_start), int(session_end)
        self.next_ts = None
        self.api = {}
        self.api_ts = 0.0
        self.counts = {"feed": 0, "api": 0, "skipped": 0}

    def seed(self, after_ts):
        """Hand out bars from the minute starting at after_ts on (the history covered everything before it)."""
        self.next_ts = int(after_ts // 60) * 60

    def _refresh(self, now_ts):
        self.api_ts = now_ts
        bars, res = fetch_bars(self.rt.broker, self.contract, self.rt.today, self.rt.today, now_ts)
        for b in bars:
            st = int(epoch_from_ist(datetime(b[0] // 10000, (b[0] // 100) % 100, b[0] % 100)) + 60 * b[1])
            self.api[st] = b
        if res is not None and not res.ok:
            rtlog.warning("1-minute history for %s unavailable: %s", self.contract.label(), res.short())

    def pull(self, boundary_ts, now_ts):
        """New bars with start + 60 <= boundary_ts: list of (day, minute, o, h, l, c, v, tick_delta or None)."""
        c = self.rt.cfg
        out = []
        while self.next_ts is not None and self.next_ts + 60 <= boundary_ts:
            m = self.next_ts
            dt = ist_from_epoch(m)
            mm = minute_of(dt)
            if mm < self.s0 or mm >= self.s1:
                self.next_ts += 60
                continue
            fb = self.rt.live.complete_bar(self.contract.security_id, m)
            if fb is not None and fb[4] > 0:
                o, h, l, cl, v, buy, sell, _n = fb
                out.append((day_int(dt.date()), mm, o, h, l, cl, v, buy - sell))
                self.counts["feed"] += 1
                self.next_ts += 60
                continue
            ab = self.api.get(m)
            if ab is None and now_ts >= m + 60 + float(c.API_REFRESH_DELAY_SECONDS) and \
                    now_ts - self.api_ts >= float(c.API_REFRESH_SECONDS) and self.rt.broker is not None:
                self._refresh(now_ts)
                ab = self.api.get(m)
            if ab is not None:
                out.append(tuple(ab[:7]) + (None,))
                self.counts["api"] += 1
                self.next_ts += 60
                continue
            if fb is not None and now_ts >= m + 60 + float(c.API_BAR_WAIT_SECONDS):
                o, h, l, cl, v, buy, sell, _n = fb          # feed bar without volume: price only
                out.append((day_int(dt.date()), mm, o, h, l, cl, v, buy - sell))
                self.counts["feed"] += 1
                self.next_ts += 60
                continue
            if now_ts >= m + 60 + float(c.API_BAR_WAIT_SECONDS):
                self.counts["skipped"] += 1
                rtlog.warning("No 1-minute bar for %s at %s from the feed or the history API: skipped",
                              self.contract.label(), mhhmm(mm))
                self.next_ts += 60
                continue
            break
        return out


# ----------------------------------------------------------------------------- runtime
class Runtime:
    def __init__(self, cfg, charges_kind):
        self.cfg = cfg
        c = cfg
        self.clock = Clock()
        self.cal = Calendar(c.HOLIDAYS)
        self.client_id = resolve_var(c.CLIENT_ID)
        self.token = resolve_var(c.ACCESS_TOKEN)
        self.token_exp = token_expiry(self.token) if self.token else None
        self.token_dead = ""           # why this run's access token stopped working ('' while it works)
        dv = as_bool(c.DRY_RUN_VAR)
        self.dry = bool(c.DRY_RUN) or dv is True
        self.var_trading = as_bool(c.TRADING_ENABLED_VAR)
        self.kill_url = resolve_var(c.KILL_SWITCH_URL_VAR)
        self.url_enabled = True
        self.dhan_ks_active = False
        self.ks_refreshed = 0.0
        self.live = LiveState(self.clock)
        self.broker = None
        self.master = None
        self.om = None
        self.feed = None
        self.positions = {}
        self.charges = charge_model(charges_kind)
        self.risk = DayRisk(c.DAILY_LOSS_CAP, c.MAX_ENTRIES_PER_DAY, c.MAX_OPEN_POSITIONS,
                            60.0 * float(c.COOLDOWN_MINUTES), self.charges)
        self.stop_flag = False
        self.today = self.clock.now().date()
        self.session_start = to_minute(c.SESSION_START)
        self.session_end = self.session_end_minute(self.today)
        self.squareoff = to_minute(c.SQUARE_OFF_TIME)
        self.eod_minute = to_minute(c.EOD_SUMMARY_TIME)
        self.eod_done = False
        self.last_health = 0.0
        self.closed_checked = False
        self.last_exit_try = {}
        self.last_rest_quote = {}
        self.last_pos_check = 0.0
        self.notes = []                # end-of-day report lines from the strategy
        self.live_from_ts = 0.0        # decisions are taken on candles that close after this (set at start)

    # ------------------------------------------------------------------ hooks
    def session_end_minute(self, d):
        return to_minute(self.cfg.SESSION_END)

    def master_keep(self, df):
        raise NotImplementedError

    def setup_instruments(self):
        raise NotImplementedError

    def warmup(self):
        return True

    def on_minute(self, b):
        pass

    def exit_reason(self, pos, ts, ltp):
        return ""

    def max_hold_minutes(self):
        """Longest a position stays open (its time stop); None when it is held until the square-off."""
        return None

    def adopt_plan(self, pos):
        return None, None

    def units_for(self, contract, order_qty):
        return int(order_qty)

    def eod_extra(self):
        return []

    def replay(self, days):
        rtlog.warning("This strategy has no replay mode")

    def banner(self):
        return []

    # ------------------------------------------------------------------ time
    def epoch_at(self, minute, d=None):
        d = d or self.today
        return epoch_from_ist(datetime(d.year, d.month, d.day)) + 60 * int(minute)

    def minute_now(self):
        return minute_of(self.clock.now())

    def market_open(self):
        m = self.minute_now()
        return self.session_start <= m < self.session_end

    # ----------------------------------------------------------------- start
    def log_banner(self):
        c = self.cfg
        rtlog.info("=" * 78)
        rtlog.info("%s | %s | mode=%s", c.STRATEGY_NAME, self.today,
                   "DRY_RUN (paper: no orders are sent)" if self.dry else "LIVE (real orders)")
        rtlog.info("Variables: TRADING_ENABLED=%s KILL_SWITCH_URL=%s DRY_RUN=%s (file DRY_RUN=%s) CLIENT_ID=%s "
                   "ACCESS_TOKEN=%s", {None: "unset(->enabled)", True: "true", False: "false"}[self.var_trading],
                   "set" if self.kill_url else "unset",
                   {None: "unset", True: "true", False: "false"}[as_bool(c.DRY_RUN_VAR)], c.DRY_RUN,
                   "set" if self.client_id else "MISSING", "set" if self.token else "MISSING")
        if self.token:
            rtlog.info("Access token: %s", self.token_note())
        rtlog.info("Risk: daily loss cap Rs %.0f, max %d entries a day, %d open, cooldown %g min, square-off %s",
                   float(c.DAILY_LOSS_CAP), int(c.MAX_ENTRIES_PER_DAY), int(c.MAX_OPEN_POSITIONS),
                   float(c.COOLDOWN_MINUTES), c.SQUARE_OFF_TIME)
        for line in self.banner():
            rtlog.info(line)

    def connect(self):
        """Dhan client, API check, clock check, instrument master. False when the run cannot go on."""
        c = self.cfg
        if not self.client_id or not self.token:
            rtlog.critical("CLIENT_ID / ACCESS_TOKEN not available. On Dhan Cloud they are filled in when the run "
                           "starts; for local runs see README. Stopping.")
            return False
        try:
            from dhanhq import DhanContext, dhanhq
        except ImportError:
            rtlog.critical("The installed dhanhq package is too old (it has no DhanContext). In the strategy's "
                           "Dependencies (PIP) tab add: dhanhq==2.3.0 pandas==2.3.3 numpy==2.3.5 requests==2.34.2 "
                           "websockets==15.0.1, then deploy again. Stopping.")
            return False
        self.broker = Broker(dhanhq(DhanContext(self.client_id, self.token)), c, now=self.clock.ts)
        r = self.broker.fund_limits()
        if not r.ok:
            rtlog.critical("Dhan API check failed: %s", r.short())
            if r.kind == "auth":
                rtlog.critical("The access token is expired or invalid. Dhan Cloud renews it when you log in to "
                               "Dhan Cloud: log in, then start the strategy again. Stopping.")
                return False
        else:
            rtlog.info("Funds: available=%s", fmt(self.available_funds(r.data)))
        skew = self.clock.calibrate(self.broker.last_http_date)
        if skew is not None:
            rtlog.info("Clock vs Dhan server: %+.1fs%s", skew, " (corrected)" if self.clock.offset else "")
        df = download_master(c.INSTRUMENT_MASTER_URL, self.master_keep)
        self.master = InstrumentMaster(df)
        rtlog.info("Instrument master: %d rows kept", len(df))
        self.om = OrderManager(self.broker, c, self.clock, self.live, self.dry, c.TAG_PREFIX)
        return True

    @staticmethod
    def available_funds(funds):
        if not isinstance(funds, dict):
            return None
        for k in ("availabelBalance", "availableBalance", "available_balance"):
            if k in funds:
                try:
                    return float(funds[k])
                except (TypeError, ValueError):
                    return None
        return None

    def start(self):
        c = self.cfg
        self.log_banner()
        if not self.cal.is_trading_day(self.today):
            rtlog.info("Market closed today (weekend / holiday list). Nothing to do.")
            return False
        if self.minute_now() >= self.session_end:
            rtlog.info("Market already closed for the day. Nothing to do.")
            return False
        if not self.connect():
            return False
        self.live.session_open_ts = self.epoch_at(self.session_start)
        if not self.setup_instruments():
            return False
        self.start_feed()
        if not self.warmup():
            rtlog.critical("Warm-up failed: stopping.")
            return False
        self.live_from_ts = self.clock.ts()
        if not self.dry:
            self.rebuild_state()
        self.check_kill_switches(at_start=True)
        cut = self.token_entry_cutoff()
        if cut is not None:
            rtlog.warning("ACCESS TOKEN expires at %s, before this run's square-off at %s. %s. To avoid this, log in "
                          "to Dhan Cloud before the strategy starts: Dhan Cloud renews the token at that login.",
                          hhmm_of(self.token_exp), self.cfg.SQUARE_OFF_TIME,
                          "New entries stop at %s, so that a position can still be closed in time" % hhmm_of(cut)
                          if cut > self.clock.ts() else "No new entry today: a position could not be closed in time")
            if cut <= self.clock.ts() and not self.positions:
                rtlog.info("Nothing to do today with this token: stopping to save credits")
                return False
        return True

    # ------------------------------------------------------------ access token
    def token_note(self):
        if not self.token_exp:
            return "expiry not readable from the token (Dhan tokens last at most 24 hours)"
        left = (self.token_exp - self.clock.ts()) / 3600.0
        when = ist_from_epoch(self.token_exp).strftime("%a %d %b %H:%M IST")
        if left <= 0:
            return "EXPIRED at %s" % when
        return "valid until %s (%.1f h left)" % (when, left)

    def token_entry_cutoff(self):
        """Last moment (epoch s) a new position can be opened and still be closed, by its time stop or the
        square-off, TOKEN_EXIT_MARGIN_SECONDS before the access token expires. None when the expiry is unknown
        or comes after the square-off: then the token limits nothing."""
        if not self.token_exp:
            return None
        latest = self.token_exp - TOKEN_EXIT_MARGIN_SECONDS
        if self.epoch_at(self.squareoff) <= latest:
            return None
        hold = self.max_hold_minutes()
        return latest - 60.0 * float(hold) if hold else 0.0

    def token_dead_reason(self, ts):
        """Why this run's access token no longer works ('' while it may still work). Dhan Cloud fills the token in
        when a run starts, so a running strategy cannot get a new one."""
        f = self.live.fatal
        if f in TOKEN_FEED_CODES:
            return "the market feed was closed with reason %s (%s)" % (f, DISCONNECT_REASONS.get(f, ""))
        b = self.broker
        if b is None or not b.auth_streak:
            return ""
        if self.token_exp and ts >= self.token_exp:
            return "it expired at %s and Dhan refuses it" % hhmm_of(self.token_exp)
        if ts - b.auth_streak_since >= AUTH_DEAD_SECONDS:
            return "Dhan has refused it for %.0f s" % (ts - b.auth_streak_since)
        return ""

    def on_token_dead(self, why):
        """Nothing more can be done in this run: say so once, settle what is open and stop (saves credits)."""
        self.token_dead = why
        self.risk.halt("access token no longer valid")
        rtlog.critical("ACCESS TOKEN no longer valid: %s. A running strategy keeps the token it started with, so "
                       "this run can no longer read prices or send orders. Dhan Cloud renews the token when you log "
                       "in: log in before the next run starts.", why)
        for pos in list(self.positions.values()):
            if self.dry:
                px = pos.last_ltp or pos.entry_price
                seen = hhmm_of(pos.last_ltp_ts) if pos.last_ltp_ts else "the entry"
                pos.exit_price, pos.exit_ts = px, self.clock.ts()
                self.on_closed(pos, "access token expired: booked at the last price seen (%.2f at %s), not a real "
                                    "exit" % (px, seen))
            else:
                rtlog.critical("OPEN POSITION %s %s qty=%d @ %.2f: close it yourself in the Dhan app. Its exchange "
                               "stop order %s stays until then; Dhan's intraday auto square-off is the last resort.",
                               pos.side, pos.contract.label(), pos.order_qty, pos.entry_price,
                               pos.sl_order_id or "(none)")
        rtlog.warning("Stopping now: nothing more can be done with this token")
        self.stop_flag = True

    def start_feed(self):
        c = self.cfg
        self.feed = MarketFeed(self.client_id, self.token, self.live, c.WS_STALE_SECONDS, self.market_open)
        for seg, sid, mode in self.subscriptions():
            self.feed.subscribe(seg, sid, mode)
        self.feed.start()

    def subscriptions(self):
        """[(segment, security_id, request type)] subscribed at start (the strategy registers them in
        setup_instruments)."""
        return []

    def subscribe(self, contract, mode=REQ_FULL, bars=False, tape=False):
        self.live.register(contract.security_id, contract.segment, bars=bars, tape=tape)
        if self.feed is not None:
            self.feed.subscribe(contract.segment, contract.security_id, mode)

    # ------------------------------------------------------------- restart
    @staticmethod
    def _order_ts(o):
        for k in ("exchangeTime", "updateTime", "createTime"):
            s = str(o.get(k) or "")
            try:
                return epoch_from_ist(datetime.strptime(s[:19], "%Y-%m-%d %H:%M:%S"))
            except ValueError:
                continue
        return 0.0

    @staticmethod
    def _filled(o):
        try:
            return int(float(o.get("filledQty") or 0))
        except (TypeError, ValueError):
            return 0

    def rebuild_state(self):
        """After a restart: today's entries, charges, last exit and open positions from the order book."""
        c = self.cfg
        r = self.broker.order_list()
        if not r.ok:
            rtlog.error("Order book unavailable for the restart check: %s", r.short())
            return
        ours = [o for o in (r.data or []) if str(o.get("correlationId") or "").startswith(c.TAG_PREFIX + "-")]

        def kind(o):
            parts = str(o.get("correlationId")).split("-")
            return parts[1][:1] if len(parts) > 1 and parts[1] else ""

        def num(o):
            parts = str(o.get("correlationId")).split("-")
            try:
                return int(parts[1][1:])
            except (IndexError, ValueError):
                return 0

        entries = [o for o in ours if kind(o) == "E" and self._filled(o) > 0]
        self.risk.entries = len({num(o) for o in entries})
        net = {}
        for o in ours:
            q = self._filled(o)
            if q <= 0:
                continue
            side = str(o.get("transactionType"))
            sid = str(o.get("securityId"))
            net[sid] = net.get(sid, 0) + (q if side == "BUY" else -q)
            self.risk.charges += self.charges.order(side, q * float(o.get("averageTradedPrice") or 0)
                                                    * self._units_per_order_unit(o))
            if kind(o) in ("S", "X"):
                self.risk.last_exit_ts = max(self.risk.last_exit_ts, self._order_ts(o))
        pr = self.broker.positions()
        if pr.ok:
            for p in pr.data or []:
                if str(p.get("securityId")) in net:
                    try:
                        self.risk.realized_gross += float(p.get("realizedProfit") or 0)
                    except (TypeError, ValueError):
                        pass
        rtlog.info("RESTART CHECK: entries today=%d, realised gross=%.2f, est. charges=%.2f, last exit=%s, "
                   "open=%s", self.risk.entries, self.risk.realized_gross, self.risk.charges,
                   ist_from_epoch(self.risk.last_exit_ts).strftime("%H:%M:%S") if self.risk.last_exit_ts else "-",
                   {k: v for k, v in net.items() if v} or "none")
        for sid, q in net.items():
            if q:
                self.adopt(sid, q, [o for o in ours if str(o.get("securityId")) == sid], num)
        if self.risk.loss_cap_hit():
            self.risk.halt("daily loss cap already reached before the restart")

    def _units_per_order_unit(self, o):
        seg = str(o.get("exchangeSegment") or "")
        if seg == "MCX_COMM":
            return float(self.units_for(None, 1))
        return 1.0

    def adopt(self, sid, signed_qty, mine, num):
        exch = "MCX" if any(str(o.get("exchangeSegment")) == "MCX_COMM" for o in mine) else "NSE"
        contract = self.master.by_security(sid, exch)
        if contract is None:
            rtlog.error("Open position in security %s is not in the instrument master: not adopted", sid)
            return
        side = "BUY" if signed_qty > 0 else "SELL"
        opening = [o for o in mine if str(o.get("transactionType")) == side and self._filled(o) > 0]
        qty = abs(signed_qty)
        px = 0.0
        if opening:
            tot = sum(self._filled(o) for o in opening)
            px = sum(self._filled(o) * float(o.get("averageTradedPrice") or 0) for o in opening) / max(1, tot)
        no = max([num(o) for o in mine] or [self.risk.entries or 1])
        ts = max([self._order_ts(o) for o in opening] or [self.clock.ts()])
        pos = Position(no, self.adopt_key(contract), contract, side, qty, self.units_for(contract, qty), px, ts)
        pos.adopted = True
        live_sl = [o for o in mine if str(o.get("transactionType")) == pos.exit_side
                   and o.get("orderStatus") in ("PENDING", "TRIGGERED", "TRANSIT", "PART_TRADED")
                   and o.get("orderType") in ("STOP_LOSS", "STOP_LOSS_MARKET")]
        stop, target = self.adopt_plan(pos)
        pos.target = target
        if live_sl:
            o = sorted(live_sl, key=self._order_ts)[-1]
            pos.sl_order_id = str(o.get("orderId"))
            pos.sl_trigger = float(o.get("triggerPrice") or 0)
            pos.sl_limit = float(o.get("price") or 0)
            rtlog.info("ADOPTED %s %s qty=%d entry=%.2f with its live stop %s trigger=%.2f", side, contract.label(),
                       qty, px, pos.sl_order_id, pos.sl_trigger)
        else:
            if stop is None:
                self.positions[pos.key] = pos
                self.subscribe(contract)
                self.close_position(pos, "adopted after a restart without a stop and no stop could be set")
                return
            pos.sl_trigger = stop
            res = self.om.place_stop(pos)
            rtlog.warning("ADOPTED %s %s qty=%d entry=%.2f without a live stop -> placed stop %.2f: %s", side,
                          contract.label(), qty, px, stop, res)
            if res != "OK":
                self.positions[pos.key] = pos
                self.subscribe(contract)
                self.close_position(pos, "no exchange stop possible after the restart (%s)" % res)
                return
        self.positions[pos.key] = pos
        self.subscribe(contract)

    def adopt_key(self, contract):
        return contract.underlying or contract.symbol

    # ------------------------------------------------------------------ loop
    def loop(self):
        c = self.cfg
        nb = (math.floor(self.clock.ts() / 60.0) + 1) * 60
        while not self.stop_flag:
            ts = self.clock.ts()
            now = self.clock.now()
            try:
                for pos in list(self.positions.values()):
                    self.manage_position(pos, ts, now)
                if nb - float(c.KILL_SWITCH_REFRESH_LEAD_SECONDS) <= ts < nb and self.ks_refreshed < nb - 60:
                    self.refresh_kill_switches()
                if ts >= nb + float(c.EVAL_DELAY_SECONDS):
                    b, nb = nb, (math.floor(ts / 60.0) + 1) * 60
                    if ts - b < 45:
                        self.on_minute(b)
                    else:
                        rtlog.warning("Minute %s handled late (%.0f s)", ist_from_epoch(b).strftime("%H:%M"), ts - b)
                        self.on_minute(b)
                self.periodic(ts, now)
            except Exception as e:
                rtlog.exception("Loop error (continuing): %s", e)
                time.sleep(1.0)
            mn = minute_of(now)
            if mn >= self.eod_minute and not self.eod_done and not self.positions:
                self.eod_summary()
                break
            if mn >= self.session_end:
                break
            time.sleep(float(c.LOOP_SLEEP_SECONDS))
        if not self.eod_done:
            self.eod_summary()

    def periodic(self, ts, now):
        c = self.cfg
        if ts - self.last_health >= 300:
            self.last_health = ts
            mtm = sum(p.mtm(p.last_ltp) for p in self.positions.values() if p.last_ltp)
            rtlog.info("HEALTH feed=%s ltt_offset=%s positions=%s day net=%+.0f%s api calls %s %s",
                       "up" if self.live.connected else "DOWN", self.live.ltt_offset,
                       ",".join(self.positions) or "none", self.risk.realized_net(),
                       " (open %+.0f)" % mtm if self.positions else "",
                       self.broker.calls if self.broker else {}, self.health_extra())
        if (not self.closed_checked and minute_of(now) >= to_minute(c.NO_DATA_CLOSED_AFTER)
                and ts - self.live_from_ts >= NO_DATA_GRACE_SECONDS):
            # (a start after NO_DATA_CLOSED_AFTER, e.g. a restart, first gives the feed NO_DATA_GRACE_SECONDS)
            self.closed_checked = True
            if not self.data_seen_today():
                rtlog.warning("No market data by %s: treating the market as closed today.", c.NO_DATA_CLOSED_AFTER)
                self.stop_flag = True
        if not self.token_dead:
            why = self.token_dead_reason(ts)
            if why:
                self.on_token_dead(why)
                return
        if self.live.fatal and not self.risk.halted:
            self.risk.halt("market feed fatal disconnect %s" % self.live.fatal)
        if self.broker is not None and self.broker.auth_failed and not self.risk.halted:
            self.risk.halt("Dhan authentication failed (token expired?)")

    def health_extra(self):
        return ""

    def stop_if_done(self, minute, entry_end):
        """Flat with no entry possible today (the day's entries made, trading halted, or the entry window over):
        stop early to save Dhan Cloud credits. The EOD report is written on the way out."""
        c = self.cfg
        if self.positions or self.stop_flag:
            return
        if self.risk.entries >= int(c.MAX_ENTRIES_PER_DAY):
            why = "entries used up (%d of %d)" % (self.risk.entries, int(c.MAX_ENTRIES_PER_DAY))
        elif self.risk.halted:
            why = "trading halted: %s" % self.risk.halt_reason
        elif minute >= entry_end + int(c.CANDLE_MINUTES) + 1:      # (the last candle and any late bar are in)
            why = "entry window over at %s" % c.ENTRY_END
        elif self.past_token_cutoff(self.clock.ts()):
            why = "the access token expires at %s, too soon to close a new position" % hhmm_of(self.token_exp)
        else:
            return
        rtlog.info("Nothing more to do today (%s; no open position): stopping early to save credits", why)
        self.stop_flag = True

    def data_seen_today(self):
        return any(it.packets for it in self.live.inst.values())

    # ---------------------------------------------------------------- entries
    def entry_gate(self, ts):
        """'' when a new entry is allowed now, else the reason it is not."""
        enabled, why = self.kill_switch_state()
        if not enabled:
            return "kill switch: %s" % why
        block = self.risk.entry_block_reason(ts, len(self.positions))
        if not block and self.past_token_cutoff(ts):
            block = "the access token expires at %s, too soon to close a new position" % hhmm_of(self.token_exp)
        return block

    def past_token_cutoff(self, ts):
        cut = self.token_entry_cutoff()
        return cut is not None and ts > cut

    def margin_ok(self, contract, side, order_qty, price):
        """Live only: Dhan's margin calculator says the account can carry the order (unknown = go ahead)."""
        if self.dry or not bool(self.cfg.CHECK_MARGIN) or self.broker is None:
            return True, ""
        try:
            r = self.broker.call("other", self.broker.dhan.margin_calculator, contract.security_id, contract.segment,
                                 side, int(order_qty), "INTRADAY", float(price), 0, retries=1)
        except AttributeError:
            return True, ""
        if not r.ok or not isinstance(r.data, dict):
            return True, ""
        try:
            short = float(r.data.get("insufficientBalance") or 0)
            need = float(r.data.get("totalMargin") or 0)
        except (TypeError, ValueError):
            return True, ""
        if short > 0:
            return False, "margin needed Rs %.0f, short by Rs %.0f" % (need, short)
        return True, "margin Rs %.0f" % need

    def open_position(self, key, contract, side, order_qty, units, plan_fn, why, meta=None):
        """Enter `side` (BUY / SELL) `order_qty` of `contract` and put its stop on the exchange.
        plan_fn(fill) -> (stop, target, note) or (None, None, reason). Returns the Position or None."""
        c = self.cfg
        ts = self.clock.ts()
        block = self.entry_gate(ts)
        if block:
            rtlog.info("NO ENTRY %s %s: %s", key, contract.label(), block)
            return None
        self.subscribe(contract)
        px, ltp, bid, ask = self.om.entry_price(contract, side)
        if not px:
            rtlog.warning("NO ENTRY %s %s: no price", key, contract.label())
            return None
        if bid and ask and ask > bid:
            spread = 100.0 * (ask - bid) / ((ask + bid) / 2.0)
            if spread > float(c.MAX_SPREAD_PCT):
                rtlog.info("NO ENTRY %s %s: spread %.2f%% > %.2f%% (bid %.2f ask %.2f)", key, contract.label(),
                           spread, float(c.MAX_SPREAD_PCT), bid, ask)
                return None
        stop0, target0, note0 = plan_fn(px)
        if stop0 is None:
            rtlog.info("NO ENTRY %s %s: %s", key, contract.label(), note0)
            return None
        ok, mnote = self.margin_ok(contract, side, order_qty, px)
        if not ok:
            rtlog.warning("NO ENTRY %s %s: %s", key, contract.label(), mnote)
            return None
        no = self.risk.entries + 1
        rtlog.info("ENTRY #%d %s %s %s qty=%d @ %.2f (ltp %s bid %s ask %s) | %s | %s", no, key, side,
                   contract.label(), order_qty, px, fmt(ltp), fmt(bid), fmt(ask), why, note0)
        pos, note = self.om.enter(no, key, contract, side, order_qty, units, px)
        if pos is None:
            rtlog.warning("ENTRY #%d not done: %s", no, note)
            return None
        pos.meta = dict(meta or {})
        # the plan again at the fill, with the same budget as before the entry: plan_fn already counts the
        # round-trip charges, so the entry charge is booked only after it
        stop, target, note2 = plan_fn(pos.entry_price)
        self.risk.entries += 1
        self.risk.charges += self.charges.order(side, pos.entry_price * pos.units)
        self.positions[key] = pos
        if stop is None:
            self.close_position(pos, "no valid stop after the fill (%s)" % note2)
            return pos
        pos.sl_trigger, pos.target = stop, target
        res = self.om.place_stop(pos)
        if res != "OK":
            self.close_position(pos, "exchange stop not placed (%s)" % res)
            return pos
        rtlog.info("POSITION #%d %s %s %s qty=%d (units %d) @ %.2f | %s", pos.no, key, side, contract.label(),
                   pos.order_qty, pos.units, pos.entry_price, note2)
        return pos

    # ---------------------------------------------------------- management
    def position_price(self, pos, ts):
        q = self.live.quote(pos.contract.security_id)
        if q is not None and q[3] <= 5 and q[0]:
            return q[0], q[1], q[2]
        if ts - self.last_rest_quote.get(pos.key, 0.0) >= 3:
            # the feed has nothing fresh: a Market Quote at most every 3 s, without retries (the loop must not wait)
            self.last_rest_quote[pos.key] = ts
            return self.om.quote(pos.contract, retries=0)
        return None, None, None

    def manage_position(self, pos, ts, now):
        c = self.cfg
        if pos.status == "EXITING":
            if ts - self.last_exit_try.get(pos.key, 0.0) >= 10:
                self.close_position(pos, pos.exit_reason or "retry exit")
            return
        ltp, bid, ask = self.position_price(pos, ts)
        if ltp:
            pos.last_ltp, pos.last_ltp_ts = ltp, ts
        # near the stop: within 30 % of the entry-to-stop distance (then the stop order is polled every 0.5 s)
        band = 0.3 * abs(pos.entry_price - pos.sl_trigger) if pos.sl_trigger else 0.0
        near = ltp is not None and band > 0 and ((pos.long and ltp <= pos.sl_trigger + band) or
                                                 (not pos.long and ltp >= pos.sl_trigger - band))
        if ts - pos.last_poll_ts >= (0.5 if near else float(c.STOP_POLL_SECONDS)):
            pos.last_poll_ts = ts
            # (paper: the simulated stop is checked on the price above, so it costs no extra quote call)
            st = self.om.poll_stop(pos, ltp=ltp or pos.last_ltp)
            if st == "STOPPED":
                self.on_closed(pos, "stop-loss hit")
                return
            if st == "TRIGGERED":
                if not pos.triggered_ts:
                    pos.triggered_ts = ts
                    rtlog.warning("Stop %s triggered (ltp %s, limit %.2f): waiting %ss for the fill",
                                  pos.sl_order_id, fmt(ltp), pos.sl_limit, c.STOP_TRIGGER_GRACE_SECONDS)
                elif ts - pos.triggered_ts >= float(c.STOP_TRIGGER_GRACE_SECONDS):
                    self.close_position(pos, "stop-loss triggered, its limit %.2f did not fill" % pos.sl_limit)
                    return
            else:
                pos.triggered_ts = 0.0
            if st == "MISSING":
                net = self.om.net_qty(pos.contract.security_id)
                if net is not None and ((pos.long and net <= 0) or (not pos.long and net >= 0)):
                    self.on_closed(pos, "position closed outside the strategy")
                    return
                rtlog.error("Stop order missing while the position is open: placing it again")
                res = self.om.place_stop(pos)
                if res != "OK":
                    self.close_position(pos, "stop-loss could not be placed again (%s)" % res)
                    return
        if minute_of(now) >= self.squareoff:
            self.close_position(pos, "EOD square-off %s" % c.SQUARE_OFF_TIME)
            return
        enabled, why = self.kill_switch_state()
        if not enabled and bool(c.KILL_SWITCH_EXITS):
            self.close_position(pos, "kill switch: %s" % why)
            return
        why = self.exit_reason(pos, ts, ltp)
        if why:
            self.close_position(pos, why)
            return
        if ltp:
            mtm = sum(p.mtm(p.last_ltp) for p in self.positions.values() if p.last_ltp)
            exit_ch = sum(self.charges.order(p.exit_side, p.last_ltp * p.units) for p in self.positions.values()
                          if p.last_ltp)
            if self.risk.loss_cap_hit(mtm, exit_ch):
                self.risk.halt("daily loss cap Rs %.0f hit (realised %+.0f, open %+.0f)"
                               % (float(c.DAILY_LOSS_CAP), self.risk.realized_net(), mtm))
                for p in list(self.positions.values()):
                    self.close_position(p, "daily loss cap")
                return
        if not self.dry and ts - self.last_pos_check >= float(c.POSITION_RECONCILE_SECONDS):
            self.last_pos_check = ts
            net = self.om.net_qty(pos.contract.security_id)
            if net is not None and ((pos.long and net <= 0) or (not pos.long and net >= 0)) and \
                    self.positions.get(pos.key) is pos:
                st = self.om.poll_stop(pos)
                self.on_closed(pos, "stop-loss hit" if st == "STOPPED" else "position closed outside the strategy")

    def close_position(self, pos, reason):
        if self.positions.get(pos.key) is not pos:
            return
        self.last_exit_try[pos.key] = self.clock.ts()
        if self.om.exit(pos, reason):
            self.on_closed(pos, reason)
        else:
            pos.status = "EXITING"
            pos.exit_reason = reason
            rtlog.critical("EXIT FAILED for %s (%s): retrying every 10 s; the exchange stop stays as protection",
                           pos.contract.label(), reason)

    def on_closed(self, pos, reason):
        if self.positions.get(pos.key) is not pos:
            return
        self.om.cancel_stop(pos)
        px = pos.exit_price
        if not px:
            ltp, bid, ask = self.om.quote(pos.contract)
            px = (bid if pos.long else ask) or ltp or pos.sl_trigger
        gross = pos.mtm(px)
        ch_exit = self.charges.order(pos.exit_side, px * pos.units)
        ch_entry = self.charges.order(pos.side, pos.entry_price * pos.units)
        self.risk.realized_gross += gross
        self.risk.charges += ch_exit
        self.risk.last_exit_ts = pos.exit_ts or self.clock.ts()
        rec = TradeRecord(pos.no, pos.key, pos.contract.label(), pos.side, pos.units,
                          ist_from_epoch(pos.entry_ts).strftime("%H:%M:%S"), pos.entry_price,
                          ist_from_epoch(self.risk.last_exit_ts).strftime("%H:%M:%S"), px, reason, gross,
                          ch_entry + ch_exit, pos.meta.get("note", ""))
        self.risk.trades.append(rec)
        del self.positions[pos.key]
        rtlog.info("TRADE CLOSED #%d %s %s %s units=%d entry=%.2f exit=%.2f gross=%+.2f charges=%.2f net=%+.2f | "
                   "day net=%+.2f | %s", rec.no, rec.key, rec.side, rec.symbol, rec.units, rec.entry_price, px,
                   gross, rec.charges, rec.net, self.risk.realized_net(), reason)
        if self.risk.loss_cap_hit():
            self.risk.halt("daily loss cap reached")

    # ----------------------------------------------------------- kill switches
    def refresh_kill_switches(self):
        """Network part of the kill switches (run a few seconds before each minute, never on the hot path)."""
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
                        rtlog.warning("KILL_SWITCH_URL -> trading %s", "ENABLED" if val else "DISABLED")
                    if val is not None:
                        self.url_enabled = val
                    else:
                        rtlog.warning("KILL_SWITCH_URL: unrecognised content (keeping the last state: %s)",
                                      self.url_enabled)
                else:
                    rtlog.warning("KILL_SWITCH_URL HTTP %s (keeping the last state: %s)", rr.status_code,
                                  self.url_enabled)
            except requests.RequestException as e:
                rtlog.warning("KILL_SWITCH_URL unreachable (%s); keeping the last state: %s", type(e).__name__,
                              self.url_enabled)
        if bool(c.CHECK_DHAN_KILL_SWITCH) and self.broker is not None and not self.dry:
            r = self.broker.kill_switch_status()
            if r.ok and isinstance(r.data, dict):
                active = str(r.data.get("killSwitchStatus", "")).upper() in ("ACTIVE", "ACTIVATE", "ACTIVATED")
                if active != self.dhan_ks_active:
                    rtlog.warning("Dhan account kill switch is %s", "ACTIVE" if active else "inactive")
                self.dhan_ks_active = active

    def kill_switch_state(self):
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
            rtlog.warning("Kill switch (%s): no new entries%s.", why,
                          "; open positions are closed" if bool(self.cfg.KILL_SWITCH_EXITS) else "")
        return enabled, why

    # --------------------------------------------------------------- EOD
    def eod_summary(self):
        self.eod_done = True
        rk = self.risk
        rtlog.info("=" * 78)
        rtlog.info("EOD SUMMARY %s %s (%s)", self.cfg.STRATEGY_NAME, self.today, "DRY_RUN" if self.dry else "LIVE")
        if not rk.trades:
            rtlog.info("Trades: none")
        for t in rk.trades:
            rtlog.info("Trade #%d %s %s %s units=%d in %s @ %.2f out %s @ %.2f | gross %+.2f charges %.2f net %+.2f "
                       "| %s", t.no, t.key, t.side, t.symbol, t.units, t.entry_time, t.entry_price, t.exit_time,
                       t.exit_price, t.gross, t.charges, t.net, t.reason)
        rtlog.info("Entries %d | realised gross %+.2f | est. charges %.2f | net %+.2f | halted: %s", rk.entries,
                   rk.realized_gross, rk.charges, rk.realized_net(), rk.halt_reason or "no")
        if rk.trades:
            won = [t for t in rk.trades if t.net > 0]
            lost = [t for t in rk.trades if t.net <= 0]
            rtlog.info("Won %d of %d after charges (avg win %s, avg loss %s)", len(won), len(rk.trades),
                       fmt(sum(t.net for t in won) / len(won)) if won else "-",
                       fmt(sum(t.net for t in lost) / len(lost)) if lost else "-")
        for line in self.eod_extra():
            rtlog.info(line)
        for pos in self.positions.values():
            rtlog.warning("Position still open at the EOD report: %s (exchange stop %s)", pos.contract.label(),
                          pos.sl_order_id)
        rtlog.info("=" * 78)

    def shutdown(self):
        if self.feed is not None:
            self.feed.stop()
        for pos in self.positions.values():
            rtlog.warning("Stopping with an open position %s; its exchange stop-loss order stays live.",
                          pos.contract.label())


def run_strategy(cls, defaults, overrides=None):
    setup_logging()
    cfg = build_config(defaults, overrides)
    strat = cls(cfg)

    def on_term(signum, frame):
        rtlog.warning("Signal %s received: stopping after this loop pass", signum)
        strat.stop_flag = True

    try:
        signal.signal(signal.SIGTERM, on_term)
    except (ValueError, OSError):
        pass
    try:
        if int(cfg.REPLAY_DAYS) > 0:
            strat.log_banner()
            if strat.connect():
                strat.replay(int(cfg.REPLAY_DAYS))
        elif strat.start():
            strat.loop()
    except KeyboardInterrupt:
        rtlog.warning("Interrupted")
    except Exception as e:
        rtlog.exception("Fatal error: %s", e)
    finally:
        strat.shutdown()
        rtlog.info("Strategy process finished.")
    return strat


def day_bounds(d):
    """(epoch of 00:00 IST, epoch of the next day's 00:00 IST) of date d."""
    t0 = epoch_from_ist(datetime(d.year, d.month, d.day))
    return t0, t0 + 86400


def days_back(cal, d, n):
    """The trading day n trading days before d."""
    x = d
    for _ in range(int(n)):
        x = cal.prev_trading_day(x)
    return x


def calendar_span(cal, d, n):
    """Calendar days to go back from d to cover n trading days (plus a margin for holidays)."""
    return (d - days_back(cal, d, n)).days + 3


# =============================================================================
# module: overnight_breakout.py (strategy)
# =============================================================================

import logging
import math
from datetime import timedelta


log = logging.getLogger("ofs.overnight")

RIGHTS = ("CE", "PE")
LEG_NO = {"CE": 1, "PE": 2}            # order numbers of today's legs (correlation ids E1 / S1 / X1 ...)
CARRY_NO = {"CE": 8, "PE": 9}          # ... and of positions carried in from the previous day
LATE_SELECT_MINUTES = 5                # paper: no 09:19 bar by 09:25 -> select on the latest bar instead
FEED_FRESH_SECONDS = 30.0              # a feed price this recent is used as is (the option had no trade since)
REST_QUOTE_EVERY_SECONDS = 10.0        # otherwise a Market Quote at most this often (1 / s for the whole account)


# ----------------------------------------------------------------------------- pure rules (live, paper, replay)
def closest_in_band(prices, target, lo, hi):
    """(strike, price) of {strike: price} closest to target within [lo, hi] (ties: the cheaper one), or None."""
    best = None
    for k, p in prices.items():
        if p is None or not (lo <= p <= hi):
            continue
        key = (abs(p - target), p, k)
        if best is None or key < best[0]:
            best = (key, k, p)
    return (best[1], best[2]) if best is not None else None


def walk_strikes(price_of, atm, step, right, lo, hi, max_steps=30):
    """{strike: price} of the strikes needed to find the one closest to a target in [lo, hi]: from the ATM strike
    out of the money until the premium falls below lo, and into the money while it stays at or below hi.
    price_of(strike) -> premium or None (no data). Premiums fall as strikes go out of the money."""
    otm = step if right == "CE" else -step
    seen = {}

    def p(k):
        k = round(k, 2)
        if k not in seen:
            seen[k] = price_of(k)
        return seen[k]
    k, misses = atm, 0
    for _ in range(int(max_steps)):
        v = p(k)
        if v is None:
            misses += 1
            if misses >= 3:
                break
        else:
            misses = 0
            if v < lo:
                break
        k += otm
    v0 = p(atm)
    if v0 is not None and v0 <= hi:
        k = atm - otm
        for _ in range(int(max_steps)):
            v = p(k)
            if v is None or v > hi:
                break
            k -= otm
    return seen


def breakout_levels(ref, breakout_pct, buffer_pct, tick):
    """(trigger, limit) of the buy-stop: trigger breakout_pct % above ref, limit buffer_pct % above the trigger."""
    trigger = tick_round(ref * (1.0 + float(breakout_pct) / 100.0), tick, "up")
    limit = tick_round(trigger * (1.0 + float(buffer_pct) / 100.0), tick, "up")
    return trigger, limit


def stop_level(fill, stop_pct, tick):
    return max(tick, tick_round(fill * (1.0 - float(stop_pct) / 100.0), tick, "down"))


def price_before(bars, minute):
    """Close of the last 1-minute bar starting before `minute` ({minute: (o, h, l, c)}), or None."""
    ks = [m for m in bars if m < minute]
    return bars[max(ks)][3] if ks else None


def simulate_leg(bars, start, end_entry, end_day, trigger, limit, stop_pct, tick, slip=None):
    """One side's day on its option's 1-minute bars {minute: (o, h, l, c)} from minute `start`:
    the buy-stop triggers on the first bar whose high reaches the trigger (filled at the trigger, at the open if
    it opened above it, never above the limit), entries only on bars before end_entry; then the stop (stop_pct %
    below the fill) is checked on every bar to end_day (a bar opening below it exits at its open).
    slip(price, buying) -> price after slippage (None: none). Returns a dict with status 'no trigger',
    'no fill' (triggered, never back at the limit), 'stopped' or 'open' (held at the end), and the prices."""
    slip = slip or (lambda px, buying: px)
    out = {"status": "no trigger", "fill": None, "fill_min": None, "stop": None, "exit": None, "exit_min": None,
           "close": None, "close_min": None, "trig_min": None}
    mins = sorted(m for m in bars if start <= m < end_day)
    state = "armed"
    for m in mins:
        o, h, l, c = bars[m]
        if state in ("armed", "triggered"):
            if m >= end_entry:
                break
            px = None
            if state == "armed" and h >= trigger:
                state = "triggered"
                out["trig_min"] = m
                first = max(trigger, o)
                if first <= limit:
                    px = first
                elif l <= limit:
                    px = limit
            elif state == "triggered" and l <= limit:
                px = min(limit, o)
            if px is None:
                continue
            fill = slip(px, True)
            out.update({"status": "open", "fill": fill, "fill_min": m, "stop": stop_level(fill, stop_pct, tick)})
            state = "held"
            if c <= out["stop"]:                 # (within the fill's own minute only a close below the stop counts)
                out.update({"status": "stopped", "exit": slip(out["stop"], False), "exit_min": m})
                return out
            continue
        if state == "held":
            st = out["stop"]
            if o <= st or l <= st:
                px = o if o <= st else st
                out.update({"status": "stopped", "exit": slip(px, False), "exit_min": m})
                return out
    if state == "triggered":
        out["status"] = "no fill"
    if state == "held" and mins:
        last = max(m for m in mins if m >= out["fill_min"])
        out["close"], out["close_min"] = bars[last][3], last
    return out


def settle_next_day(bars, stop, exit_min, slip=None):
    """The carried position on the next day's bars {minute: (o, h, l, c)}: (exit price, minute, reason) or None
    without data. Exits at the open if it opens at or below the stop, at the stop if a bar before exit_min reaches
    it, else at the open of the exit_min bar (or the last close before it)."""
    slip = slip or (lambda px, buying: px)
    mins = sorted(bars)
    if not mins:
        return None
    for i, m in enumerate(mins):
        if m >= exit_min:
            return slip(bars[m][0], False), m, "next-day exit %s" % mhhmm(exit_min)
        o, h, l, c = bars[m]
        if o <= stop:
            return slip(o, False), m, "opened %s below the stop %.2f" % ("at the open" if i == 0 else "a minute",
                                                                         stop)
        if l <= stop:
            return slip(stop, False), m, "stop-loss hit the next morning"
    last = mins[-1]
    return slip(bars[last][3], False), last + 1, "next-day exit (last price before %s)" % mhhmm(exit_min)


# ----------------------------------------------------------------------------- premiums from Dhan's history
class PremiumHistory:
    """1-minute bars of the index and its options, from Dhan's history: listed contracts from the intraday API
    by security id; expired ones (replay) from the expired-options API, whose series are relative to each
    minute's ATM strike ("ATM", "ATM+1", ...) and are followed by strike."""

    def __init__(self, rt, und, spot, listed, step, first_day=None):
        self.rt, self.und, self.spot, self.listed, self.step = rt, und, spot, sorted(listed), float(step)
        self.calls = 0
        self.cache = {}
        self.missing = {}
        self.sign = None
        self.checks = []
        kind, wd = expiry_pattern(self.listed) if self.listed else ("WEEK", 1)
        self.kind = kind
        past = []
        if first_day is not None:
            past = past_expiries("WEEK" if kind == "WEEK" else "MONTH", wd, first_day - timedelta(days=7),
                                 rt.today, rt.cal)
        self.expiries = sorted(set([e for e in past if e < rt.today] + self.listed))

    def miss(self, why):
        self.missing[why] = self.missing.get(why, 0) + 1

    def _get(self, key, fn):
        if key in self.cache:
            return self.cache[key]
        if self.calls >= int(self.rt.cfg.REPLAY_MAX_OPTION_CALLS):
            self.miss("history call limit reached")
            return None
        self.calls += 1
        try:
            val = fn()
        except Exception as e:
            log.warning("history error %s: %s", type(e).__name__, str(e)[:200])
            val = None
        self.cache[key] = val
        return val

    def expiry_for(self, d):
        return choose_expiry(self.expiries, d, int(self.rt.cfg.OPTION_MIN_DAYS_TO_EXPIRY))

    def spot_bars(self, d, now_ts=None):
        def fetch():
            bars, res = fetch_bars(self.rt.broker, self.spot, d, d, now_ts)
            if not bars and res is not None and not res.ok:
                log.warning("%s index history %s: %s", self.und, d, res.short())
            return {b[1]: (b[2], b[3], b[4], b[5]) for b in bars if b[0] == day_int(d)}
        if now_ts is not None:                     # today, up to now: not cached
            return fetch()
        return self._get(("spot", d), fetch) or {}

    def preload_spot(self, d0, d1):
        bars, _ = fetch_bars(self.rt.broker, self.spot, d0, d1, None)
        days = {}
        for b in bars:
            days.setdefault(b[0], {})[b[1]] = (b[2], b[3], b[4], b[5])
        for k, v in days.items():
            self.cache[("spot", int_day(k))] = v
        return {int_day(k): v for k, v in days.items()}

    def bars(self, d, expiry, strike, right, now_ts=None):
        """{minute: (o, h, l, c)} of the option on day d (None: no data)."""
        if expiry >= self.rt.today and expiry in self.listed:
            con = self.rt.master.option(self.und, expiry, strike, right)
            if con is None:
                self.miss("contract not in the instrument master")
                return None

            def fetch():
                bars, res = fetch_bars(self.rt.broker, con, d, d, now_ts)
                if not bars and res is not None and not res.ok:
                    log.warning("history %s %s: %s", con.label(), d, res.short())
                return {b[1]: (b[2], b[3], b[4], b[5]) for b in bars if b[0] == day_int(d)}
            if now_ts is not None:
                self.calls += 1
                return fetch()
            return self._get(("list", con.security_id, d), fetch)
        return self._expired_bars(d, expiry, strike, right)

    def contract(self, expiry, strike, right):
        return self.rt.master.option(self.und, expiry, strike, right) if expiry in self.listed else None

    # --------------------------------------------------------------- expired options (replay)
    def _expiry_no(self, d, expiry):
        upcoming = [e for e in self.expiries if e >= d]
        if expiry not in upcoming:
            return None
        return upcoming.index(expiry) + int(self.rt.cfg.REPLAY_EXPIRY_CODE_NEAREST)

    def _rolling(self, d, exp_no, label, right):
        def fetch():
            r = self.rt.broker.rolling_option(self.spot.security_id, "NSE_FNO", "OPTIDX",
                                              "WEEK" if self.kind == "WEEK" else "MONTH", exp_no, label,
                                              "CALL" if right == "CE" else "PUT", d.isoformat(),
                                              (d + timedelta(days=1)).isoformat())
            if not r.ok:
                log.debug("expired options %s %s %s exp_no %d: %s", d, label, right, exp_no, r.short())
                return None
            ser = parse_rolling(r.data, right)
            if ser is None:
                return None
            out = {}
            for i in range(len(ser["ts"])):
                if int(ser["day"][i]) == day_int(d):
                    out[int(ser["minute"][i])] = (float(ser["open"][i]), float(ser["high"][i]),
                                                  float(ser["low"][i]), float(ser["close"][i]),
                                                  float(ser["strike"][i]), float(ser["iv"][i]),
                                                  float(ser["spot"][i]))
            return out
        return self._get(("roll", d, exp_no, label, right), fetch)

    def _learn_sign(self, d, exp_no, right):
        """+1 if "ATM+1" is the next higher strike, -1 if it is the next lower one."""
        if self.sign is not None:
            return self.sign
        a = self._rolling(d, exp_no, "ATM", right) or {}
        b = self._rolling(d, exp_no, "ATM+1", right) or {}
        for m in sorted(set(a) & set(b)):
            diff = b[m][4] - a[m][4]
            if abs(diff) > 1e-6:
                self.sign = 1 if diff > 0 else -1
                log.info("REPLAY expired options: \"ATM+1\" is the next %s strike", "higher" if diff > 0 else "lower")
                return self.sign
        return None

    def _expired_bars(self, d, expiry, strike, right):
        exp_no = self._expiry_no(d, expiry)
        if exp_no is None:
            self.miss("expiry not in the expiry list")
            return None
        atm = self._rolling(d, exp_no, "ATM", right)
        if not atm:
            self.miss("no expired-option data")
            return None
        sign = self._learn_sign(d, exp_no, right) or 1
        need = {}
        for m, v in atm.items():
            j = int(round((strike - v[4]) / self.step))
            need.setdefault(j, []).append(m)
        out = {}
        for j in sorted(need, key=abs):
            if abs(j) > 10:                       # Dhan serves ATM-10 .. ATM+10 at most
                continue
            lab = "ATM" if j == 0 else "ATM%+d" % (j * sign)
            ser = atm if j == 0 else self._rolling(d, exp_no, lab, right)
            for m, v in (ser or {}).items():
                if abs(v[4] - strike) < 1e-6:
                    out.setdefault(m, v[:4])
        self._check(d, expiry, right, atm)
        return out or None

    def _check(self, d, expiry, right, atm):
        """Days to expiry the ATM premium implies (from Dhan's own IV and spot) next to the expiry assumed."""
        if len(self.checks) >= 8 or any(x[0] == d and x[1] == right for x in self.checks):
            return
        m = min(atm, key=lambda x: abs(x - 600))
        o, h, l, cl, k, iv, spot = atm[m]
        if not (iv > 0 and spot > 0 and cl > 0):
            return
        sd_year = spot * iv / 100.0
        x = (spot - k) if right == "CE" else (k - spot)

        def value(t):
            sd = sd_year * math.sqrt(t)
            z = x / sd
            return x * 0.5 * (1.0 + math.erf(z / math.sqrt(2.0))) + sd * math.exp(-0.5 * z * z) / math.sqrt(2 * math.pi)
        lo, hi = 1e-8, 1.0
        if value(hi) < cl or cl <= max(x, 0.0):
            return
        for _ in range(60):
            mid = 0.5 * (lo + hi)
            if value(mid) < cl:
                lo = mid
            else:
                hi = mid
        implied = 0.5 * (lo + hi) * 365.0
        left = (expiry - d).days + (15 * 60 + 30 - m) / 1440.0
        self.checks.append((d, right, expiry, implied, left))

    def log_checks(self):
        if not self.checks:
            return
        gaps = sorted(a - b for _, _, _, a, b in self.checks)
        med = gaps[len(gaps) // 2]
        for d, right, exp, a, b in self.checks:
            log.info("REPLAY expiry check %s %s: premium implies %.1f days to expiry, expiry assumed %s (%.1f days)",
                     d, right, a, exp, b)
        if med > 3.5:
            log.warning("REPLAY expiry check: the expired-option premiums look about an expiry further out than "
                        "assumed (median +%.1f days): try REPLAY_EXPIRY_CODE_NEAREST = 0", med)
        else:
            log.info("REPLAY expiry check: premiums consistent with the expiries assumed (median %+.1f days)", med)


# ----------------------------------------------------------------------------- one side of a day
class Leg:
    """Today's CE or PE: the option picked at 09:20 and its buy-stop."""

    def __init__(self, right):
        self.right = right
        self.no = LEG_NO[right]
        self.status = "wait"         # wait | armed | triggered | filled | skipped | missed | cancelled
        self.note = ""
        self.contract = None
        self.strike = None
        self.ref = None
        self.trigger = None
        self.limit = None
        self.order_id = ""
        self.watch = False           # the strategy watches the price itself (paper, watch mode, or a fallback)
        self.attempts = 0
        self.last_poll = 0.0
        self.last_quote = 0.0
        self.fill = None
        self.fill_ts = 0.0

    @property
    def active(self):
        return self.status in ("armed", "triggered")

    def describe(self):
        if self.contract is None:
            return "%s: %s" % (self.right, self.note or self.status)
        s = "%s %s: 09:20 price %.2f, buy-stop %.2f (limit %.2f)" % (self.right, self.contract.label(), self.ref,
                                                                       self.trigger, self.limit)
        if self.fill:
            s += " -> bought %s @ %.2f" % (hhmm_of(self.fill_ts), self.fill)
        return s + " | %s%s" % (self.status, ": " + self.note if self.note else "")


# ----------------------------------------------------------------------------- the strategy
class OvernightBreakout(Runtime):
    def __init__(self, cfg):
        c = cfg
        # what the shared runtime reads but this strategy fixes: positions are never squared off in the session
        # (they are sold the next morning), at most one entry per side a day
        c.MAX_ENTRIES_PER_DAY = 2
        c.MAX_OPEN_POSITIONS = 4
        c.COOLDOWN_MINUTES = 0
        c.SQUARE_OFF_TIME = "23:59"
        c.EOD_SUMMARY_TIME = c.SESSION_END
        c.CANDLE_MINUTES = 1
        super().__init__(cfg, "NSE_OPT")
        if float(c.DAILY_LOSS_CAP or 0) <= 0:
            self.risk.loss_cap = float("inf")
        self.und = str(c.UNDERLYING).upper()
        self.mode = str(c.BUY_STOP_MODE).lower()
        if self.mode not in ("exchange", "watch"):
            raise ValueError("BUY_STOP_MODE must be exchange or watch (got %r)" % c.BUY_STOP_MODE)
        if not (0 < float(c.PREMIUM_MIN) <= float(c.TARGET_PREMIUM) <= float(c.PREMIUM_MAX)):
            raise ValueError("need 0 < PREMIUM_MIN <= TARGET_PREMIUM <= PREMIUM_MAX")
        if not (0 < float(c.STOP_PCT) < 100):
            raise ValueError("STOP_PCT must be between 0 and 100")
        self.rights = [r for r, on in (("CE", c.TRADE_CE), ("PE", c.TRADE_PE)) if on]
        self.select_min = to_minute(c.SELECT_TIME)
        self.entry_end = to_minute(c.ENTRY_END)
        self.exit_min = to_minute(c.EXIT_TIME)
        self.legs = {r: Leg(r) for r in self.rights}
        self.selected = False
        self.select_tries = 0
        self.next_select_ts = 0.0
        self.carry = []              # positions from the previous day, waiting for the market to open
        self.carry_log = []
        self.spot = None
        self.expiry = None
        self.strikes = []
        self.step = 0.0
        self.lot = 0
        self.hist = None
        self._held = {}              # positions held overnight (the EOD report lists them)

    # ------------------------------------------------------------------ banner
    def log_banner(self):
        c = self.cfg
        rtlog.info("=" * 78)
        rtlog.info("%s | %s | mode=%s", c.STRATEGY_NAME, self.today,
                   "DRY_RUN (paper: no orders are sent)" if self.dry else "LIVE (real orders)")
        rtlog.info("Variables: TRADING_ENABLED=%s KILL_SWITCH_URL=%s DRY_RUN=%s (file DRY_RUN=%s) CLIENT_ID=%s "
                   "ACCESS_TOKEN=%s", {None: "unset(->enabled)", True: "true", False: "false"}[self.var_trading],
                   "set" if self.kill_url else "unset",
                   {None: "unset", True: "true", False: "false"}[as_bool(c.DRY_RUN_VAR)], c.DRY_RUN,
                   "set" if self.client_id else "MISSING", "set" if self.token else "MISSING")
        if self.token:
            rtlog.info("Access token: %s", self.token_note())
        rtlog.info("Rules: at %s pick the %s %s weekly option closest to Rs %g within Rs %g-%g; buy-stop +%g%% "
                   "(%s), stop -%g%% of the buy price, no target; buy-stops until %s; carried overnight (%s) and "
                   "sold the next trading day at %s", c.SELECT_TIME, self.und, "/".join(self.rights),
                   float(c.TARGET_PREMIUM), float(c.PREMIUM_MIN), float(c.PREMIUM_MAX), float(c.BREAKOUT_PCT),
                   "exchange order" if self.mode == "exchange" else "watched", float(c.STOP_PCT), c.ENTRY_END,
                   c.PRODUCT_TYPE, c.EXIT_TIME)
        rtlog.info("Risk: %d lot(s) a side, one trade a side a day, daily loss cap %s",
                   int(c.LOTS), "Rs %.0f" % float(c.DAILY_LOSS_CAP) if float(c.DAILY_LOSS_CAP or 0) > 0 else "off")

    # ------------------------------------------------------------------- start
    def start(self):
        self.log_banner()
        if not self.cal.is_trading_day(self.today):
            rtlog.info("Market closed today (weekend / holiday list). Nothing to do.")
            return False
        if self.minute_now() >= self.session_end:
            rtlog.info("Market already closed for the day. Nothing to do.")
            return False
        if not self.connect():
            return False
        self.om.product = str(self.cfg.PRODUCT_TYPE).upper()
        self.live.session_open_ts = self.epoch_at(self.session_start)
        if not self.setup_instruments():
            return False
        self.start_feed()
        if not self.warmup():
            rtlog.critical("Start-up failed: stopping.")
            return False
        self.live_from_ts = self.clock.ts()
        if not self.dry:
            self.rebuild_state()
        self.check_kill_switches(at_start=True)
        cut = self.token_entry_cutoff()
        if cut is not None:
            rtlog.warning("ACCESS TOKEN expires at %s, before the market closes at %s: buy-stops are cancelled at %s "
                          "(a run cannot manage a position after its token expires). Log in to Dhan Cloud before the "
                          "strategy starts: Dhan Cloud renews the token at that login.", hhmm_of(self.token_exp),
                          self.cfg.SESSION_END, hhmm_of(cut))
        return True

    def token_entry_cutoff(self):
        """New buy-stops only while the token lasts (positions are carried overnight anyway, so no exit time is
        needed): TOKEN_EXIT_MARGIN before its expiry when that comes before the market closes, else None."""
        if not self.token_exp:
            return None
        latest = self.token_exp - 300.0
        if self.epoch_at(self.session_end) <= latest:
            return None
        return latest

    def master_keep(self, df):
        nse = df["EXCH_ID"] == "NSE"
        idx = (df["SEGMENT"] == "I") & (df["SYMBOL_NAME"] == self.und)
        opt = (df["INSTRUMENT"] == "OPTIDX") & (df["UNDERLYING_SYMBOL"] == self.und)
        return nse & (idx | opt)

    def setup_instruments(self):
        c = self.cfg
        self.spot = self.master.index(self.und)
        listed = self.master.option_expiries(self.und)
        self.expiry = choose_expiry(listed, self.today, int(c.OPTION_MIN_DAYS_TO_EXPIRY))
        if self.expiry is None:
            log.critical("%s: no option expiry at least %s day(s) away in the instrument master", self.und,
                         c.OPTION_MIN_DAYS_TO_EXPIRY)
            return False
        self.strikes = self.master.option_strikes(self.und, self.expiry, "CE")
        self.step = strike_step(self.strikes)
        mid = self.master.option(self.und, self.expiry, self.strikes[len(self.strikes) // 2], "CE")
        self.lot = mid.lot_size if mid is not None else 0
        if not self.lot:
            log.critical("%s: lot size not found", self.und)
            return False
        self.hist = PremiumHistory(self, self.und, self.spot, listed, self.step)
        self.live.register(self.spot.security_id, self.spot.segment)
        log.info("%s: index id=%s | options expiry %s (%s), strikes every %g, lot %d, %d lot(s) = %d units a side",
                 self.und, self.spot.security_id, self.expiry, self.expiry.strftime("%a"), self.step, self.lot,
                 int(c.LOTS), int(c.LOTS) * self.lot)
        return True

    def subscriptions(self):
        return [(self.spot.segment, self.spot.security_id, REQ_TICKER)]

    def qty(self):
        return int(self.cfg.LOTS) * int(self.lot)

    # ---------------------------------------------------------- previous day / restart
    def warmup(self):
        if self.dry:
            self.paper_carry()
            if self.minute_now() >= self.select_min + 1:
                self.paper_resume_today()
        return True

    def paper_carry(self):
        """Paper: yesterday's legs rebuilt from history; a position still open at yesterday's close is carried in."""
        prev = self.cal.prev_trading_day(self.today)
        legs = self.rebuild_day(prev)
        for _ in range(3):
            if legs is not None or self.hist.spot_bars(prev):
                break
            # no index data at all that day: a holiday missing from HOLIDAYS (e.g. next year's): one day further
            log.warning("PAPER CARRY: no %s data on %s (a holiday missing from HOLIDAYS?): trying the day before",
                        self.und, prev)
            prev = self.cal.prev_trading_day(prev)
            legs = self.rebuild_day(prev)
        if legs is None:
            log.warning("PAPER CARRY: %s could not be rebuilt from history (see above): nothing carried in", prev)
            return
        for right, leg in legs.items():
            r = leg["sim"]
            if leg.get("con") is None:
                log.info("PAPER CARRY %s %s: %s", prev, right, leg["note"])
                continue
            line = "PAPER CARRY %s %s %s: 09:20 price %.2f, buy-stop %.2f" % (prev, right, leg["con"].label(),
                                                                                leg["ref"], leg["trigger"])
            if r["status"] in ("no trigger", "no fill"):
                log.info("%s -> %s (nothing to carry)", line, r["status"])
                continue
            line += " -> bought %s @ %.2f, stop %.2f" % (mhhmm(r["fill_min"]), r["fill"], r["stop"])
            if r["status"] == "stopped":
                log.info("%s -> stopped %s @ %.2f (nothing to carry)", line, mhhmm(r["exit_min"]), r["exit"])
                continue
            log.info("%s -> held at the close (%.2f): carried in, to be sold at %s", line, r["close"],
                     self.cfg.EXIT_TIME)
            pos = Position(CARRY_NO[right], "%s-%s" % (right, prev.strftime("%d%b")), leg["con"], "BUY",
                           self.qty(), self.qty(), r["fill"], self.epoch_at(r["fill_min"], prev))
            pos.sl_trigger = r["stop"]
            pos.adopted = True
            pos.meta = {"carry": True, "note": "bought %s %s @ %.2f (rebuilt from history)" % (
                prev.strftime("%d %b"), mhhmm(r["fill_min"]), r["fill"])}
            self.carry.append(pos)

    def paper_resume_today(self):
        """Paper restart after the selection: today's legs rebuilt from history up to now, then followed live."""
        legs = self.rebuild_day(self.today, now_ts=self.clock.ts())
        if legs is None:
            return
        self.selected = True
        now_m = self.minute_now()
        for right, info in legs.items():
            leg = self.legs.get(right)
            if leg is None:
                continue
            if info.get("con") is None:
                leg.status, leg.note = "skipped", info["note"]
                continue
            self.fill_leg_info(leg, info["con"], info["strike"], info["ref"])
            r = info["sim"]
            if r["status"] == "no trigger":
                self.arm(leg, resumed=True)
            elif r["status"] == "no fill":
                self.arm(leg, resumed=True)
                leg.status = "triggered"
            elif r["status"] == "stopped":
                leg.status, leg.fill = "filled", r["fill"]
                leg.fill_ts = self.epoch_at(r["fill_min"])
                leg.note = "stopped %s @ %.2f (rebuilt from history after a restart)" % (mhhmm(r["exit_min"]),
                                                                                        r["exit"])
                self.risk.entries += 1
                q = self.qty()
                gross = (r["exit"] - r["fill"]) * q
                ch = self.charges.round_trip(r["fill"] * q, r["exit"] * q)
                self.risk.realized_gross += gross
                self.risk.charges += ch
                self.risk.trades.append(TradeRecord(leg.no, right, leg.contract.label(), "BUY", q,
                                                    mhhmm(r["fill_min"]), r["fill"], mhhmm(r["exit_min"]),
                                                    r["exit"], "stop-loss hit (rebuilt after a restart)", gross, ch))
            else:
                pos = Position(leg.no, leg.right, leg.contract, "BUY", self.qty(), self.qty(), r["fill"],
                               self.epoch_at(r["fill_min"]))
                pos.adopted = True
                pos.meta = {"note": "rebuilt after a restart"}
                leg.status, leg.fill, leg.fill_ts = "filled", r["fill"], pos.entry_ts
                self.risk.entries += 1
                self.subscribe(leg.contract)
                pos.sl_trigger = r["stop"]
                if self.om.place_stop(pos) != "OK":
                    self.positions[pos.key] = pos
                    self.close_position(pos, "stop breached while the strategy was down")
                    continue
                self.positions[pos.key] = pos
            log.info("RESUMED (paper, rebuilt from history to %s): %s", mhhmm(now_m), leg.describe())

    def rebuild_day(self, d, now_ts=None):
        """{right: {"con", "strike", "ref", "trigger", "limit", "sim", "note"}} of day d from the 1-minute history
        (to now_ts when given), or None when the index history is missing."""
        c = self.cfg
        spot = self.hist.spot_bars(d, now_ts)
        s = price_before(spot, self.select_min)
        if s is None:
            log.warning("No %s index bars before %s on %s", self.und, c.SELECT_TIME, d)
            return None
        exp = choose_expiry(self.hist.listed, d, int(c.OPTION_MIN_DAYS_TO_EXPIRY))
        if exp is None:
            return None
        strikes = self.master.option_strikes(self.und, exp, "CE")
        atm = atm_strike(s, strikes)
        out = {}
        end_day = self.session_end
        if now_ts is not None:
            end_day = min(end_day, minute_of(ist_from_epoch(now_ts)))
        for right in self.rights:
            cache = {}

            def price_of(k, right=right, cache=cache):
                if self.master.option(self.und, exp, k, right) is None:
                    return None
                b = self.hist.bars(d, exp, k, right, now_ts)
                cache[k] = b or {}
                return price_before(b or {}, self.select_min)
            prices = walk_strikes(price_of, atm, self.step, right, float(c.PREMIUM_MIN), float(c.PREMIUM_MAX))
            pick = closest_in_band(prices, float(c.TARGET_PREMIUM), float(c.PREMIUM_MIN), float(c.PREMIUM_MAX))
            if pick is None:
                out[right] = {"con": None, "note": "no %s premium within Rs %g-%g at %s (%s)" % (
                    right, float(c.PREMIUM_MIN), float(c.PREMIUM_MAX), c.SELECT_TIME, _band_note(prices))}
                continue
            k, ref = pick
            con = self.master.option(self.und, exp, k, right)
            trig, lim = breakout_levels(ref, c.BREAKOUT_PCT, c.ENTRY_LIMIT_BUFFER_PCT, con.tick_size)
            sim = simulate_leg(cache.get(k) or {}, self.select_min, self.entry_end, end_day, trig, lim,
                               c.STOP_PCT, con.tick_size)
            out[right] = {"con": con, "strike": k, "ref": ref, "trigger": trig, "limit": lim, "sim": sim, "note": ""}
        return out

    def rebuild_state(self):
        """Live: carried positions from the positions API, today's legs from today's tagged orders."""
        c = self.cfg
        r = self.broker.order_list()
        orders = r.data if r.ok else []
        if not r.ok:
            log.error("Order book unavailable for the restart check: %s", r.short())
        ours = [o for o in orders or [] if str(o.get("correlationId") or "").startswith(c.TAG_PREFIX + "-")]
        today_net = {}
        for o in ours:
            q = self._filled(o)
            if q:
                sid = str(o.get("securityId"))
                today_net[sid] = today_net.get(sid, 0) + (q if o.get("transactionType") == "BUY" else -q)
        pr = self.broker.positions()
        if not pr.ok:
            log.error("Positions unavailable: carried positions cannot be checked (%s)", pr.short())
        names = self.om.product_names()
        for p in (pr.data if pr.ok else []) or []:
            sid = str(p.get("securityId"))
            if str(p.get("productType", "")).upper() not in names:
                continue
            try:
                net = int(float(p.get("netQty") or 0))
            except (TypeError, ValueError):
                continue
            left = net - today_net.get(sid, 0)
            if left <= 0:
                continue
            con = self.master.by_security(sid, "NSE")
            if con is None or con.option_type not in RIGHTS:
                continue
            px = _carry_price(p)
            pos = Position(CARRY_NO[con.option_type], "%s-carry-%s" % (con.option_type, sid), con, "BUY", left, left,
                           px, self.clock.ts())
            pos.sl_trigger = stop_level(px, c.STOP_PCT, con.tick_size) if px else 0.0
            pos.adopted = True
            pos.meta = {"carry": True, "note": "carried in (positions API, cost %.2f)" % px}
            log.info("CARRIED IN %s qty=%d cost %.2f -> stop %.2f, sale at %s", con.label(), left, px,
                     pos.sl_trigger, c.EXIT_TIME)
            self.carry.append(pos)
        for leg in self.legs.values():
            self.resume_leg_live(leg, [o for o in ours if _tag_no(o) == leg.no])

    @staticmethod
    def _filled(o):
        try:
            return int(float(o.get("filledQty") or 0))
        except (TypeError, ValueError):
            return 0

    def resume_leg_live(self, leg, mine):
        entries = [o for o in mine if _tag_kind(o) == "E"]
        if not entries:
            return
        e = sorted(entries, key=self._order_ts)[-1]
        con = self.master.by_security(str(e.get("securityId")), "NSE")
        if con is None:
            return
        trig = float(e.get("triggerPrice") or 0)
        ref = trig / (1.0 + float(self.cfg.BREAKOUT_PCT) / 100.0) if trig else float(e.get("price") or 0)
        self.fill_leg_info(leg, con, con.strike, ref)
        if trig:
            leg.trigger, leg.limit = trig, float(e.get("price") or leg.limit)
        self.selected = True
        bought = sum(self._filled(o) for o in mine if o.get("transactionType") == "BUY")
        sold = sum(self._filled(o) for o in mine if o.get("transactionType") == "SELL")
        status = str(e.get("orderStatus"))
        if bought == 0 and status in ("PENDING", "TRIGGERED", "TRANSIT"):
            leg.status, leg.order_id = "armed" if status != "TRIGGERED" else "triggered", str(e.get("orderId"))
            self.subscribe(con)
            log.info("RESUMED %s: buy-stop %s still resting", leg.right, leg.order_id)
            return
        if bought == 0:
            leg.status, leg.note = "cancelled", "entry order %s before the restart" % status
            return
        self.risk.entries += 1
        leg.status, leg.fill = "filled", float(e.get("averageTradedPrice") or 0) or trig
        leg.fill_ts = self._order_ts(e)
        if bought - sold <= 0:
            leg.note = "closed before the restart"
            return
        pos = Position(leg.no, leg.right, con, "BUY", bought - sold, bought - sold, leg.fill, leg.fill_ts,
                       str(e.get("orderId")), str(e.get("correlationId")))
        pos.adopted = True
        pos.meta = {"note": "adopted after a restart"}
        live_sl = [o for o in mine if o.get("transactionType") == "SELL" and _tag_kind(o) == "S"
                   and o.get("orderStatus") in ("PENDING", "TRIGGERED", "TRANSIT", "PART_TRADED")]
        self.subscribe(con)
        if live_sl:
            o = sorted(live_sl, key=self._order_ts)[-1]
            pos.sl_order_id = str(o.get("orderId"))
            pos.sl_trigger = float(o.get("triggerPrice") or 0)
            pos.sl_limit = float(o.get("price") or 0)
            self.positions[pos.key] = pos
            log.info("ADOPTED %s %s qty=%d @ %.2f with its live stop %.2f", leg.right, con.label(), pos.order_qty,
                     pos.entry_price, pos.sl_trigger)
            return
        pos.sl_trigger = stop_level(leg.fill, self.cfg.STOP_PCT, con.tick_size)
        res = self.om.place_stop(pos)
        self.positions[pos.key] = pos
        log.warning("ADOPTED %s %s qty=%d @ %.2f without a live stop -> placed stop %.2f: %s", leg.right,
                    con.label(), pos.order_qty, pos.entry_price, pos.sl_trigger, res)
        if res != "OK":
            self.close_position(pos, "no exchange stop possible after the restart (%s)" % res)

    # -------------------------------------------------------------- every minute
    def on_minute(self, b):
        m = minute_of(ist_from_epoch(b))            # the minute that has just begun
        if m >= self.entry_end:
            for leg in self.legs.values():
                if leg.active:
                    self.disarm(leg, "missed", "no breakout by %s" % self.cfg.ENTRY_END)
        self.stop_if_done(m)

    def periodic(self, ts, now):
        super().periodic(ts, now)
        if self.stop_flag:
            return
        if self.carry and minute_of(now) >= self.session_start and ts >= self.epoch_at(self.session_start) + 3:
            self.activate_carry(minute_of(now))
        m = minute_of(now)
        if not self.selected and self.select_min <= m < self.entry_end and ts >= self.next_select_ts:
            # live: right after SELECT_TIME (option chain); paper: once the history API has the bars before it
            wait = float(self.cfg.HISTORY_WAIT_SECONDS if self.dry else self.cfg.EVAL_DELAY_SECONDS)
            if ts >= self.epoch_at(self.select_min) + wait:
                self.select_legs(m)
                if not self.selected:
                    self.next_select_ts = ts + 20.0
        for leg in self.legs.values():
            if leg.active:
                self.watch_leg(leg, ts)

    def stop_if_done(self, m):
        """Nothing left to do today: no buy-stop resting, nothing carried in still open and (live) flat. A paper
        position left open is settled the next morning from history, so a paper run can stop holding one; a live
        run holding one stays to the close to chase its exchange stop if it triggers without a fill."""
        if self.stop_flag or self.carry or any(p.meta.get("carry") for p in self.positions.values()):
            return
        if not self.selected and m < self.entry_end:
            return
        if any(leg.active for leg in self.legs.values()):
            return
        if self.positions and not self.dry:
            return
        held = ", ".join(p.contract.label() for p in self.positions.values())
        rtlog.info("Nothing more to do today (%s): stopping early to save credits%s",
                   "both sides done" if self.selected else "no selection today",
                   "; paper position(s) %s are settled tomorrow morning from history" % held if held else "")
        self.stop_flag = True

    # ---------------------------------------------------------------- 09:20 selection
    def select_legs(self, m):
        c = self.cfg
        if self.risk.halted:
            self.selected = True
            for leg in self.legs.values():
                leg.status, leg.note = "cancelled", "trading halted: %s" % self.risk.halt_reason
            return
        if self.dry:
            # paper: the bars before SELECT_TIME from the history API (what tomorrow's rebuild reads)
            picks = self.select_from_history(late=m >= self.select_min + LATE_SELECT_MINUTES)
            if picks is None:
                self.select_tries += 1
                return
            self.compare_with_chain(picks)
        else:
            picks = self.select_from_chain()
            if picks is None:
                log.warning("Option chain unavailable: selecting from the 1-minute history instead")
                picks = self.select_from_history(late=True)
            if picks is None:
                self.select_tries += 1
                if self.select_tries >= 3:
                    log.error("No selection possible today (no option prices)")
                    self.selected = True
                return
        self.selected = True
        for right, pick in picks.items():
            leg = self.legs[right]
            if pick[0] is None:
                leg.status, leg.note = "skipped", pick[1]
                log.info("SELECT %s: %s", right, pick[1])
                continue
            k, ref, how = pick
            con = self.master.option(self.und, self.expiry, k, right)
            if con is None:
                leg.status, leg.note = "skipped", "strike %g not in the instrument master" % k
                continue
            self.fill_leg_info(leg, con, k, ref)
            log.info("SELECT %s %s at %.2f (%s) -> buy-stop %.2f (limit %.2f), then stop %g%% below the buy price",
                     right, con.label(), ref, how, leg.trigger, leg.limit, float(c.STOP_PCT))
            self.arm(leg)

    def fill_leg_info(self, leg, con, strike, ref):
        leg.contract, leg.strike, leg.ref = con, strike, ref
        leg.trigger, leg.limit = breakout_levels(ref, self.cfg.BREAKOUT_PCT, self.cfg.ENTRY_LIMIT_BUFFER_PCT,
                                                 con.tick_size)

    def select_from_history(self, late=False):
        """{right: (strike, price, how) or (None, why)} on the closes of the bars before SELECT_TIME (the latest
        bar when late), or None when the index bars are not there yet."""
        c = self.cfg
        now_ts = self.clock.ts()
        spot = self.hist.spot_bars(self.today, now_ts)
        if (self.select_min - 1) not in spot and not late:
            log.info("Index bar %s not in the history yet: selection retried", mhhmm(self.select_min - 1))
            return None
        s = price_before(spot, self.select_min if not late else 24 * 60)
        if s is None:
            return None
        atm = atm_strike(s, self.strikes)
        out = {}
        at = self.select_min if not late else 24 * 60
        for right in self.rights:
            def price_of(k, right=right):
                if self.master.option(self.und, self.expiry, k, right) is None:
                    return None
                return price_before(self.hist.bars(self.today, self.expiry, k, right, now_ts) or {}, at)
            prices = walk_strikes(price_of, atm, self.step, right, float(c.PREMIUM_MIN), float(c.PREMIUM_MAX))
            pick = closest_in_band(prices, float(c.TARGET_PREMIUM), float(c.PREMIUM_MIN), float(c.PREMIUM_MAX))
            if pick is None:
                out[right] = (None, "no %s premium within Rs %g-%g (%s)" % (right, float(c.PREMIUM_MIN),
                                                                           float(c.PREMIUM_MAX), _band_note(prices)))
            else:
                out[right] = (pick[0], pick[1], "1-minute close %s, index %.2f" % (
                    mhhmm(self.select_min - 1) if not late else "latest", s))
        return out

    def chain_prices(self):
        """({right: {strike: ltp}}, index price) from Dhan's option chain, or (None, None)."""
        r = self.broker.option_chain(self.spot.security_id, self.spot.segment, self.expiry.isoformat())
        if not r.ok or not isinstance(r.data, dict):
            log.warning("Option chain %s %s: %s", self.und, self.expiry, r.short() if not r.ok else "no data")
            return None, None
        d = r.data.get("data") if isinstance(r.data.get("data"), dict) else r.data
        oc = d.get("oc") if isinstance(d, dict) else None
        if not isinstance(oc, dict) or not oc:
            log.warning("Option chain %s %s: empty", self.und, self.expiry)
            return None, None
        out = {"CE": {}, "PE": {}}
        for ks, row in oc.items():
            try:
                k = float(ks)
            except (TypeError, ValueError):
                continue
            for right in RIGHTS:
                leg = (row or {}).get(right.lower()) or {}
                try:
                    p = float(leg.get("last_price") or 0)
                except (TypeError, ValueError):
                    p = 0.0
                if p > 0:
                    out[right][k] = p
        try:
            spot = float(d.get("last_price") or 0) or None
        except (TypeError, ValueError):
            spot = None
        return out, spot

    def select_from_chain(self):
        c = self.cfg
        chain, spot = self.chain_prices()
        if chain is None:
            return None
        out = {}
        for right in self.rights:
            pick = closest_in_band(chain[right], float(c.TARGET_PREMIUM), float(c.PREMIUM_MIN), float(c.PREMIUM_MAX))
            if pick is None:
                out[right] = (None, "no %s premium within Rs %g-%g in the option chain" % (
                    right, float(c.PREMIUM_MIN), float(c.PREMIUM_MAX)))
            else:
                out[right] = (pick[0], pick[1], "option chain LTP, index %s" % fmt(spot))
        return out

    def compare_with_chain(self, picks):
        """Paper: what the live mode's option chain would have picked, for comparison (paper trades the history
        pick, which tomorrow's rebuild reproduces exactly)."""
        chain, _ = self.chain_prices()
        if chain is None:
            return
        c = self.cfg
        for right, pick in picks.items():
            alt = closest_in_band(chain[right], float(c.TARGET_PREMIUM), float(c.PREMIUM_MIN), float(c.PREMIUM_MAX))
            log.info("CHAIN CHECK %s: history pick %s, option chain pick now %s", right,
                     "%g @ %.2f" % (pick[0], pick[1]) if pick[0] is not None else "none",
                     "%g @ %.2f" % alt if alt else "none")

    # ---------------------------------------------------------------- buy-stops
    def arm(self, leg, resumed=False):
        self.subscribe(leg.contract)
        gate = self.entry_gate(self.clock.ts())
        if gate:
            leg.status, leg.note = "cancelled", gate
            log.info("NO BUY-STOP %s %s: %s", leg.right, leg.contract.label(), gate)
            return
        leg.status = "armed"
        if self.dry or self.mode == "watch":
            leg.watch = True
            if not resumed:
                log.info("BUY-STOP %s %s armed%s: buy %d at %.2f or better up to %.2f", leg.right,
                         leg.contract.label(), " (paper: watched on live prices)" if self.dry else " (watched)",
                         self.qty(), leg.trigger, leg.limit)
            return
        ok, mnote = self.margin_ok(leg.contract, "BUY", self.qty(), leg.limit)
        if not ok:
            leg.status, leg.note = "cancelled", mnote
            log.warning("NO BUY-STOP %s %s: %s", leg.right, leg.contract.label(), mnote)
            return
        tag = self.om.tag("E", leg.no)
        self.om._log_req("BUY-STOP", tag=tag, sym=leg.contract.label(), sid=leg.contract.security_id, side="BUY",
                         type="STOP_LOSS", qty=self.qty(), trigger=leg.trigger, price=leg.limit,
                         product=self.om.product)
        r = self.broker.place_order(security_id=leg.contract.security_id, exchange_segment=leg.contract.segment,
                                    transaction_type="BUY", quantity=self.qty(), order_type="STOP_LOSS",
                                    product_type=self.om.product, price=float(leg.limit),
                                    trigger_price=float(leg.trigger), validity="DAY", tag=tag)
        self.om._log_resp("BUY-STOP", r)
        oid = self.om._resolve_order_id(r, tag)
        st = self.om.wait_order(oid, 4.0, {"PENDING", "TRIGGERED", "TRADED", "PART_TRADED"} | DEAD) if oid else None
        if st is None or st.status in DEAD:
            why = (st.error or st.status) if st is not None else r.short()
            leg.watch = True
            log.warning("BUY-STOP %s %s not accepted (%s): the strategy watches the price and buys at the trigger "
                        "instead", leg.right, leg.contract.label(), why)
            return
        leg.order_id = oid
        log.info("BUY-STOP %s %s live: order %s %s trigger %.2f limit %.2f", leg.right, leg.contract.label(), oid,
                 st.status, leg.trigger, leg.limit)
        if st.status in ("TRADED", "PART_TRADED") and st.filled > 0:
            self.on_buy_filled(leg, st.filled, st.avg or leg.limit, oid, tag)

    def disarm(self, leg, status, note):
        if leg.order_id and not self.dry:
            st = self.om.order_state(leg.order_id)
            if st is not None and st.status not in DEAD and st.status != "TRADED":
                r = self.broker.cancel_order(leg.order_id)
                self.om._log_resp("CANCEL BUY-STOP", r)
                st = self.om.wait_order(leg.order_id, 5.0, {"TRADED"} | DEAD)
            if st is not None and st.filled > 0:
                self.on_buy_filled(leg, st.filled, st.avg or leg.limit, leg.order_id, "")
                return
        leg.status, leg.note = status, note
        log.info("BUY-STOP %s %s %s: %s", leg.right, leg.contract.label() if leg.contract else "", status, note)

    def watch_leg(self, leg, ts):
        c = self.cfg
        enabled, why = self.kill_switch_state()
        if not enabled:
            return self.disarm(leg, "cancelled", "kill switch: %s" % why)
        if self.risk.halted:
            return self.disarm(leg, "cancelled", "trading halted: %s" % self.risk.halt_reason)
        if self.past_token_cutoff(ts):
            return self.disarm(leg, "cancelled", "the access token expires at %s" % hhmm_of(self.token_exp))
        if leg.order_id and not leg.watch:
            near = False
            q = self.live.quote(leg.contract.security_id)
            if q is not None and q[0] and q[0] >= 0.95 * leg.trigger:
                near = True
            if ts - leg.last_poll < (0.5 if near else float(c.BUYSTOP_POLL_SECONDS)):
                return
            leg.last_poll = ts
            st = self.om.order_state(leg.order_id)
            if st is None:
                return
            if st.status == "TRADED":
                return self.on_buy_filled(leg, st.filled, st.avg or leg.limit, leg.order_id, "")
            if st.status == "TRIGGERED" and leg.status == "armed":
                leg.status = "triggered"
                log.info("BUY-STOP %s %s triggered: waiting for a fill at %.2f or better", leg.right,
                         leg.contract.label(), leg.limit)
            if st.status in DEAD:
                if st.filled > 0:
                    return self.on_buy_filled(leg, st.filled, st.avg or leg.limit, leg.order_id, "")
                leg.order_id = ""
                leg.watch = True
                log.warning("BUY-STOP %s %s order %s (%s): watching the price instead", leg.right,
                            leg.contract.label(), st.status, st.error)
            return
        # paper, watch mode or fallback: the price itself
        q = self.live.quote(leg.contract.security_id)
        ltp = q[0] if q is not None and q[3] <= FEED_FRESH_SECONDS else None
        if ltp is None and ts - leg.last_quote >= REST_QUOTE_EVERY_SECONDS:
            leg.last_quote = ts
            ltp = self.om.quote(leg.contract, retries=0)[0]
        if not ltp:
            return
        if leg.status == "armed" and ltp >= leg.trigger:
            leg.status = "triggered"
            log.info("BREAKOUT %s %s: %.2f reached the buy-stop %.2f", leg.right, leg.contract.label(), ltp,
                     leg.trigger)
        if leg.status != "triggered":
            return
        if self.dry:
            px = max(leg.trigger, ltp)
            if px > leg.limit:
                return
            pos, note = self.om.enter(leg.no, leg.right, leg.contract, "BUY", self.qty(), self.qty(), px)
            if pos is not None:
                self.on_position(leg, pos)
            return
        px, ltp2, bid, ask = self.om.entry_price(leg.contract, "BUY")
        if not px or px > leg.limit:
            return
        if bid and ask and ask > bid and 100.0 * (ask - bid) / ((ask + bid) / 2.0) > float(c.MAX_SPREAD_PCT):
            return
        if leg.attempts >= int(c.ENTRY_MAX_ATTEMPTS):
            return self.disarm(leg, "cancelled", "%d entry attempts not filled" % leg.attempts)
        leg.attempts += 1
        pos, note = self.om.enter(leg.no, leg.right, leg.contract, "BUY", self.qty(), self.qty(), px)
        if pos is None:
            log.warning("ENTRY %s attempt %d not filled: %s", leg.right, leg.attempts, note)
            return
        self.on_position(leg, pos)

    def on_buy_filled(self, leg, filled, avg, oid, tag):
        pos = Position(leg.no, leg.right, leg.contract, "BUY", int(filled), int(filled), float(avg), self.clock.ts(),
                       oid, tag)
        if filled < self.qty():
            log.warning("Buy-stop %s filled %d of %d: managing the filled quantity", oid, filled, self.qty())
        self.on_position(leg, pos)

    def on_position(self, leg, pos):
        c = self.cfg
        leg.status, leg.fill, leg.fill_ts = "filled", pos.entry_price, pos.entry_ts
        pos.meta = {"note": "%s 09:20 %.2f, trigger %.2f" % (leg.right, leg.ref, leg.trigger)}
        pos.sl_trigger = stop_level(pos.entry_price, c.STOP_PCT, leg.contract.tick_size)
        self.risk.entries += 1
        self.risk.charges += self.charges.order("BUY", pos.entry_price * pos.units)
        self.positions[pos.key] = pos
        log.info("BOUGHT #%d %s %s qty=%d @ %.2f (buy-stop %.2f) | stop %.2f (-%g%%), no target, held overnight "
                 "unless stopped, sold next trading day %s", pos.no, leg.right, leg.contract.label(), pos.order_qty,
                 pos.entry_price, leg.trigger, pos.sl_trigger, float(c.STOP_PCT), c.EXIT_TIME)
        res = self.om.place_stop(pos)
        if res != "OK":
            self.close_position(pos, "exchange stop not placed (%s)" % res)

    # ------------------------------------------------------------ carried positions
    def activate_carry(self, m):
        for pos in list(self.carry):
            self.carry.remove(pos)
            self.subscribe(pos.contract)
            self.positions[pos.key] = pos
            if m >= self.exit_min:
                self.close_position(pos, "next-day exit (the run started after %s)" % self.cfg.EXIT_TIME)
                continue
            if not pos.sl_trigger:
                log.warning("CARRIED %s: no cost price, so no stop; sold at %s", pos.contract.label(),
                            self.cfg.EXIT_TIME)
                continue
            res = self.om.place_stop(pos)
            if res == "BREACHED":
                self.close_position(pos, "opened below its stop %.2f" % pos.sl_trigger)
            elif res != "OK":
                self.close_position(pos, "stop not placed at the open (%s)" % res)
            else:
                log.info("CARRIED %s %s qty=%d entry %.2f: stop %.2f live until the %s exit", pos.key,
                         pos.contract.label(), pos.order_qty, pos.entry_price, pos.sl_trigger, self.cfg.EXIT_TIME)

    def position_price(self, pos, ts):
        """The feed's price while it is recent; a Market Quote only when the feed has been silent a while (the
        Quote API allows 1 call / s for the whole account, shared with the other strategies)."""
        q = self.live.quote(pos.contract.security_id)
        if q is not None and q[0] and q[3] <= FEED_FRESH_SECONDS:
            return q[0], q[1], q[2]
        if ts - self.last_rest_quote.get(pos.key, 0.0) >= REST_QUOTE_EVERY_SECONDS:
            self.last_rest_quote[pos.key] = ts
            return self.om.quote(pos.contract, retries=0)
        return None, None, None

    def manage_position(self, pos, ts, now):
        if not pos.sl_trigger and pos.meta.get("carry"):
            # (a carried position without a known cost: nothing to poll, only the morning exit)
            why = self.exit_reason(pos, ts, None)
            if why:
                self.close_position(pos, why)
            return
        super().manage_position(pos, ts, now)

    def exit_reason(self, pos, ts, ltp):
        if pos.meta.get("carry") and minute_of(ist_from_epoch(ts)) >= self.exit_min:
            return "next-day exit %s" % self.cfg.EXIT_TIME
        return ""

    def adopt_plan(self, pos):
        return stop_level(pos.entry_price, self.cfg.STOP_PCT, pos.tick), None

    # ------------------------------------------------------------------ reports
    def health_extra(self):
        return "| legs " + " ".join("%s %s" % (r, l.status) for r, l in self.legs.items())

    def eod_summary(self):
        held, self.positions = self.positions, {}
        self._held = held
        try:
            super().eod_summary()
        finally:
            self.positions = held

    def eod_extra(self):
        out = ["LEG %s" % leg.describe() for leg in self.legs.values()]
        for pos in self._held.values():
            out.append("OVERNIGHT HOLD %s qty=%d bought %.2f, stop %.2f%s | sold next trading day at %s%s" % (
                pos.contract.label(), pos.order_qty, pos.entry_price, pos.sl_trigger,
                ", last %.2f (open %+.0f)" % (pos.last_ltp, pos.mtm(pos.last_ltp)) if pos.last_ltp else "",
                self.cfg.EXIT_TIME,
                "" if not self.dry else " (paper: tomorrow's run rebuilds it from history, stop included)"))
        return out

    def shutdown(self):
        if self.feed is not None:
            self.feed.stop()
        for pos in self.positions.values():
            if self.dry:
                log.info("Paper position %s left open overnight", pos.contract.label())
            else:
                log.info("Holding %s overnight; its exchange stop %s is live until the market closes (Dhan Cloud "
                         "places it again at tomorrow's open)", pos.contract.label(), pos.sl_order_id or "(none)")
        for leg in self.legs.values():
            if leg.active and leg.order_id and not self.dry:
                log.warning("Buy-stop %s %s still resting at the exchange (order %s): it expires at the close",
                            leg.right, leg.contract.label(), leg.order_id)

    # =================================================================== replay
    def replay(self, days):
        """The rules over the last `days` sessions of Dhan's history, on real 1-minute option prices, with each
        position settled on the next session's 09:25 price."""
        c = self.cfg
        days = max(1, min(60, int(days)))
        self.spot = self.master.index(self.und)
        listed = self.master.option_expiries(self.und)
        ks = self.master.option_strikes(self.und, listed[0], "CE") if listed else []
        self.step = strike_step(ks) or 50.0
        mid = self.master.option(self.und, listed[0], ks[len(ks) // 2], "CE") if ks else None
        self.lot = mid.lot_size if mid is not None else 0
        if not self.lot:
            log.critical("REPLAY: %s options not found in the instrument master", self.und)
            return
        span = calendar_span(self.cal, self.today, days + 2)
        first = self.today - timedelta(days=span)
        self.hist = PremiumHistory(self, self.und, self.spot, listed, self.step, first_day=first)
        spot = self.hist.preload_spot(first, self.today)
        full = [d for d in sorted(spot) if len(spot[d]) >= 300 and d < self.today]
        # each day needs the next session's prices to settle: the last day only if today is past the exit time
        settle_ok = self.minute_now() > self.exit_min + 1 and self.today in spot
        rdays = full[-days:] if settle_ok else full[-days - 1:-1] if len(full) > 1 else []
        if not rdays:
            log.critical("REPLAY: no complete sessions in the %s index history", self.und)
            return
        log.info("REPLAY %d sessions %s .. %s, each position settled on the next session's %s price | lot %d, "
                 "%d lot(s)", len(rdays), rdays[0], rdays[-1], c.EXIT_TIME, self.lot, int(c.LOTS))
        self.index_check(spot, rdays)
        slip = (lambda px, buying: slip_price(px, float(c.REPLAY_SLIPPAGE_PCT) / 100.0, float(c.REPLAY_SLIPPAGE_MIN),
                                              buying))
        legs = []
        for d in rdays:
            nxt = self.cal.next_trading_day(d)
            legs.extend(self.replay_day(d, nxt, spot.get(d, {}), slip))
        variants = [("as configured: overnight, next-day %s exit" % c.EXIT_TIME, "carry"),
                    ("same rules, sold at 15:20 the same day (no overnight)", "sameday"),
                    ("no stop-loss (held to the next-day exit)", "nostop"),
                    ("no weekend / holiday carry (sold at 15:20 before a market holiday)", "noweekend")]
        qty = int(c.LOTS) * self.lot
        for title, kind in variants:
            trades = []
            for g in legs:
                t = self.replay_trade(g, kind, qty, slip)
                if t is not None:
                    trades.append(t)
            if kind == "carry":
                for t in trades:
                    log.info("REPLAY TRADE %s %s %s @ %.2f (09:20 %.2f, trigger %.2f) %s -> %s %s @ %.2f | %s | "
                             "net Rs %+.0f (charges %.0f)%s", int_day(t["day"]), t["right"], t["label"], t["fill"],
                             t["ref"], t["trigger"], mhhmm(t["fill_min"]), t["exit_day"], mhhmm(t["exit_min"]),
                             t["exit"], t["reason"], t["net"], t["charges"],
                             " | intraday %+.0f, overnight %+.0f" % (t["intra"], t["over"])
                             if t["over"] is not None else "")
                held = [t for t in trades if t["over"] is not None]
                if held:
                    log.info("REPLAY SPLIT of the %d positions held overnight: buy -> close %+.0f, close -> next-day "
                             "exit %+.0f (Rs, before charges)", len(held), sum(t["intra"] for t in held),
                             sum(t["over"] for t in held))
                n_sel = sum(1 for g in legs if g.get("con_label"))
                log.info("REPLAY legs: %d selected of %d (%d skipped: no premium in range or no data), %d broke out, "
                         "%d not settled (no next-day data)", n_sel, len(legs), len(legs) - n_sel,
                         sum(1 for g in legs if g.get("sim") and g["sim"]["fill"] is not None),
                         sum(1 for g in legs if g.get("unsettled")))
            log.info("REPLAY RESULT [%s]: %s", title, summary_line(summarize(trades)))
        if self.hist.missing:
            log.info("REPLAY: data gaps %s", self.hist.missing)
        self.hist.log_checks()
        log.info("REPLAY done: %d option-data calls", self.hist.calls)

    def index_check(self, spot, rdays):
        """The idea's premise on the index itself: points gained overnight (close -> next open) and intraday."""
        over = intra = 0.0
        n = 0
        prev_close = None
        for d in sorted(spot):
            bars = spot[d]
            if len(bars) < 300:
                prev_close = None
                continue
            ms = sorted(bars)
            o, c = bars[ms[0]][0], bars[ms[-1]][3]
            if d in rdays and prev_close is not None:
                over += o - prev_close
                intra += c - o
                n += 1
            prev_close = c
        if n:
            log.info("REPLAY INDEX %s over %d sessions: %+.0f points overnight (close -> open), %+.0f points "
                     "intraday (open -> close)", self.und, n, over, intra)

    def replay_day(self, d, nxt, spot, slip):
        c = self.cfg
        out = []
        s = price_before(spot, self.select_min)
        exp = self.hist.expiry_for(d)
        if s is None or exp is None:
            self.hist.miss("no index price / expiry")
            return out
        atm = round(round(s / self.step) * self.step, 2)
        for right in self.rights:
            g = {"day": day_int(d), "right": right, "next": nxt, "expiry": exp}
            cache = {}

            def price_of(k, right=right, cache=cache):
                b = self.hist.bars(d, exp, k, right)
                cache[k] = b or {}
                return price_before(b or {}, self.select_min)
            prices = walk_strikes(price_of, atm, self.step, right, float(c.PREMIUM_MIN), float(c.PREMIUM_MAX))
            pick = closest_in_band(prices, float(c.TARGET_PREMIUM), float(c.PREMIUM_MIN), float(c.PREMIUM_MAX))
            if pick is None:
                self.hist.miss("no %s premium in range" % right)
                out.append(g)
                continue
            k, ref = pick
            trig, lim = breakout_levels(ref, c.BREAKOUT_PCT, c.ENTRY_LIMIT_BUFFER_PCT, 0.05)
            g.update({"strike": k, "ref": ref, "trigger": trig, "limit": lim, "bars": cache.get(k) or {},
                      "con_label": "%s %s %g %s" % (self.und, exp.strftime("%d %b"), k, right)})
            sim = simulate_leg(g["bars"], self.select_min, self.entry_end, self.session_end, trig, lim,
                               c.STOP_PCT, 0.05, slip)
            g["sim"] = sim
            if sim["status"] == "open" or sim["fill"] is not None:
                b2 = self.hist.bars(nxt, exp, k, right) if nxt <= self.today else None
                g["bars2"] = b2 or {}
                if not b2 and sim["status"] == "open":
                    g["unsettled"] = True
            out.append(g)
        return out

    def replay_trade(self, g, kind, qty, slip):
        if not g.get("con_label"):
            return None
        sim = g["sim"]
        if kind == "nostop":
            sim = simulate_leg(g["bars"], self.select_min, self.entry_end, self.session_end, g["trigger"], g["limit"],
                               99.99, 0.05, slip)
        if sim["fill"] is None:
            return None
        t = {"day": g["day"], "right": g["right"], "label": g["con_label"], "ref": g["ref"], "trigger": g["trigger"],
             "fill": sim["fill"], "fill_min": sim["fill_min"], "intra": None, "over": None}
        if sim["status"] == "stopped":
            t.update({"exit": sim["exit"], "exit_min": sim["exit_min"], "exit_day": "same day",
                      "reason": "stop-loss %.2f" % sim["stop"]})
        elif kind == "sameday" or (kind == "noweekend" and (g["next"] - int_day(g["day"])).days > 1):
            b = g["bars"]
            m = min([x for x in b if x >= 15 * 60 + 20] or [max(b)])
            t.update({"exit": slip(b[m][0], False), "exit_min": m, "exit_day": "same day", "reason": "15:20 exit"})
        else:
            b2 = g.get("bars2") or {}
            st = 0.0 if kind == "nostop" else sim["stop"]
            res = settle_next_day(b2, st, self.exit_min, slip)
            if res is None:
                self.hist.miss("no next-day option data")
                return None
            px, m, why = res
            t.update({"exit": px, "exit_min": m, "exit_day": str(g["next"]), "reason": why})
            if sim["close"] is not None:
                t["intra"] = (sim["close"] - sim["fill"]) * qty
                t["over"] = (px - sim["close"]) * qty
        gross = (t["exit"] - t["fill"]) * qty
        ch = self.charges.round_trip(t["fill"] * qty, t["exit"] * qty)
        t.update({"net": gross - ch, "charges": ch})
        return t


# ----------------------------------------------------------------------------- helpers
def _band_note(prices):
    got = sorted((k, p) for k, p in prices.items() if p is not None)
    if not got:
        return "no prices"
    return "seen %s" % ", ".join("%g:%.1f" % kp for kp in got[:12])


def _tag_kind(o):
    parts = str(o.get("correlationId") or "").split("-")
    return parts[1][:1] if len(parts) > 1 and parts[1] else ""


def _tag_no(o):
    parts = str(o.get("correlationId") or "").split("-")
    try:
        return int(parts[1][1:])
    except (IndexError, ValueError):
        return 0


def _carry_price(p):
    """Cost price of a carried position from the positions API (several field names exist)."""
    for k in ("costPrice", "buyAvg", "carryForwardBuyAvg"):
        try:
            v = float(p.get(k) or 0)
        except (TypeError, ValueError):
            v = 0.0
        if v > 0:
            return v
    try:
        q = float(p.get("carryForwardBuyQty") or 0)
        v = float(p.get("carryForwardBuyValue") or 0)
        if q > 0 and v > 0:
            return v / q
    except (TypeError, ValueError):
        pass
    return 0.0


def run(overrides=None):
    return run_strategy(OvernightBreakout, _CONFIG, overrides)


if __name__ != "ofs_single_file_under_test":
    run()
