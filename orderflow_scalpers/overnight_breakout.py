# =============================================================================
# Overnight Breakout v1  -  Dhan Cloud strategy (Python 3.11, DhanHQ v2, dhanhq SDK)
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

import logging
import math
from datetime import timedelta

from data import (atm_strike, choose_expiry, day_int, expiry_pattern, fetch_bars, int_day, ist_from_epoch,
                  minute_of, mhhmm, parse_rolling, past_expiries, strike_step, to_minute)
from feed import REQ_TICKER
from orders import DEAD, Position
from risk import TradeRecord
from rules import slip_price, summarize, summary_line, tick_round
from runtime import Runtime, as_bool, calendar_span, fmt, hhmm_of, rtlog, run_strategy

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


if __name__ == "__main__":
    run()
