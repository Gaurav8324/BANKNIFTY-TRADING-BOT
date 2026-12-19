# =============================================================================
# OF Index Options v1  -  Dhan Cloud strategy (Python 3.11, DhanHQ v2, dhanhq SDK)
#
# Order-flow momentum on 5-minute candles of the NIFTY / BANKNIFTY index FUTURES: bulk-volume-classified delta,
# cumulative delta (CVD), VWAP with its standard-deviation bands and the developing value area. A signal needs
#   - the close 1 to 2 sd beyond the session VWAP, the VWAP itself trending (0.3 ATR in 30 min), the opening
#     range broken, and the session's cumulative delta at least 5 % of its volume in the same direction;
#   - the other index agreeing (on the same side of its VWAP, its CVD the same way);
#   - live only: the ATM option's own tape not showing heavy aggression against the trade (OPTION_TAPE_MODE).
# Trade: 1 lot of the ATM option of the nearest expiry (on expiry day the next one). OPTION_MODE "SELL" (default,
# the better backtest) sells the PE on a bullish signal and the CE on a bearish one; "BUY" buys CE / PE.
# Exits on the premium: target 25 %, stop 25 % (an exchange stop-loss order, cut to the day's remaining loss
# budget), 90-minute time stop, square-off 15:15. Daily loss cap Rs 2,000, at most 2 entries a day. Once flat with
# no entry left today (both made, loss cap hit, or after 14:15) it writes the day's report and stops (credits).
# REPLAY_DAYS > 0 replays the same rules over Dhan's history (real option prices) instead of trading.
# See README.md for setup, schedule, backtest results and assumptions.
# =============================================================================

# ============================== CONFIG (edit here) ===========================
# Flat assignments only (safe to edit in the Dhan Cloud browser editor).

# --- run mode ------------------------------------------------------------------------------------------
DRY_RUN = True                     # True: paper trading, no order is ever sent. Live orders need False here
                                   #   AND the Global Variable DRY_RUN not "true".
TAG_PREFIX = "OFIX1"               # correlationId prefix of every order (restart recovery finds them by it)
STRATEGY_NAME = "OF Index Options v1"
REPLAY_DAYS = 0                    # >0: do not trade; replay the strategy over the last N sessions of Dhan's history
                                   #   (futures order flow, real 1-minute option prices), log every trade and a
                                   #   summary, then stop (max 60)

# --- instruments -------------------------------------------------------------------------------------------
TRADE_UNDERLYINGS = ["NIFTY"]      # indices traded; BANKNIFTY lost money out of sample, so it only confirms
CONFIRM_WITH = {"NIFTY": "BANKNIFTY", "BANKNIFTY": "NIFTY"}   # index whose flow must agree ("" = no check)
OPTION_MODE = "SELL"               # SELL: sell PE on bullish / CE on bearish signals | BUY: buy CE / PE
LOTS = 1
OPTION_MIN_DAYS_TO_EXPIRY = 1      # nearest expiry at least this many calendar days away (1: on an expiry day the
                                   #   next expiry is traded, never the one expiring)
FUT_ROLL_ON_EXPIRY_DAY = True      # on the monthly futures expiry day read the order flow of next month's future
PROFILE_BIN = {"NIFTY": 5.0, "BANKNIFTY": 10.0}   # volume-profile price bins (points)
INSTRUMENT_MASTER_URL = "https://images.dhan.co/api-data/api-scrip-master-detailed.csv"

# --- session (IST) ---------------------------------------------------------------------------------------------
SESSION_START = "09:15"
SESSION_END = "15:30"
ENTRY_START = "09:30"              # first candle close an entry may follow
ENTRY_END = "14:15"                # last one
SQUARE_OFF_TIME = "15:15"
EOD_SUMMARY_TIME = "15:20"         # end-of-day report, then stop once flat
NO_DATA_CLOSED_AFTER = "09:25"     # no market data by then: holiday, stop
HOLIDAYS = [
    "2026-01-15", "2026-01-26", "2026-03-03", "2026-03-26", "2026-03-31", "2026-04-03",
    "2026-04-14", "2026-05-01", "2026-05-28", "2026-06-26", "2026-09-14", "2026-10-02",
    "2026-10-20", "2026-11-10", "2026-11-24", "2026-12-25",
]                                  # NSE trading holidays; add 2027 when NSE publishes them
CANDLE_MINUTES = 5
WARMUP_SESSIONS = 3                # sessions of 1-minute futures history loaded at start

# --- signal: momentum with the order flow ------------------------------------------------------------------------
M_Z_MIN = 1.0                      # close at least 1.0 VWAP standard deviation beyond the VWAP ...
M_Z_MAX = 2.0                      # ... and at most 2.0 (not chasing the extreme)
M_SLOPE_CANDLES = 6                # VWAP slope measured over 6 candles (30 minutes)
M_SLOPE_MIN = 0.3                  # VWAP moved at least 0.3 ATR (of 5-minute candles) the trade's way
M_CVD_MIN = 0.05                   # session cumulative delta >= 5 % of session volume, the trade's way
M_OR_BREAK = True                  # close beyond the 15-minute opening range
M_DELTA_MIN = 0.0                  # the signal candle's own delta / volume at least this, the trade's way
CONFIRM_Z_MIN = 0.0                # the other index: close at least this many sd beyond its VWAP, same side
CONFIRM_CVD_MIN = 0.0              # ... and its session delta / volume at least this, same way

# --- ATM option tape (live only; not in the backtest) ---------------------------------------------------------------
OPTION_TAPE_MODE = "veto"          # veto: skip when the option's own tape fights the trade | log | off
TAPE_LOOKBACK_SECONDS = 300
TAPE_MIN_TRADES = 30               # classified trades needed before the tape counts
TAPE_VETO_SHARE = 0.65             # veto when >= 65 % of the option's classified volume is against the trade
                                   #   (SELL mode: buyers lifting the option we sell; BUY mode: sellers hitting it)

# --- exits on the option premium ---------------------------------------------------------------------------------
TARGET_PCT = 25.0                  # take profit when the premium moves 25 % our way
STOP_PCT = 25.0                    # exchange stop-loss 25 % against us (cut to the day's remaining loss budget)
MIN_STOP_PCT = 10.0                # skip the trade if the budget only allows a stop tighter than this
TIME_STOP_MINUTES = 90

# --- risk ----------------------------------------------------------------------------------------------------------
MAX_OPEN_POSITIONS = 1
MAX_ENTRIES_PER_DAY = 2
COOLDOWN_MINUTES = 10              # after an exit
DAILY_LOSS_CAP = 2000.0            # Rs: realised + open MTM + estimated charges
MAX_RISK_PER_TRADE = 1300.0        # Rs, >0: one trade's stop may lose at most this (charges included), so one
                                   #     trade cannot take the whole day's cap; 0 = the remaining day budget.
                                   #     Backtest: lower drawdown (17.4k vs 20.7k) and better out of sample
MAX_SPREAD_PCT = 1.0               # option (ask - bid) at most this % of its mid price
CHECK_MARGIN = True                # live: ask Dhan's margin calculator before selling an option
KILL_SWITCH_EXITS = True           # a kill switch also closes open positions

# --- orders & stops ---------------------------------------------------------------------------------------------------
ENTRY_FILL_TIMEOUT_SECONDS = 10
SL_LIMIT_BUFFER_PCT = 5.0          # stop-limit price this far beyond the trigger
SL_LIMIT_BUFFER_MIN_TICKS = 2
STOP_POLL_SECONDS = 2.0
POSITION_RECONCILE_SECONDS = 30
STOP_TRIGGER_GRACE_SECONDS = 3.0   # a triggered stop-limit not filled after this is chased
EXIT_CHASE_SECONDS = 2.0
EXIT_MAX_ATTEMPTS = 8

# --- replay (REPLAY_DAYS) -----------------------------------------------------------------------------------------------
REPLAY_SLIPPAGE_PCT = 0.15         # option slippage per side, % of premium ...
REPLAY_SLIPPAGE_MIN = 0.05         # ... at least this many rupees
REPLAY_EXPIRY_CODE_NEAREST = 1     # Dhan's expired-options expiryCode of the nearest expiry (set 0 if the replay's
                                   #   expiry check says the premiums look one expiry too far)
REPLAY_MAX_OPTION_CALLS = 600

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
API_REFRESH_DELAY_SECONDS = 20     # a minute the feed missed is fetched from the history API from +20 s
API_REFRESH_SECONDS = 15
API_BAR_WAIT_SECONDS = 75          # ... and skipped if neither source has it by +75 s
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
    "TRADE_UNDERLYINGS": TRADE_UNDERLYINGS, "CONFIRM_WITH": CONFIRM_WITH, "OPTION_MODE": OPTION_MODE,
    "LOTS": LOTS, "OPTION_MIN_DAYS_TO_EXPIRY": OPTION_MIN_DAYS_TO_EXPIRY,
    "FUT_ROLL_ON_EXPIRY_DAY": FUT_ROLL_ON_EXPIRY_DAY, "PROFILE_BIN": PROFILE_BIN,
    "INSTRUMENT_MASTER_URL": INSTRUMENT_MASTER_URL, "SESSION_START": SESSION_START, "SESSION_END": SESSION_END,
    "ENTRY_START": ENTRY_START, "ENTRY_END": ENTRY_END, "SQUARE_OFF_TIME": SQUARE_OFF_TIME,
    "EOD_SUMMARY_TIME": EOD_SUMMARY_TIME, "NO_DATA_CLOSED_AFTER": NO_DATA_CLOSED_AFTER, "HOLIDAYS": HOLIDAYS,
    "CANDLE_MINUTES": CANDLE_MINUTES, "WARMUP_SESSIONS": WARMUP_SESSIONS, "M_Z_MIN": M_Z_MIN, "M_Z_MAX": M_Z_MAX,
    "M_SLOPE_CANDLES": M_SLOPE_CANDLES, "M_SLOPE_MIN": M_SLOPE_MIN, "M_CVD_MIN": M_CVD_MIN,
    "M_OR_BREAK": M_OR_BREAK, "M_DELTA_MIN": M_DELTA_MIN, "CONFIRM_Z_MIN": CONFIRM_Z_MIN,
    "CONFIRM_CVD_MIN": CONFIRM_CVD_MIN, "OPTION_TAPE_MODE": OPTION_TAPE_MODE,
    "TAPE_LOOKBACK_SECONDS": TAPE_LOOKBACK_SECONDS, "TAPE_MIN_TRADES": TAPE_MIN_TRADES,
    "TAPE_VETO_SHARE": TAPE_VETO_SHARE, "TARGET_PCT": TARGET_PCT, "STOP_PCT": STOP_PCT,
    "MIN_STOP_PCT": MIN_STOP_PCT, "TIME_STOP_MINUTES": TIME_STOP_MINUTES, "MAX_OPEN_POSITIONS": MAX_OPEN_POSITIONS,
    "MAX_ENTRIES_PER_DAY": MAX_ENTRIES_PER_DAY, "COOLDOWN_MINUTES": COOLDOWN_MINUTES,
    "DAILY_LOSS_CAP": DAILY_LOSS_CAP, "MAX_RISK_PER_TRADE": MAX_RISK_PER_TRADE, "MAX_SPREAD_PCT": MAX_SPREAD_PCT, "CHECK_MARGIN": CHECK_MARGIN,
    "KILL_SWITCH_EXITS": KILL_SWITCH_EXITS, "ENTRY_FILL_TIMEOUT_SECONDS": ENTRY_FILL_TIMEOUT_SECONDS,
    "SL_LIMIT_BUFFER_PCT": SL_LIMIT_BUFFER_PCT, "SL_LIMIT_BUFFER_MIN_TICKS": SL_LIMIT_BUFFER_MIN_TICKS,
    "STOP_POLL_SECONDS": STOP_POLL_SECONDS, "POSITION_RECONCILE_SECONDS": POSITION_RECONCILE_SECONDS,
    "STOP_TRIGGER_GRACE_SECONDS": STOP_TRIGGER_GRACE_SECONDS, "EXIT_CHASE_SECONDS": EXIT_CHASE_SECONDS,
    "EXIT_MAX_ATTEMPTS": EXIT_MAX_ATTEMPTS, "REPLAY_SLIPPAGE_PCT": REPLAY_SLIPPAGE_PCT,
    "REPLAY_SLIPPAGE_MIN": REPLAY_SLIPPAGE_MIN, "REPLAY_EXPIRY_CODE_NEAREST": REPLAY_EXPIRY_CODE_NEAREST,
    "REPLAY_MAX_OPTION_CALLS": REPLAY_MAX_OPTION_CALLS, "HTTP_TIMEOUT_SECONDS": HTTP_TIMEOUT_SECONDS,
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

import logging
import math
from datetime import timedelta

from data import (atm_strike, choose_expiry, day_int, expiry_pattern, expiry_rank, fetch_bars, int_day,
                  ist_from_epoch, minute_of, mhhmm, parse_rolling, past_expiries, strike_step, to_minute)
from feed import REQ_FULL, REQ_TICKER
from ofcore import FlowEngine
from rules import (candle_flow, confirm_ok, flow_signal, momentum_setup, option_right, premium_bar_exit,
                   premium_plan, slip_price, summarize, summary_line, trade_budget)
from runtime import FlowBars, Runtime, calendar_span, fmt, run_strategy

log = logging.getLogger("ofs.index")


class Underlying:
    """One index: its spot and futures contracts, order-flow engine, bars and (if traded) options."""

    def __init__(self, name, spot, fut, engine, trade, partner):
        self.name, self.spot, self.fut, self.engine = name, spot, fut, engine
        self.trade, self.partner = trade, partner
        self.bars = None
        self.expiry = None
        self.step = 0.0
        self.strikes = []
        self.flow = {}                # (day, candle end minute) -> (z, cvd share)
        self.tape = {}                # strike -> {"CE": Contract, "PE": Contract} subscribed for the tape
        self.counts = {"candles": 0, "signals": 0, "unconfirmed": 0, "tape_veto": 0, "entries": 0}


class IndexOptions(Runtime):
    def __init__(self, cfg):
        super().__init__(cfg, "NSE_OPT")
        c = cfg
        self.mode = str(c.OPTION_MODE).upper()
        if self.mode not in ("SELL", "BUY"):
            raise ValueError("OPTION_MODE must be SELL or BUY (got %r)" % c.OPTION_MODE)
        self.traded = [str(x).upper() for x in c.TRADE_UNDERLYINGS]
        if not self.traded:
            raise ValueError("TRADE_UNDERLYINGS is empty")
        names = list(self.traded)
        for n in self.traded:
            partner = str((c.CONFIRM_WITH or {}).get(n) or "").upper()
            if partner and partner not in names:
                names.append(partner)
        self.names = names
        self.tape_mode = str(c.OPTION_TAPE_MODE).lower()
        if self.tape_mode not in ("veto", "log", "off"):
            raise ValueError("OPTION_TAPE_MODE must be veto, log or off (got %r)" % c.OPTION_TAPE_MODE)
        self.p = momentum_setup(c.M_Z_MIN, c.M_Z_MAX, c.M_SLOPE_MIN, c.M_CVD_MIN, c.M_OR_BREAK, c.M_DELTA_MIN,
                                c.M_SLOPE_CANDLES)
        self.entry_start = to_minute(c.ENTRY_START)
        self.entry_end = to_minute(c.ENTRY_END)
        self.u = {}

    # ------------------------------------------------------------------ setup
    def banner(self):
        c = self.cfg
        conf = ", ".join("%s confirmed by %s" % (n, (c.CONFIRM_WITH or {}).get(n) or "nothing") for n in self.traded)
        return ["Signal: momentum on %d-min futures candles: close %.1f-%.1f sd beyond VWAP, VWAP slope >= %.2f ATR in "
                "%d candles, session CVD >= %.0f%% of volume%s; %s" % (
                    int(c.CANDLE_MINUTES), float(c.M_Z_MIN), float(c.M_Z_MAX), float(c.M_SLOPE_MIN),
                    int(c.M_SLOPE_CANDLES), 100 * float(c.M_CVD_MIN), ", opening range broken" if c.M_OR_BREAK else "",
                    conf),
                "Trade: %s %d lot ATM %s (expiry >= %d day away), entries %s-%s, premium target %g%%, stop %g%% (exchange "
                "order), time stop %g min, option tape: %s" % (
                    self.mode, int(c.LOTS), "PE on bullish / CE on bearish" if self.mode == "SELL" else
                    "CE on bullish / PE on bearish", max(1, int(c.OPTION_MIN_DAYS_TO_EXPIRY)), c.ENTRY_START,
                    c.ENTRY_END, float(c.TARGET_PCT), float(c.STOP_PCT), float(c.TIME_STOP_MINUTES), self.tape_mode),
                "Per trade: risk at most %s (a trade is skipped when that only allows a stop tighter than %g%% of the "
                "premium)" % ("Rs %.0f" % float(c.MAX_RISK_PER_TRADE) if float(c.MAX_RISK_PER_TRADE or 0) > 0
                              else "the day's remaining budget", float(c.MIN_STOP_PCT))]

    def master_keep(self, df):
        names = set(self.names)
        nse = df["EXCH_ID"] == "NSE"
        idx = (df["SEGMENT"] == "I") & df["SYMBOL_NAME"].isin(names)
        drv = df["INSTRUMENT"].isin(["FUTIDX", "OPTIDX"]) & df["UNDERLYING_SYMBOL"].isin(names)
        return nse & (idx | drv)

    def make_engine(self, name):
        return FlowEngine(candle_minutes=int(self.cfg.CANDLE_MINUTES), session_start=self.session_start,
                          bin_size=(self.cfg.PROFILE_BIN or {}).get(name), tick=0.05)

    def setup_instruments(self):
        c = self.cfg
        for name in self.names:
            spot = self.master.index(name)
            fut = self.master.future(name, self.today, "NSE", "FUTIDX", bool(c.FUT_ROLL_ON_EXPIRY_DAY))
            u = Underlying(name, spot, fut, self.make_engine(name), name in self.traded,
                           str((c.CONFIRM_WITH or {}).get(name) or "").upper())
            u.bars = FlowBars(self, fut, self.session_start, self.session_end)
            self.live.register(fut.security_id, fut.segment, bars=True)
            self.live.register(spot.security_id, spot.segment)
            if u.trade:
                exps = self.master.option_expiries(name)
                u.expiry = choose_expiry(exps, self.today, int(c.OPTION_MIN_DAYS_TO_EXPIRY))
                if u.expiry is None:
                    log.critical("%s: no option expiry at least %s day(s) away in the instrument master", name,
                                 c.OPTION_MIN_DAYS_TO_EXPIRY)
                    return False
                u.strikes = self.master.option_strikes(name, u.expiry, "CE")
                u.step = strike_step(u.strikes)
            self.u[name] = u
            log.info("%s: index id=%s | future %s id=%s expiry %s%s", name, spot.security_id, fut.label(),
                     fut.security_id, fut.expiry,
                     " | options expiry %s, strikes every %g, lot %s" % (
                         u.expiry, u.step, self.option_lot(u)) if u.trade else " (confirmation only)")
        return True

    def option_lot(self, u):
        con = self.master.option(u.name, u.expiry, u.strikes[len(u.strikes) // 2], "CE") if u.strikes else None
        return con.lot_size if con is not None else "?"

    def subscriptions(self):
        out = []
        for u in self.u.values():
            out.append((u.fut.segment, u.fut.security_id, REQ_FULL))
            out.append((u.spot.segment, u.spot.security_id, REQ_TICKER))
        return out

    def warmup(self):
        c = self.cfg
        now_ts = self.clock.ts()
        span = calendar_span(self.cal, self.today, int(c.WARMUP_SESSIONS))
        for u in self.u.values():
            bars, res = fetch_bars(self.broker, u.fut, self.today - timedelta(days=span), self.today, now_ts)
            if not bars:
                log.critical("%s: no futures history (%s)", u.name, res.short() if res is not None else "no answer")
                return False
            n_today = 0
            for b in bars:
                if b[1] < self.session_start or b[1] >= self.session_end:
                    continue
                u.engine.add_bar(b[0], b[1], b[2], b[3], b[4], b[5], b[6])
                n_today += b[0] == day_int(self.today)
            last = bars[-1]
            if last[0] == day_int(self.today):
                u.bars.seed(self.epoch_at(last[1] + 1))
            else:
                u.bars.seed(self.epoch_at(self.session_start))
            hist = u.engine.session_history()
            for k in hist:
                u.flow[(k.day, k.end)] = candle_flow([x for x in hist if x.end <= k.end])
            log.info("%s warm-up: %d bars (%d today), %d candles, sigma %.2f, previous session POC %s VA %s-%s",
                     u.name, len(bars), n_today, len(u.engine.candles), u.engine.sigma(),
                     fmt(u.engine.prev_levels[0] if u.engine.prev_levels else None),
                     fmt(u.engine.prev_levels[2] if u.engine.prev_levels else None),
                     fmt(u.engine.prev_levels[1] if u.engine.prev_levels else None))
        return True

    # --------------------------------------------------------------- minutes
    def on_minute(self, b):
        now_ts = self.clock.ts()
        new = {}
        for u in self.u.values():
            for bar in u.bars.pull(b, now_ts):
                for k in u.engine.add_bar(bar[0], bar[1], bar[2], bar[3], bar[4], bar[5], bar[6], 0.0, bar[7]):
                    new.setdefault(u.name, []).append(k)
            k = self.close_stale_candle(u)
            if k is not None:
                new.setdefault(u.name, []).append(k)
            for k in new.get(u.name, []):
                hist = [x for x in u.engine.session_history() if x.end <= k.end]
                u.flow[(k.day, k.end)] = candle_flow(hist)
                u.counts["candles"] += 1
                log.info("CANDLE %s %s", u.name, k.brief())
        for name in self.traded:
            for k in new.get(name, []):
                self.evaluate(self.u[name], k)
        self.update_tape_strikes()
        self.stop_if_done(minute_of(ist_from_epoch(b)), self.entry_end)

    def close_stale_candle(self, u):
        """Close the open candle once the bars have moved past its end (a skipped last minute)."""
        eng = u.engine
        if eng._cur is None or u.bars.next_ts is None:
            return None
        nxt = minute_of(ist_from_epoch(u.bars.next_ts))
        if day_int(ist_from_epoch(u.bars.next_ts).date()) != eng.day:
            nxt = 24 * 60
        return eng.close_if_due(nxt)

    def evaluate(self, u, k):
        c = self.cfg
        if not (self.entry_start <= k.end <= self.entry_end):
            return
        hist = list(u.engine.candles)[-160:]
        sig, why = flow_signal(hist, self.p)
        if sig is None:
            return
        u.counts["signals"] += 1
        partner = self.u.get(u.partner) if u.partner else None
        other = partner.flow.get((k.day, k.end)) if partner is not None else None
        if partner is not None and not confirm_ok(sig.side, other, float(c.CONFIRM_Z_MIN), float(c.CONFIRM_CVD_MIN)):
            u.counts["unconfirmed"] += 1
            log.info("SIGNAL %s %s %s not confirmed by %s (%s) | %s", u.name, sig.side, mhhmm(k.end), partner.name,
                     "z %+.2f, CVD %+.1f%%" % (other[0], 100 * other[1]) if other else "no candle", sig.why)
            return
        right = option_right(sig.side, self.mode)
        log.info("SIGNAL %s %s at %s -> %s %s | %s%s", u.name, sig.side, mhhmm(k.end), self.mode, right, sig.why,
                 " | %s z %+.2f CVD %+.1f%%" % (partner.name, other[0], 100 * other[1]) if other else "")
        if self.risk.entries >= int(c.MAX_ENTRIES_PER_DAY) or self.positions:
            log.info("NO ENTRY %s: %s", u.name, "position open" if self.positions else "max entries reached")
            return
        spot = self.spot_price(u)
        if not spot:
            log.warning("NO ENTRY %s: no index price", u.name)
            return
        strikes = self.master.option_strikes(u.name, u.expiry, right)
        strike = atm_strike(spot, strikes)
        con = self.master.option(u.name, u.expiry, strike, right) if strike is not None else None
        if con is None:
            log.warning("NO ENTRY %s: ATM %s %s %s not in the instrument master", u.name, strike, right, u.expiry)
            return
        tape_note = self.tape_check(con, right)
        if tape_note.startswith("VETO"):
            u.counts["tape_veto"] += 1
            log.info("NO ENTRY %s %s: option tape %s", u.name, con.label(), tape_note)
            return
        side = "SELL" if self.mode == "SELL" else "BUY"
        qty = int(c.LOTS) * int(con.lot_size)
        short = side == "SELL"

        def plan(fill):
            est = self.charges.round_trip(fill * qty, fill * qty)
            return premium_plan(fill, short, float(c.TARGET_PCT) / 100.0, float(c.STOP_PCT) / 100.0,
                                float(c.MIN_STOP_PCT) / 100.0, self.trade_budget(), qty, est,
                                con.tick_size, self.budget_label())
        pos = self.open_position(u.name, con, side, qty, qty, plan,
                                 "%s %s %s (index %.2f) | tape %s" % (sig.kind, sig.side, sig.level, spot, tape_note),
                                 {"note": "%s %s" % (sig.side, sig.level)})
        if pos is not None and pos.status == "OPEN":
            pos.deadline_ts = pos.entry_ts + 60.0 * float(c.TIME_STOP_MINUTES)
            u.counts["entries"] += 1

    def spot_price(self, u):
        q = self.live.quote(u.spot.security_id)
        if q is not None and q[0] and q[3] <= 5:
            return q[0]
        ltp, _, _ = self.om.quote(u.spot)
        return ltp

    # ------------------------------------------------------------ option tape
    def update_tape_strikes(self):
        """Keep the ATM and neighbouring CE / PE of each traded index subscribed, so their tape is there when a
        signal comes."""
        if self.tape_mode == "off":
            return
        for u in self.u.values():
            if not u.trade or not u.strikes:
                continue
            q = self.live.quote(u.spot.security_id)
            if q is None or not q[0]:
                continue
            atm = atm_strike(q[0], u.strikes)
            want = {s for s in u.strikes if abs(s - atm) <= u.step + 1e-6}
            for s in want - set(u.tape):
                u.tape[s] = {}
                for right in ("CE", "PE"):
                    con = self.master.option(u.name, u.expiry, s, right)
                    if con is not None:
                        u.tape[s][right] = con
                        self.subscribe(con, REQ_FULL, tape=True)
            if len(u.tape) > 7:                       # keep the subscription list short
                for s in sorted(u.tape, key=lambda x: abs(x - atm))[7:]:
                    for con in u.tape[s].values():
                        held = any(p.contract.security_id == con.security_id for p in self.positions.values())
                        if not held and self.feed is not None:
                            self.feed.unsubscribe(con.segment, con.security_id)
                    del u.tape[s]

    def tape_check(self, con, right):
        """'VETO ...' when the option's tape fights the trade (OPTION_TAPE_MODE veto), else a short note."""
        c = self.cfg
        if self.tape_mode == "off":
            return "off"
        buy, sell, n = self.live.tape(con.security_id, self.clock.ts() - float(c.TAPE_LOOKBACK_SECONDS))
        tot = buy + sell
        if n < int(c.TAPE_MIN_TRADES) or tot <= 0:
            return "too few trades (%d)" % n
        against = buy / tot if self.mode == "SELL" else sell / tot
        note = "buy %.0f%% / sell %.0f%% of %d trades" % (100 * buy / tot, 100 * sell / tot, n)
        if self.tape_mode == "veto" and against >= float(c.TAPE_VETO_SHARE):
            return "VETO: %s (%.0f%% against >= %.0f%%)" % (note, 100 * against, 100 * float(c.TAPE_VETO_SHARE))
        return note

    # ---------------------------------------------------------------- exits
    def exit_reason(self, pos, ts, ltp):
        if ltp and pos.target is not None:
            if (not pos.long and ltp <= pos.target) or (pos.long and ltp >= pos.target):
                return "target: premium %.2f reached %.2f" % (ltp, pos.target)
        if pos.deadline_ts and ts >= pos.deadline_ts:
            return "time stop: %g min" % float(self.cfg.TIME_STOP_MINUTES)
        return ""

    def max_hold_minutes(self):
        return float(self.cfg.TIME_STOP_MINUTES) or None

    def adopt_plan(self, pos):
        c = self.cfg
        est = self.charges.round_trip(pos.entry_price * pos.units, pos.entry_price * pos.units)
        stop, target, _ = premium_plan(pos.entry_price, not pos.long, float(c.TARGET_PCT) / 100.0,
                                       float(c.STOP_PCT) / 100.0, 0.0, self.trade_budget() + est, pos.units,
                                       est, pos.tick)
        pos.deadline_ts = pos.entry_ts + 60.0 * float(c.TIME_STOP_MINUTES)
        return stop, target

    def trade_budget(self):
        """Loss one new trade may take: the day's remaining budget, at most MAX_RISK_PER_TRADE."""
        return trade_budget(self.risk.remaining_budget(), self.cfg.MAX_RISK_PER_TRADE)

    def budget_label(self):
        day = self.risk.remaining_budget()
        cap = float(self.cfg.MAX_RISK_PER_TRADE or 0)
        return "per-trade cap" if 0 < cap < day else "daily budget"

    def health_extra(self):
        return "| bars " + " ".join("%s feed %d api %d skipped %d" % (u.name, u.bars.counts["feed"],
                                                                        u.bars.counts["api"], u.bars.counts["skipped"])
                                    for u in self.u.values())

    def data_seen_today(self):
        return any((self.live.snapshot(u.fut.security_id) or {}).get("packets") for u in self.u.values()) or \
            any(u.engine.day == day_int(self.today) for u in self.u.values())

    def eod_extra(self):
        return ["Signals %-9s candles=%d momentum signals=%d not confirmed=%d tape vetoes=%d entries=%d"
                % (u.name, u.counts["candles"], u.counts["signals"], u.counts["unconfirmed"], u.counts["tape_veto"],
                   u.counts["entries"]) for u in self.u.values()]

    # ================================================================ replay
    def replay(self, days):
        """Replay the rules over the last `days` sessions of Dhan's 1-minute history: the futures' order flow as
        live, each trade priced on the real 1-minute bars of the option the strategy would have traded."""
        c = self.cfg
        days = max(1, min(60, int(days)))
        now_ts = self.clock.ts()
        span = calendar_span(self.cal, self.today, days + int(c.WARMUP_SESSIONS) + 1)
        start = self.today - timedelta(days=span)
        for name in self.names:
            spot = self.master.index(name)
            fut = self.master.future(name, self.today, "NSE", "FUTIDX", bool(c.FUT_ROLL_ON_EXPIRY_DAY))
            self.u[name] = Underlying(name, spot, fut, self.make_engine(name), name in self.traded,
                                      str((c.CONFIRM_WITH or {}).get(name) or "").upper())
        cands, spots = {}, {}
        for u in self.u.values():
            bars, res = fetch_bars(self.broker, u.fut, start, self.today, now_ts)
            log.info("REPLAY %s future %s: %d bars %s", u.name, u.fut.label(), len(bars),
                     "" if bars else (res.short() if res is not None else ""))
            out = []
            for b in bars:
                if self.session_start <= b[1] < self.session_end:
                    out.extend(u.engine.add_bar(b[0], b[1], b[2], b[3], b[4], b[5], b[6]))
            cands[u.name] = out
            for i, k in enumerate(out):
                ses = [x for x in out[max(0, i - 80):i + 1] if x.day == k.day]
                u.flow[(k.day, k.end)] = candle_flow(ses)
            if u.trade:
                sb, _ = fetch_bars(self.broker, u.spot, start, self.today, now_ts)
                spots[u.name] = {(b[0], b[1]): b for b in sb}
        all_days = sorted({k.day for v in cands.values() for k in v})
        full = [d for d in all_days if sum(1 for k in cands[self.traded[0]] if k.day == d) >= 60]
        rdays = full[-days:]
        if not rdays:
            log.critical("REPLAY: no complete sessions in the futures history")
            return
        log.info("REPLAY %d sessions %s .. %s (futures history of the current contract; it may be thinly traded in "
                 "its first weeks)", len(rdays), int_day(rdays[0]), int_day(rdays[-1]))
        book = OptionBook(self, rdays)
        variants = [("as configured", {}),
                    ("no confirmation", {"confirm": False}),
                    ("OPTION_MODE %s" % ("BUY" if self.mode == "SELL" else "SELL"),
                     {"mode": "BUY" if self.mode == "SELL" else "SELL"})]
        for title, over in variants:
            trades = self.replay_rules(cands, spots, set(rdays), book, over)
            s = summarize(trades)
            if not over:
                for t in trades:
                    log.info("REPLAY TRADE %s %s %s %s %s strike %g %s exp %s | in %.2f out %.2f | %s | net Rs %+.0f "
                             "(charges %.0f)%s", int_day(t["day"]), mhhmm(t["entry_min"]), t["inst"], t["side"],
                             t["right"], t["strike"], t["action"], t["expiry"], t["entry"], t["exit"], t["reason"],
                             t["net"], t["charges"], " [%s]" % t["source"])
                for d in rdays:
                    dn = [t["net"] for t in trades if t["day"] == d]
                    if dn:
                        log.info("REPLAY DAY %s trades %d net Rs %+.0f", int_day(d), len(dn), sum(dn))
            log.info("REPLAY RESULT [%s]: %s", title, summary_line(s))
            if book.calls >= int(c.REPLAY_MAX_OPTION_CALLS):
                log.warning("REPLAY: option-data call limit reached; later variants are partial")
        if book.missing:
            log.info("REPLAY: trades not priced (no option data): %s", book.missing)
        book.log_checks()
        log.info("REPLAY done: %d option-data calls. Live decisions also use the ATM option tape (not replayable).",
                 book.calls)

    def replay_rules(self, cands, spots, rdays, book, over):
        c = self.cfg
        mode = over.get("mode", self.mode)
        confirm = over.get("confirm", True)
        stream = sorted((k.day, k.end, name, i) for name in self.traded for i, k in enumerate(cands[name])
                        if k.day in rdays)
        trades, busy, nday, pday = [], (0, 0), {}, {}
        cap = float(c.DAILY_LOSS_CAP)
        for day, end, name, i in stream:
            if (day, end) < busy or not (self.entry_start <= end <= self.entry_end):
                continue
            if nday.get(day, 0) >= int(c.MAX_ENTRIES_PER_DAY) or pday.get(day, 0.0) <= -cap:
                continue
            u = self.u[name]
            hist = cands[name][max(0, i - 159):i + 1]
            sig, _ = flow_signal(hist, self.p)
            if sig is None:
                continue
            if confirm and u.partner:
                if not confirm_ok(sig.side, self.u[u.partner].flow.get((day, end)), float(c.CONFIRM_Z_MIN),
                                  float(c.CONFIRM_CVD_MIN)):
                    continue
            sb = spots.get(name, {}).get((day, end)) or spots.get(name, {}).get((day, end - 1))
            if sb is None:
                book.miss("no index bar")
                continue
            spot = sb[2] if sb[1] == end else sb[5]
            right = option_right(sig.side, mode)
            t = self.replay_trade(book, u, day, end, spot, right, mode,
                                  trade_budget(cap + pday.get(day, 0.0), c.MAX_RISK_PER_TRADE))
            if t is None:
                continue
            t.update({"inst": name, "side": sig.side})
            trades.append(t)
            nday[day] = nday.get(day, 0) + 1
            pday[day] = pday.get(day, 0.0) + t["net"]
            busy = (day, t["exit_min"] + int(c.COOLDOWN_MINUTES))
        return trades

    def replay_trade(self, book, u, day, end, spot, right, mode, budget):
        c = self.cfg
        ser, info = book.series(u, day, end, spot, right)
        if ser is None:
            book.miss(info)
            return None
        strike, expiry, source, lot = info
        if end not in ser:
            book.miss("no option bar at entry")
            return None
        short = mode == "SELL"
        p0 = ser[end][0]
        fill = slip_price(p0, float(c.REPLAY_SLIPPAGE_PCT) / 100.0, float(c.REPLAY_SLIPPAGE_MIN), not short)
        qty = int(c.LOTS) * lot
        est = self.charges.round_trip(fill * qty, fill * qty)
        stop, target, why = premium_plan(fill, short, float(c.TARGET_PCT) / 100.0, float(c.STOP_PCT) / 100.0,
                                         float(c.MIN_STOP_PCT) / 100.0, budget, qty, est, 0.05)
        if stop is None:
            book.miss("budget too small for the stop")
            return None
        deadline = end + int(float(c.TIME_STOP_MINUTES))
        res = None
        last = None
        for m in sorted(x for x in ser if x >= end):
            o, h, l, cl = ser[m]
            last = (m, cl)
            if m >= self.squareoff or m >= deadline:
                res = ("time stop" if m >= deadline and m < self.squareoff else "EOD square-off", o, m)
                break
            hit = premium_bar_exit(o, h, l, short, stop, target)
            if hit:
                res = (hit[0], hit[1], m + 1)
                break
        if res is None:
            if last is None:
                book.miss("no option bars after entry")
                return None
            res = ("end of data", last[1], last[0] + 1)
        reason, px, xm = res
        out = slip_price(px, float(c.REPLAY_SLIPPAGE_PCT) / 100.0, float(c.REPLAY_SLIPPAGE_MIN), short)
        if short:
            gross, ch = (fill - out) * qty, self.charges.round_trip(out * qty, fill * qty)
        else:
            gross, ch = (out - fill) * qty, self.charges.round_trip(fill * qty, out * qty)
        return {"day": day, "entry_min": end, "exit_min": xm, "right": right, "strike": strike, "expiry": expiry,
                "action": "SELL" if short else "BUY", "entry": fill, "exit": out, "reason": reason,
                "net": gross - ch, "charges": ch, "source": source}


class OptionBook:
    """1-minute bars of the options the replay trades: an expired contract from Dhan's expired-options (rolling)
    data, whose series are relative to each minute's ATM ("ATM", "ATM+1", ...) and are followed by strike; a
    contract still listed from the intraday data of its security id."""

    def __init__(self, rt, rdays):
        self.rt = rt
        self.calls = 0
        self.cache = {}
        self.missing = {}
        self.checks = []
        self.sign = {}
        self.exp = {}
        for u in rt.u.values():
            if not u.trade:
                continue
            listed = rt.master.option_expiries(u.name)
            if not listed:
                continue
            kind, wd = expiry_pattern(listed)
            first = int_day(rdays[0]) - timedelta(days=7)
            past = past_expiries("WEEK" if kind == "WEEK" else "MONTH", wd, first, rt.today, rt.cal)
            allx = sorted(set([e for e in past if e < rt.today] + listed))
            self.exp[u.name] = (kind, allx, listed)
            log.info("REPLAY %s options: %s expiries on weekday %d; expiries assumed for past days: %s", u.name,
                     kind, wd, ", ".join(str(e) for e in allx if e < rt.today)[-200:] or "none")

    def miss(self, why):
        self.missing[why] = self.missing.get(why, 0) + 1

    def _get(self, key, fn):
        if key in self.cache:
            return self.cache[key]
        if self.calls >= int(self.rt.cfg.REPLAY_MAX_OPTION_CALLS):
            return None
        self.calls += 1
        try:
            val = fn()
        except Exception as e:
            log.warning("REPLAY option data error %s: %s", type(e).__name__, str(e)[:200])
            val = None
        self.cache[key] = val
        return val

    def series(self, u, day, end, spot, right):
        """({minute: (o, h, l, c)} of the option traded, (strike, expiry, source, lot)) or (None, reason).
        `day` is the int YYYYMMDD day of the replay (the helpers and the cache keys take it in that form)."""
        rt = self.rt
        if u.name not in self.exp:
            return None, "no listed expiries"
        kind, allx, listed = self.exp[u.name]
        d = int_day(day)
        exp, rank = expiry_rank(allx, d, int(rt.cfg.OPTION_MIN_DAYS_TO_EXPIRY))
        if exp is None:
            return None, "no expiry"
        if exp >= rt.today and exp in listed:
            strikes = rt.master.option_strikes(u.name, exp, right)
            k = atm_strike(spot, strikes)
            con = rt.master.option(u.name, exp, k, right) if k is not None else None
            if con is None:
                return None, "listed contract not found"
            ser = self._get(("list", con.security_id, day), lambda: self._listed(con, day))
            if not ser:
                return None, "no listed option bars"
            return ser, (k, exp, "listed", con.lot_size)
        exp_no = rank - 1 + int(rt.cfg.REPLAY_EXPIRY_CODE_NEAREST)
        flag = "WEEK" if kind == "WEEK" else "MONTH"
        atm = self._get(("roll", u.name, day, flag, exp_no, "ATM", right),
                        lambda: self._rolling(u, day, flag, exp_no, "ATM", right))
        if not atm or end not in atm:
            return None, "no expired-option bars"
        strike = atm[end][4]
        self._check(u, day, end, atm, exp, right)
        step = strike_step(sorted({v[4] for v in atm.values()})) or (50.0 if u.name == "NIFTY" else 100.0)
        lot = self.lot(u)
        out = {}
        for m, v in atm.items():
            if abs(v[4] - strike) < 1e-6:
                out[m] = v[:4]
        need = sorted({int(round((strike - v[4]) / step)) for m, v in atm.items() if m >= end and
                       abs(v[4] - strike) >= 1e-6})
        for j in need:
            if abs(j) > 3:
                continue
            for s in ([self.sign.get(right)] if self.sign.get(right) else [1, -1]):
                lab = "ATM%+d" % (j * s)
                ser = self._get(("roll", u.name, day, flag, exp_no, lab, right),
                                lambda lab=lab: self._rolling(u, day, flag, exp_no, lab, right))
                hits = {m: v for m, v in (ser or {}).items() if abs(v[4] - strike) < 1e-6}
                if hits:
                    self.sign[right] = s
                    for m, v in hits.items():
                        out.setdefault(m, v[:4])
                    break
        return out, (strike, exp, "expired exp_no %d" % exp_no, lot)

    def lot(self, u):
        listed = self.exp[u.name][2]
        con = None
        for e in listed:
            ks = self.rt.master.option_strikes(u.name, e, "CE")
            if ks:
                con = self.rt.master.option(u.name, e, ks[len(ks) // 2], "CE")
                break
        return con.lot_size if con is not None else 1

    def _listed(self, con, d):
        bars, res = fetch_bars(self.rt.broker, con, int_day(d), int_day(d), self.rt.clock.ts())
        return {b[1]: (b[2], b[3], b[4], b[5]) for b in bars if b[0] == d}

    def _rolling(self, u, d, flag, exp_no, label, right):
        day = int_day(d)
        r = self.rt.broker.rolling_option(u.spot.security_id, "NSE_FNO", "OPTIDX", flag, exp_no, label,
                                          "CALL" if right == "CE" else "PUT", day.isoformat(),
                                          (day + timedelta(days=1)).isoformat())
        if not r.ok:
            log.warning("REPLAY expired options %s %s %s %s exp_no %d: %s", u.name, day, label, right, exp_no, r.short())
            return None
        ser = parse_rolling(r.data, right)
        if ser is None:
            return None
        out = {}
        for i in range(len(ser["ts"])):
            if int(ser["day"][i]) == d:
                out[int(ser["minute"][i])] = (float(ser["open"][i]), float(ser["high"][i]), float(ser["low"][i]),
                                              float(ser["close"][i]), float(ser["strike"][i]), float(ser["iv"][i]),
                                              float(ser["spot"][i]))
        return out

    def _check(self, u, d, end, atm, exp, right):
        """Days to expiry the premium implies (from Dhan's own IV and spot) next to the expiry assumed."""
        if len(self.checks) >= 8 or end not in atm:
            return
        o, h, l, cl, k, iv, spot = atm[end]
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
        left = (exp - int_day(d)).days + (15 * 60 + 30 - end) / 1440.0
        self.checks.append((u.name, int_day(d), right, exp, implied, left))

    def log_checks(self):
        if not self.checks:
            return
        gaps = sorted(a - b for _, _, _, _, a, b in self.checks)
        med = gaps[len(gaps) // 2]
        for name, d, right, exp, a, b in self.checks:
            log.info("REPLAY expiry check %s %s %s: premium implies %.1f days to expiry, expiry assumed %s (%.1f days)",
                     name, d, right, a, exp, b)
        if med > 3.5:
            log.warning("REPLAY expiry check: the expired-option premiums look about an expiry further out than "
                        "assumed (median +%.1f days): try REPLAY_EXPIRY_CODE_NEAREST = 0", med)
        else:
            log.info("REPLAY expiry check: premiums consistent with the expiries assumed (median %+.1f days)", med)


def run(overrides=None):
    return run_strategy(IndexOptions, _CONFIG, overrides)


if __name__ == "__main__":
    run()
