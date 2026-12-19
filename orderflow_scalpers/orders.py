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

from rules import tick_round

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
