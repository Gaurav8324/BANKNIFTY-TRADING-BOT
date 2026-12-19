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

from broker import Broker
from data import (IST, Calendar, Clock, InstrumentMaster, day_int, download_master, epoch_from_ist, fetch_bars,
                  ist_from_epoch, minute_of, mhhmm, to_minute)
from feed import DISCONNECT_REASONS, REQ_FULL, LiveState, MarketFeed
from orders import OrderManager, Position
from risk import DayRisk, TradeRecord, charge_model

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
