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
