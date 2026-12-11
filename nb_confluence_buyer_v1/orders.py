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

from risk import round_tick, stop_limit_price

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
