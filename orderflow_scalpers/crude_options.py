# =============================================================================
# OF Crude Options v1  -  Dhan Cloud strategy (Python 3.11, DhanHQ v2, dhanhq SDK)
#
# Order-flow momentum on 5-minute candles of the MCX CRUDEOIL future (bulk-volume-classified delta, cumulative
# delta, session VWAP from 09:00, value area), traded in the evening session with 1 lot of the ATM CRUDEOILM
# option (10 barrels): BUY the CE on a bullish signal / the PE on a bearish one (OPTION_MODE "SELL" sells the
# opposite option instead). Entries 18:00-22:30 (none around the Wednesday US EIA inventory report), at most
# 1 a day; exits on the premium (target 40 %, exchange stop 30 %, cut to the day's loss budget), 120-minute
# time stop, square-off 23:00. Daily loss cap Rs 2,000. Once flat with no entry left today (the day's entry made,
# loss cap hit, or after 22:30) it writes the day's report and stops (credits).
#
# BACKTEST WARNING: on 2018-2022 data this strategy LOST money in every variant tested (see README.md): run it
# in DRY_RUN (paper) only. REPLAY_DAYS > 0 replays it over Dhan's recent history instead of trading.
# =============================================================================

# ============================== CONFIG (edit here) ===========================
# Flat assignments only (safe to edit in the Dhan Cloud browser editor).

# --- run mode ------------------------------------------------------------------------------------------
DRY_RUN = True                     # True: paper trading, no order is ever sent. Live orders need False here
                                   #   AND the Global Variable DRY_RUN not "true".
TAG_PREFIX = "OFCR1"
STRATEGY_NAME = "OF Crude Options v1"
REPLAY_DAYS = 0                    # >0: do not trade; replay over the last N sessions of Dhan's history, then stop
                                   #   (max 40; real option prices where the contract is still listed, else a
                                   #   Black-Scholes estimate)

# --- instruments -------------------------------------------------------------------------------------------
FLOW_FUTURE = "CRUDEOIL"           # order flow read from this MCX future (100 bbl: far more volume than the mini)
OPTION_UNDERLYING = "CRUDEOILM"    # options traded (CRUDEOILM: on the 10-barrel mini future)
OPTION_MODE = "BUY"                # BUY: buy CE on bullish / PE on bearish signals | SELL: sell PE / CE
LOTS = 1
MCX_ORDER_QTY_MODE = "lots"        # quantity sent with MCX orders: "lots" (1 = one lot) or "units" (lots x the
                                   #   master's lot size). "lots" is the safe default: if Dhan wants units the
                                   #   order is rejected, it can never be 10x too big. See README.
UNITS_PER_LOT = 10                 # barrels per CRUDEOILM lot (P&L = premium change x this)
OPTION_MIN_TRADING_DAYS = 2        # trade the nearest expiry with at least this many trading days left
FUT_ROLL_ON_EXPIRY_DAY = True
PROFILE_BIN = 2.0                  # volume-profile bin (Rs per barrel)
INSTRUMENT_MASTER_URL = "https://images.dhan.co/api-data/api-scrip-master-detailed.csv"

# --- session (IST) ---------------------------------------------------------------------------------------------
SESSION_START = "09:00"            # MCX session start: VWAP / CVD / value area count from here
SESSION_END = "auto"               # auto: 23:30 while the US is on summer time, else 23:55
ENTRY_START = "18:00"
ENTRY_END = "22:30"
SQUARE_OFF_TIME = "23:00"
EOD_SUMMARY_TIME = "23:05"
NO_DATA_CLOSED_AFTER = "18:15"     # no CRUDEOIL ticks by then: MCX closed today, stop
EIA_BLACKOUT = "19:45-21:30"       # no entries in this window on EIA_WEEKDAY (US crude inventory report)
EIA_WEEKDAY = 2                    # 0 = Monday ... 2 = Wednesday
HOLIDAYS = []                      # MCX full-day closures (YYYY-MM-DD); MCX trades the evening of most NSE holidays
CANDLE_MINUTES = 5
WARMUP_SESSIONS = 3

# --- signal: momentum with the order flow ------------------------------------------------------------------------
M_Z_MIN = 0.5
M_Z_MAX = 2.0
M_SLOPE_CANDLES = 6
M_SLOPE_MIN = 0.1
M_CVD_MIN = 0.0
M_OR_BREAK = True                  # close beyond the session's 15-minute opening range (09:00-09:15)
M_DELTA_MIN = 0.0

# --- exits on the option premium ---------------------------------------------------------------------------------
TARGET_PCT = 40.0
STOP_PCT = 30.0
MIN_STOP_PCT = 10.0
TIME_STOP_MINUTES = 120

# --- risk ----------------------------------------------------------------------------------------------------------
MAX_OPEN_POSITIONS = 1
MAX_ENTRIES_PER_DAY = 1
COOLDOWN_MINUTES = 10
DAILY_LOSS_CAP = 2000.0
MAX_SPREAD_PCT = 3.0               # CRUDEOILM options are wider than NIFTY's
CHECK_MARGIN = True
KILL_SWITCH_EXITS = True

# --- orders & stops ---------------------------------------------------------------------------------------------------
ENTRY_FILL_TIMEOUT_SECONDS = 10
SL_LIMIT_BUFFER_PCT = 5.0
SL_LIMIT_BUFFER_MIN_TICKS = 2
STOP_POLL_SECONDS = 2.0
POSITION_RECONCILE_SECONDS = 30
STOP_TRIGGER_GRACE_SECONDS = 3.0
EXIT_CHASE_SECONDS = 2.0
EXIT_MAX_ATTEMPTS = 8

# --- replay (REPLAY_DAYS) -----------------------------------------------------------------------------------------------
REPLAY_SLIPPAGE_PCT = 0.3
REPLAY_SLIPPAGE_MIN = 0.30
REPLAY_IV_MULT = 1.1               # model premium: implied vol = 20-day realised vol x this
REPLAY_MAX_OPTION_CALLS = 200

# --- API & infrastructure -----------------------------------------------------------------------------------------------
HTTP_TIMEOUT_SECONDS = 8
ORDER_RATE_PER_SEC = 8
DATA_RATE_PER_SEC = 1
NON_TRADING_RATE_PER_SEC = 10
QUOTE_MIN_INTERVAL_SECONDS = 1.05
OPTION_CHAIN_MIN_INTERVAL_SECONDS = 3.1
WS_STALE_SECONDS = 30
LOOP_SLEEP_SECONDS = 0.25
EVAL_DELAY_SECONDS = 2.0
API_REFRESH_DELAY_SECONDS = 25
API_REFRESH_SECONDS = 15
API_BAR_WAIT_SECONDS = 80
CHECK_DHAN_KILL_SWITCH = True
KILL_SWITCH_REFRESH_LEAD_SECONDS = 15

# --- Dhan Cloud variables (filled in when the run starts; never hardcode secrets) ---------------------------------------
CLIENT_ID = "{{CLIENT_ID}}"
ACCESS_TOKEN = "{{ACCESS_TOKEN}}"
TRADING_ENABLED_VAR = "{{TRADING_ENABLED}}"
KILL_SWITCH_URL_VAR = "{{KILL_SWITCH_URL}}"
DRY_RUN_VAR = "{{DRY_RUN}}"
# ============================ END OF CONFIG ==================================
_CONFIG = {    # every CONFIG setting above, by name (tests check this list is complete)
    "DRY_RUN": DRY_RUN, "TAG_PREFIX": TAG_PREFIX, "STRATEGY_NAME": STRATEGY_NAME, "REPLAY_DAYS": REPLAY_DAYS,
    "FLOW_FUTURE": FLOW_FUTURE, "OPTION_UNDERLYING": OPTION_UNDERLYING, "OPTION_MODE": OPTION_MODE, "LOTS": LOTS,
    "MCX_ORDER_QTY_MODE": MCX_ORDER_QTY_MODE, "UNITS_PER_LOT": UNITS_PER_LOT,
    "OPTION_MIN_TRADING_DAYS": OPTION_MIN_TRADING_DAYS, "FUT_ROLL_ON_EXPIRY_DAY": FUT_ROLL_ON_EXPIRY_DAY,
    "PROFILE_BIN": PROFILE_BIN, "INSTRUMENT_MASTER_URL": INSTRUMENT_MASTER_URL, "SESSION_START": SESSION_START,
    "SESSION_END": SESSION_END, "ENTRY_START": ENTRY_START, "ENTRY_END": ENTRY_END,
    "SQUARE_OFF_TIME": SQUARE_OFF_TIME, "EOD_SUMMARY_TIME": EOD_SUMMARY_TIME,
    "NO_DATA_CLOSED_AFTER": NO_DATA_CLOSED_AFTER, "EIA_BLACKOUT": EIA_BLACKOUT, "EIA_WEEKDAY": EIA_WEEKDAY,
    "HOLIDAYS": HOLIDAYS, "CANDLE_MINUTES": CANDLE_MINUTES, "WARMUP_SESSIONS": WARMUP_SESSIONS, "M_Z_MIN": M_Z_MIN,
    "M_Z_MAX": M_Z_MAX, "M_SLOPE_CANDLES": M_SLOPE_CANDLES, "M_SLOPE_MIN": M_SLOPE_MIN, "M_CVD_MIN": M_CVD_MIN,
    "M_OR_BREAK": M_OR_BREAK, "M_DELTA_MIN": M_DELTA_MIN, "TARGET_PCT": TARGET_PCT, "STOP_PCT": STOP_PCT,
    "MIN_STOP_PCT": MIN_STOP_PCT, "TIME_STOP_MINUTES": TIME_STOP_MINUTES, "MAX_OPEN_POSITIONS": MAX_OPEN_POSITIONS,
    "MAX_ENTRIES_PER_DAY": MAX_ENTRIES_PER_DAY, "COOLDOWN_MINUTES": COOLDOWN_MINUTES,
    "DAILY_LOSS_CAP": DAILY_LOSS_CAP, "MAX_SPREAD_PCT": MAX_SPREAD_PCT, "CHECK_MARGIN": CHECK_MARGIN,
    "KILL_SWITCH_EXITS": KILL_SWITCH_EXITS, "ENTRY_FILL_TIMEOUT_SECONDS": ENTRY_FILL_TIMEOUT_SECONDS,
    "SL_LIMIT_BUFFER_PCT": SL_LIMIT_BUFFER_PCT, "SL_LIMIT_BUFFER_MIN_TICKS": SL_LIMIT_BUFFER_MIN_TICKS,
    "STOP_POLL_SECONDS": STOP_POLL_SECONDS, "POSITION_RECONCILE_SECONDS": POSITION_RECONCILE_SECONDS,
    "STOP_TRIGGER_GRACE_SECONDS": STOP_TRIGGER_GRACE_SECONDS, "EXIT_CHASE_SECONDS": EXIT_CHASE_SECONDS,
    "EXIT_MAX_ATTEMPTS": EXIT_MAX_ATTEMPTS, "REPLAY_SLIPPAGE_PCT": REPLAY_SLIPPAGE_PCT,
    "REPLAY_SLIPPAGE_MIN": REPLAY_SLIPPAGE_MIN, "REPLAY_IV_MULT": REPLAY_IV_MULT,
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

from data import atm_strike, day_int, fetch_bars, int_day, ist_from_epoch, minute_of, mhhmm, to_minute, us_dst
from feed import REQ_FULL, REQ_QUOTE
from ofcore import FlowEngine, bs_price
from rules import (flow_signal, in_windows, momentum_setup, option_right, parse_windows, premium_bar_exit,
                   premium_plan, slip_price, summarize, summary_line)
from runtime import FlowBars, Runtime, calendar_span, fmt, run_strategy

log = logging.getLogger("ofs.crude")


class CrudeOptions(Runtime):
    def __init__(self, cfg):
        super().__init__(cfg, "MCX_OPT")
        c = cfg
        self.mode = str(c.OPTION_MODE).upper()
        if self.mode not in ("SELL", "BUY"):
            raise ValueError("OPTION_MODE must be SELL or BUY (got %r)" % c.OPTION_MODE)
        self.qty_mode = str(c.MCX_ORDER_QTY_MODE).lower()
        if self.qty_mode not in ("lots", "units"):
            raise ValueError("MCX_ORDER_QTY_MODE must be lots or units (got %r)" % c.MCX_ORDER_QTY_MODE)
        self.p = momentum_setup(c.M_Z_MIN, c.M_Z_MAX, c.M_SLOPE_MIN, c.M_CVD_MIN, c.M_OR_BREAK, c.M_DELTA_MIN,
                                c.M_SLOPE_CANDLES, stop_mode="candle", stop_buf_atr=0.15, stop_min_atr=0.4,
                                stop_max_atr=1.6)
        self.entry_start = to_minute(c.ENTRY_START)
        self.entry_end = to_minute(c.ENTRY_END)
        self.eia = parse_windows(c.EIA_BLACKOUT)
        self.fut = None           # CRUDEOIL future (order flow)
        self.ref = None           # CRUDEOILM future of the option's month (ATM reference)
        self.engine = None
        self.bars = None
        self.expiry = None
        self.counts = {"candles": 0, "signals": 0, "eia": 0, "entries": 0}
        self.calls = 0            # replay: option-data calls
        self.cache = {}

    def session_end_minute(self, d):
        s = str(self.cfg.SESSION_END).strip().lower()
        if s == "auto":
            return 23 * 60 + 30 if us_dst(d) else 23 * 60 + 55
        return to_minute(s)

    # ------------------------------------------------------------------ setup
    def banner(self):
        c = self.cfg
        return ["Signal: momentum on %d-min %s futures candles (session from %s): close %.1f-%.1f sd beyond VWAP, "
                "VWAP slope >= %.2f ATR, CVD >= %.0f%% of volume%s; no entries %s on weekday %d" % (
                    int(c.CANDLE_MINUTES), c.FLOW_FUTURE, c.SESSION_START, float(c.M_Z_MIN), float(c.M_Z_MAX),
                    float(c.M_SLOPE_MIN), 100 * float(c.M_CVD_MIN), ", opening range broken" if c.M_OR_BREAK else "",
                    c.EIA_BLACKOUT, int(c.EIA_WEEKDAY)),
                "Trade: %s %d lot ATM %s option (%s per lot, order quantity in %s), entries %s-%s, premium target %g%%, "
                "stop %g%%, time stop %g min, session end %s" % (
                    self.mode, int(c.LOTS), c.OPTION_UNDERLYING, int(c.UNITS_PER_LOT), self.qty_mode, c.ENTRY_START,
                    c.ENTRY_END, float(c.TARGET_PCT), float(c.STOP_PCT), float(c.TIME_STOP_MINUTES),
                    mhhmm(self.session_end)),
                "BACKTEST: this strategy lost money in 2018-2022 in every variant tested: keep DRY_RUN = True."]

    def master_keep(self, df):
        c = self.cfg
        und = {str(c.FLOW_FUTURE), str(c.OPTION_UNDERLYING)}
        return (df["EXCH_ID"] == "MCX") & df["INSTRUMENT"].isin(["FUTCOM", "OPTFUT"]) & \
            df["UNDERLYING_SYMBOL"].isin(und)

    def option_expiry(self):
        exps = self.master.option_expiries(str(self.cfg.OPTION_UNDERLYING), "MCX", "OPTFUT")
        for e in exps:
            if e > self.today and self.cal.trading_days_between(self.today, e) >= int(self.cfg.OPTION_MIN_TRADING_DAYS):
                return e
        return None

    def setup_instruments(self):
        c = self.cfg
        self.fut = self.master.future(str(c.FLOW_FUTURE), self.today, "MCX", "FUTCOM", bool(c.FUT_ROLL_ON_EXPIRY_DAY))
        self.expiry = self.option_expiry()
        if self.expiry is None:
            log.critical("No %s option expiry with %s trading days left in the instrument master", c.OPTION_UNDERLYING,
                         c.OPTION_MIN_TRADING_DAYS)
            return False
        futs = self.master.rows("MCX", "FUTCOM", str(c.OPTION_UNDERLYING))
        futs = futs[futs["_expiry"].notna() & (futs["_expiry"] >= self.expiry)].sort_values("_expiry")
        self.ref = self.master.contract(futs.iloc[0]) if not futs.empty else self.fut
        self.engine = FlowEngine(candle_minutes=int(c.CANDLE_MINUTES), session_start=self.session_start,
                                 bin_size=float(c.PROFILE_BIN), tick=1.0)
        self.bars = FlowBars(self, self.fut, self.session_start, self.session_end)
        self.live.register(self.fut.security_id, self.fut.segment, bars=True)
        self.live.register(self.ref.security_id, self.ref.segment)
        strikes = self.master.option_strikes(str(c.OPTION_UNDERLYING), self.expiry, "CE", "MCX", "OPTFUT")
        con = self.master.option(str(c.OPTION_UNDERLYING), self.expiry, strikes[len(strikes) // 2], "CE", "MCX",
                                 "OPTFUT") if strikes else None
        log.info("Flow future %s id=%s expiry %s | options %s expiry %s (%d trading days left), master lot %s, tick %s "
                 "| ATM from %s", self.fut.label(), self.fut.security_id, self.fut.expiry, c.OPTION_UNDERLYING,
                 self.expiry, self.cal.trading_days_between(self.today, self.expiry),
                 con.lot_size if con else "?", con.tick_size if con else "?", self.ref.label())
        return True

    def subscriptions(self):
        out = [(self.fut.segment, self.fut.security_id, REQ_FULL)]
        if self.ref.security_id != self.fut.security_id:
            out.append((self.ref.segment, self.ref.security_id, REQ_QUOTE))
        return out

    def warmup(self):
        c = self.cfg
        now_ts = self.clock.ts()
        span = calendar_span(self.cal, self.today, int(c.WARMUP_SESSIONS))
        bars, res = fetch_bars(self.broker, self.fut, self.today - timedelta(days=span), self.today, now_ts)
        if not bars:
            log.critical("No %s history (%s)", self.fut.label(), res.short() if res is not None else "no answer")
            return False
        n_today = 0
        for b in bars:
            if self.session_start <= b[1] < self.session_end_minute(int_day(b[0])):
                self.engine.add_bar(b[0], b[1], b[2], b[3], b[4], b[5], b[6])
                n_today += b[0] == day_int(self.today)
        last = bars[-1]
        self.bars.seed(self.epoch_at(last[1] + 1) if last[0] == day_int(self.today) else
                       self.epoch_at(self.session_start))
        log.info("Warm-up: %d bars (%d today), %d candles, sigma %.2f", len(bars), n_today, len(self.engine.candles),
                 self.engine.sigma())
        return True

    def data_seen_today(self):
        return bool((self.live.snapshot(self.fut.security_id) or {}).get("packets"))

    # --------------------------------------------------------------- minutes
    def on_minute(self, b):
        now_ts = self.clock.ts()
        new = []
        for bar in self.bars.pull(b, now_ts):
            new.extend(self.engine.add_bar(bar[0], bar[1], bar[2], bar[3], bar[4], bar[5], bar[6], 0.0, bar[7]))
        if self.engine._cur is not None and self.bars.next_ts is not None:
            k = self.engine.close_if_due(minute_of(ist_from_epoch(self.bars.next_ts)))
            if k is not None:
                new.append(k)
        for k in new:
            self.counts["candles"] += 1
            if k.end >= self.entry_start - 30:
                log.info("CANDLE %s %s", self.fut.symbol, k.brief())
            self.evaluate(k)
        self.stop_if_done(minute_of(ist_from_epoch(b)), self.entry_end)

    def eia_blocked(self, minute):
        return self.today.weekday() == int(self.cfg.EIA_WEEKDAY) and in_windows(minute, self.eia)

    def evaluate(self, k):
        c = self.cfg
        if not (self.entry_start <= k.end <= self.entry_end):
            return
        sig, _ = flow_signal(list(self.engine.candles)[-200:], self.p)
        if sig is None:
            return
        self.counts["signals"] += 1
        right = option_right(sig.side, self.mode)
        if self.eia_blocked(k.end):
            self.counts["eia"] += 1
            log.info("SIGNAL %s at %s ignored: EIA report window %s | %s", sig.side, mhhmm(k.end), c.EIA_BLACKOUT,
                     sig.why)
            return
        log.info("SIGNAL %s at %s -> %s %s | %s", sig.side, mhhmm(k.end), self.mode, right, sig.why)
        ref = self.ref_price()
        if not ref:
            log.warning("NO ENTRY: no %s price for the ATM strike", self.ref.label())
            return
        und = str(c.OPTION_UNDERLYING)
        strikes = self.master.option_strikes(und, self.expiry, right, "MCX", "OPTFUT")
        strike = atm_strike(ref, strikes)
        con = self.master.option(und, self.expiry, strike, right, "MCX", "OPTFUT") if strike is not None else None
        if con is None:
            log.warning("NO ENTRY: ATM %s %s %s not in the instrument master", strike, right, self.expiry)
            return
        side = "SELL" if self.mode == "SELL" else "BUY"
        order_qty = int(c.LOTS) * (1 if self.qty_mode == "lots" else int(con.lot_size))
        units = int(c.LOTS) * int(c.UNITS_PER_LOT)
        short = side == "SELL"

        def plan(fill):
            est = self.charges.round_trip(fill * units, fill * units)
            return premium_plan(fill, short, float(c.TARGET_PCT) / 100.0, float(c.STOP_PCT) / 100.0,
                                float(c.MIN_STOP_PCT) / 100.0, self.risk.remaining_budget(), units, est,
                                con.tick_size)
        pos = self.open_position("CRUDE", con, side, order_qty, units, plan,
                                 "%s %s (%s %.0f)" % (sig.kind, sig.side, self.ref.symbol, ref),
                                 {"note": "%s %s" % (sig.side, sig.level)})
        if pos is not None and pos.status == "OPEN":
            pos.deadline_ts = pos.entry_ts + 60.0 * float(c.TIME_STOP_MINUTES)
            self.counts["entries"] += 1

    def ref_price(self):
        for con in (self.ref, self.fut):
            q = self.live.quote(con.security_id)
            if q is not None and q[0] and q[3] <= 10:
                return q[0]
        ltp, _, _ = self.om.quote(self.ref)
        return ltp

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

    def units_for(self, contract, order_qty):
        c = self.cfg
        if self.qty_mode == "lots" or contract is None:
            return int(order_qty) * int(c.UNITS_PER_LOT)
        return int(order_qty) // max(1, int(contract.lot_size)) * int(c.UNITS_PER_LOT)

    def adopt_key(self, contract):
        return "CRUDE"

    def adopt_plan(self, pos):
        c = self.cfg
        est = self.charges.round_trip(pos.entry_price * pos.units, pos.entry_price * pos.units)
        stop, target, _ = premium_plan(pos.entry_price, not pos.long, float(c.TARGET_PCT) / 100.0,
                                       float(c.STOP_PCT) / 100.0, 0.0, self.risk.remaining_budget() + est, pos.units,
                                       est, pos.tick)
        pos.deadline_ts = pos.entry_ts + 60.0 * float(c.TIME_STOP_MINUTES)
        return stop, target

    def health_extra(self):
        return "| bars feed %d api %d skipped %d" % (self.bars.counts["feed"], self.bars.counts["api"],
                                                    self.bars.counts["skipped"]) if self.bars else ""

    def eod_extra(self):
        k = self.counts
        return ["Signals: candles=%d momentum signals=%d skipped for EIA=%d entries=%d" % (
            k["candles"], k["signals"], k["eia"], k["entries"])]

    # ================================================================ replay
    def replay(self, days):
        """Replay over the last `days` sessions of the current CRUDEOIL future's 1-minute history. Option prices:
        the real 1-minute bars of the CRUDEOILM option while its contract is still listed, else Black-Scholes on
        the futures price (IV = 20-day realised volatility x REPLAY_IV_MULT, labelled 'model')."""
        c = self.cfg
        days = max(1, min(40, int(days)))
        now_ts = self.clock.ts()
        self.fut = self.master.future(str(c.FLOW_FUTURE), self.today, "MCX", "FUTCOM", bool(c.FUT_ROLL_ON_EXPIRY_DAY))
        span = calendar_span(self.cal, self.today, days + 25)
        bars, res = fetch_bars(self.broker, self.fut, self.today - timedelta(days=span), self.today, now_ts)
        if not bars:
            log.critical("REPLAY: no %s history (%s)", self.fut.label(), res.short() if res is not None else "")
            return
        eng = FlowEngine(candle_minutes=int(c.CANDLE_MINUTES), session_start=self.session_start,
                         bin_size=float(c.PROFILE_BIN), tick=1.0)
        by_day, cands = {}, []
        for b in bars:
            if self.session_start <= b[1] < self.session_end_minute(int_day(b[0])):
                cands.extend(eng.add_bar(b[0], b[1], b[2], b[3], b[4], b[5], b[6]))
                by_day.setdefault(b[0], {})[b[1]] = b
        full = [d for d in sorted(by_day) if sum(1 for m in by_day[d] if 18 * 60 <= m < 23 * 60) >= 280]
        rdays = full[-days:]
        if not rdays:
            log.critical("REPLAY: no complete evening sessions in %s's history", self.fut.label())
            return
        closes = [(d, by_day[d][max(by_day[d])][5]) for d in sorted(by_day)]
        rv = {}
        rets = []
        for i in range(1, len(closes)):
            rv[closes[i][0]] = (float(_std(rets[-20:])) * math.sqrt(252)) if len(rets) >= 5 else None
            rets.append(math.log(closes[i][1] / closes[i - 1][1]))
        log.info("REPLAY %d evening sessions %s .. %s of %s", len(rdays), int_day(rdays[0]), int_day(rdays[-1]),
                 self.fut.label())
        self.calls = 0
        self.cache = {}
        trades = []
        busy, nday, pday = (0, 0), {}, {}
        cap = float(c.DAILY_LOSS_CAP)
        for i, k in enumerate(cands):
            day, end = k.day, k.end
            if day not in rdays or (day, end) < busy or not (self.entry_start <= end <= self.entry_end):
                continue
            if int_day(day).weekday() == int(c.EIA_WEEKDAY) and in_windows(end, self.eia):
                continue
            if nday.get(day, 0) >= int(c.MAX_ENTRIES_PER_DAY) or pday.get(day, 0.0) <= -cap:
                continue
            sig, _ = flow_signal(cands[max(0, i - 199):i + 1], self.p)
            if sig is None:
                continue
            t = self.replay_trade(by_day[day], day, end, sig.side, rv.get(day), cap + pday.get(day, 0.0))
            if t is None:
                continue
            trades.append(t)
            nday[day] = nday.get(day, 0) + 1
            pday[day] = pday.get(day, 0.0) + t["net"]
            busy = (day, t["exit_min"] + int(c.COOLDOWN_MINUTES))
            log.info("REPLAY TRADE %s %s %s %s %s strike %g exp %s | in %.2f out %.2f | %s | net Rs %+.0f (charges %.0f) "
                     "[%s]", int_day(day), mhhmm(end), sig.side, t["action"], t["right"], t["strike"], t["expiry"],
                     t["entry"], t["exit"], t["reason"], t["net"], t["charges"], t["source"])
        log.info("REPLAY RESULT: %s", summary_line(summarize(trades)))
        log.info("REPLAY done: %d option-data calls", self.calls)

    def replay_expiry(self, d):
        exps = self.master.option_expiries(str(self.cfg.OPTION_UNDERLYING), "MCX", "OPTFUT")
        for e in exps:
            if e > d and self.cal.trading_days_between(d, e) >= int(self.cfg.OPTION_MIN_TRADING_DAYS):
                return e
        mday = 17                                    # expired: about two business days before the futures' ~19th
        for add in range(0, 3):
            y, m = d.year + (d.month - 1 + add) // 12, (d.month - 1 + add) % 12 + 1
            e = int_day(y * 10000 + m * 100 + mday)
            while not self.cal.is_trading_day(e):
                e -= timedelta(days=1)
            if e > d and self.cal.trading_days_between(d, e) >= int(self.cfg.OPTION_MIN_TRADING_DAYS):
                return e
        return None

    def replay_trade(self, mins, day, end, side, vol, budget):
        c = self.cfg
        d = int_day(day)
        fb = mins.get(end)
        if fb is None:
            return None
        right = option_right(side, self.mode)
        short = self.mode == "SELL"
        f0 = fb[2]
        strike = round(f0 / 50.0) * 50.0
        exp = self.replay_expiry(d)
        if exp is None:
            return None
        ser, source = None, "model"
        con = self.master.option(str(c.OPTION_UNDERLYING), exp, strike, right, "MCX", "OPTFUT")
        if con is not None and self.calls < int(c.REPLAY_MAX_OPTION_CALLS):
            key = (con.security_id, day)
            if key not in self.cache:
                self.calls += 1
                ob, _ = fetch_bars(self.broker, con, d, d, self.clock.ts())
                self.cache[key] = {b[1]: (b[2], b[3], b[4], b[5]) for b in ob if b[0] == day}
            ser = self.cache[key] or None
            source = "listed" if ser else "model"
        if ser is None:
            if not vol:
                return None
            iv = vol * float(c.REPLAY_IV_MULT)
            close_min = self.session_end_minute(d)

            def price(m, f):
                left = max(0, close_min - m) / float(close_min - self.session_start)
                t = (self.cal.trading_days_between(d, exp) + 0.65 * left) / 252.0
                return bs_price(f, strike, t, iv, right)
            ser = {}
            for m, b in mins.items():
                if m >= end:
                    a, z = price(m, b[2]), price(m + 1, b[5])
                    hi_, lo_ = price(m + 1, b[3]), price(m + 1, b[4])
                    ser[m] = (a, max(a, z, hi_, lo_), min(a, z, hi_, lo_), z)
        if end not in ser:
            return None
        p0 = ser[end][0]
        fill = slip_price(p0, float(c.REPLAY_SLIPPAGE_PCT) / 100.0, float(c.REPLAY_SLIPPAGE_MIN), not short)
        units = int(c.LOTS) * int(c.UNITS_PER_LOT)
        est = self.charges.round_trip(fill * units, fill * units)
        stop, target, _ = premium_plan(fill, short, float(c.TARGET_PCT) / 100.0, float(c.STOP_PCT) / 100.0,
                                       float(c.MIN_STOP_PCT) / 100.0, budget, units, est, 0.1)
        if stop is None:
            return None
        deadline = end + int(float(c.TIME_STOP_MINUTES))
        res, last = None, None
        for m in sorted(x for x in ser if x >= end):
            o, h, l, cl = ser[m]
            last = (m, cl)
            if m >= self.squareoff or m >= deadline:
                res = ("time stop" if m < self.squareoff else "EOD square-off", o, m)
                break
            hit = premium_bar_exit(o, h, l, short, stop, target)
            if hit:
                res = (hit[0], hit[1], m + 1)
                break
        if res is None:
            if last is None:
                return None
            res = ("end of data", last[1], last[0] + 1)
        reason, px, xm = res
        out = slip_price(px, float(c.REPLAY_SLIPPAGE_PCT) / 100.0, float(c.REPLAY_SLIPPAGE_MIN), short)
        if short:
            gross, ch = (fill - out) * units, self.charges.round_trip(out * units, fill * units)
        else:
            gross, ch = (out - fill) * units, self.charges.round_trip(fill * units, out * units)
        return {"day": day, "entry_min": end, "exit_min": xm, "right": right, "strike": strike, "expiry": exp,
                "action": "SELL" if short else "BUY", "entry": fill, "exit": out, "reason": reason,
                "net": gross - ch, "charges": ch, "source": source}


def _std(x):
    n = len(x)
    if n < 2:
        return 0.0
    m = sum(x) / n
    return math.sqrt(sum((v - m) ** 2 for v in x) / n)


def run(overrides=None):
    return run_strategy(CrudeOptions, _CONFIG, overrides)


if __name__ == "__main__":
    run()
