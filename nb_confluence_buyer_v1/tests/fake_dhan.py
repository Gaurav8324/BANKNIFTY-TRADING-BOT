"""
A small in-memory stand-in for the dhanhq SDK (only the calls the strategy makes).

It keeps an order book with the same field names Dhan returns, fills marketable
LIMIT orders, triggers SELL stop-loss-limit orders when the market crosses them,
and maintains net positions, so the strategy's order/stop/exit logic can be
exercised end to end without a network.
"""

from datetime import datetime, timedelta
from types import SimpleNamespace

import numpy as np

import data as D


def ok(data):
    return {"status": "success", "remarks": "", "data": data}


def wrapped(data):
    """Data APIs answer {"data": X, "status": "success"} inside the SDK's own envelope."""
    return ok({"data": data, "status": "success"})


def fail(code, message, http_status=400):
    return {"status": "failure", "remarks": {"error_code": code, "error_message": message},
            "data": {"errorCode": code, "errorMessage": message}, "http_status": http_status}


class FakeDhan:
    def __init__(self, clock, today, history=None, expiries=None, chains=None, funds=100000.0, history_oi=True,
                 history1=None):
        self.clock = clock
        self.history_oi = history_oi          # False: the history API ignores oi=True (no open_interest)
        self.today = today
        self.dhan_http = SimpleNamespace(timeout=60, _parse_response=lambda r: r)
        self.history = history or {}          # security_id -> dict(starts, open, high, low, close, volume, oi)
        self.history1 = history1 or {}        # security_id -> 1-minute bars, same shape (interval=1 requests)
        self.hist_until = None                # epoch: candles starting at/after this are not "published" yet
        self.expiries = expiries or {}        # underlying security_id -> [iso dates]
        self.chains = chains or {}            # underlying security_id -> chain payload
        self.funds = funds
        self.orders = {}
        self.order_seq = 1000
        self.net = {}                         # security_id -> (net qty, buy avg)
        self.realized = {}
        self.book = {}                        # security_id -> (ltp, bid, ask, oi)
        self.calls = []
        self.kill_switch = "INACTIVE"
        self.reject_next = {}                 # method name -> fail dict
        self.rolling = None                   # fn(underlying id, flag, code, strike label, CALL/PUT, day) -> leg dict

    # ------------------------------------------------------------ helpers
    def _log(self, name, **kw):
        self.calls.append((name, kw))
        if name in self.reject_next:
            return self.reject_next.pop(name)
        return None

    def set_market(self, security_id, ltp, bid=None, ask=None, oi=0):
        sid = str(security_id)
        bid = ltp - 0.05 if bid is None else bid
        ask = ltp + 0.05 if ask is None else ask
        self.book[sid] = (ltp, bid, ask, oi)
        for o in list(self.orders.values()):
            if "legDetails" in o and o["securityId"] == sid:
                self._check_legs(o)
                continue
            if o["securityId"] != sid or o["orderStatus"] not in ("PENDING", "TRIGGERED"):
                continue
            if o["orderType"] == "STOP_LOSS" and o["transactionType"] == "SELL":
                if o["orderStatus"] == "PENDING" and ltp <= o["triggerPrice"]:
                    o["orderStatus"] = "TRIGGERED"
                if o["orderStatus"] == "TRIGGERED" and bid >= o["price"]:
                    self._fill(o, min(o["triggerPrice"], bid))
            elif o["orderType"] == "LIMIT":
                self._try_fill_limit(o)

    def _fill(self, o, px):
        o["orderStatus"] = "TRADED"
        o["filledQty"] = o["quantity"]
        o["averageTradedPrice"] = float(px)
        sid = o["securityId"]
        q, avg = self.net.get(sid, (0, 0.0))
        if o["transactionType"] == "BUY":
            nq = q + o["quantity"]
            avg = (q * avg + o["quantity"] * px) / nq if nq else 0.0
            self.net[sid] = (nq, avg)
        else:
            self.realized[sid] = self.realized.get(sid, 0.0) + (px - avg) * o["quantity"]
            self.net[sid] = (q - o["quantity"], avg)

    def _try_fill_limit(self, o):
        ltp, bid, ask, _ = self.book.get(o["securityId"], (None, None, None, 0))
        if ltp is None:
            return
        if o["transactionType"] == "BUY" and o["price"] >= ask:
            self._fill(o, ask)
        elif o["transactionType"] == "SELL" and o["price"] <= bid:
            self._fill(o, bid)

    # ------------------------------------------------------------ accounts
    def get_fund_limits(self):
        return self._log("get_fund_limits") or ok({"dhanClientId": "1", "availabelBalance": self.funds})

    def get_positions(self):
        r = self._log("get_positions")
        if r:
            return r
        out = []
        for sid, (q, avg) in self.net.items():
            out.append({"securityId": sid, "productType": "INTRADAY", "netQty": q, "buyAvg": avg, "costPrice": avg,
                        "realizedProfit": self.realized.get(sid, 0.0), "positionType": "LONG" if q > 0 else "CLOSED"})
        return ok(out)

    def get_order_list(self):
        return self._log("get_order_list") or ok(list(self.orders.values()))

    def get_order_by_id(self, order_id):
        r = self._log("get_order_by_id", order_id=order_id)
        if r:
            return r
        o = self.orders.get(str(order_id))
        return ok(dict(o)) if o else fail("DH-906", "order not found")

    def get_order_by_correlationID(self, tag):
        for o in self.orders.values():
            if o["correlationId"] == tag:
                return ok(dict(o))
        return fail("DH-906", "not found")

    def status_kill_switch(self):
        return ok({"dhanClientId": "1", "killSwitchStatus": self.kill_switch})

    def set_pnl_exit(self, *a, **k):
        return ok({"status": "ACTIVE"})

    # --------------------------------------------------------------- orders
    def place_order(self, security_id, exchange_segment, transaction_type, quantity, order_type, product_type,
                    price, trigger_price=0, validity="DAY", tag=None, **kw):
        r = self._log("place_order", security_id=security_id, side=transaction_type, qty=quantity,
                      type=order_type, price=price, trigger=trigger_price, tag=tag)
        if r:
            return r
        self.order_seq += 1
        oid = str(self.order_seq)
        now = D.ist_from_epoch(self.clock.ts()).strftime("%Y-%m-%d %H:%M:%S")
        o = {"orderId": oid, "correlationId": tag or "", "securityId": str(security_id),
             "exchangeSegment": exchange_segment, "transactionType": transaction_type, "quantity": int(quantity),
             "orderType": order_type, "productType": product_type, "price": float(price),
             "triggerPrice": float(trigger_price), "orderStatus": "PENDING", "filledQty": 0,
             "averageTradedPrice": 0.0, "createTime": now, "updateTime": now, "exchangeTime": now,
             "omsErrorDescription": ""}
        self.orders[oid] = o
        if order_type == "LIMIT":
            self._try_fill_limit(o)
        elif order_type == "STOP_LOSS":
            ltp = self.book.get(o["securityId"], (None,))[0]
            if ltp is not None and ltp <= o["triggerPrice"]:
                o["orderStatus"] = "REJECTED"
                o["omsErrorDescription"] = "trigger price above LTP"
        return ok({"orderId": oid, "orderStatus": o["orderStatus"]})

    def modify_order(self, order_id, order_type, leg_name, quantity, price, trigger_price, disclosed_quantity,
                     validity):
        r = self._log("modify_order", order_id=order_id, type=order_type, price=price, trigger=trigger_price)
        if r:
            return r
        o = self.orders.get(str(order_id))
        if o is None or o["orderStatus"] not in ("PENDING", "TRIGGERED"):
            return fail("DH-906", "order not modifiable")
        o.update(orderType=order_type, quantity=int(quantity), price=float(price), triggerPrice=float(trigger_price))
        if order_type == "LIMIT":
            o["orderStatus"] = "PENDING"
            self._try_fill_limit(o)
        return ok({"orderId": o["orderId"], "orderStatus": o["orderStatus"]})

    def cancel_order(self, order_id):
        r = self._log("cancel_order", order_id=order_id)
        if r:
            return r
        o = self.orders.get(str(order_id))
        if o is None or o["orderStatus"] not in ("PENDING", "TRIGGERED"):
            return fail("DH-906", "order not cancellable")
        o["orderStatus"] = "CANCELLED"
        return ok({"orderId": o["orderId"], "orderStatus": "CANCELLED"})

    # --------------------------------------------------------- super orders
    def place_super_order(self, security_id, exchange_segment, transaction_type, quantity, order_type,
                          product_type, price, targetPrice, stopLossPrice, trailingJump=0.0, tag=None, **kw):
        r = self._log("place_super_order", security_id=security_id, price=price, target=targetPrice,
                      sl=stopLossPrice, tag=tag)
        if r:
            return r
        res = self.place_order(security_id, exchange_segment, transaction_type, quantity, order_type, product_type,
                               price, tag=tag)
        oid = res["data"]["orderId"]
        o = self.orders[oid]
        o["legDetails"] = [
            {"legName": "TARGET_LEG", "orderType": "LIMIT", "price": float(targetPrice), "triggerPrice": 0.0,
             "orderStatus": "PENDING", "exchangeOrderId": ""},
            # like Dhan: the stop leg is a STOP_LOSS_MARKET held at the OMS, its level is triggerPrice
            {"legName": "STOP_LOSS_LEG", "orderType": "STOP_LOSS_MARKET", "price": 0.0,
             "triggerPrice": float(stopLossPrice), "orderStatus": "PENDING", "exchangeOrderId": "",
             "trailingJump": float(trailingJump)}]
        return res

    def get_super_order_list(self):
        return ok([dict(o) for o in self.orders.values() if "legDetails" in o])

    def _leg(self, oid, name):
        o = self.orders.get(str(oid))
        for leg in (o or {}).get("legDetails", []):
            if leg["legName"] == name:
                return o, leg
        return o, None

    def modify_super_order(self, order_id, order_type, leg_name, quantity=0, price=0.0, targetPrice=0.0,
                           stopLossPrice=0.0, trailingJump=0.0):
        r = self._log("modify_super_order", order_id=order_id, leg=leg_name, target=targetPrice, sl=stopLossPrice)
        if r:
            return r
        o, leg = self._leg(order_id, leg_name)
        if leg is None or leg["orderStatus"] != "PENDING":
            return fail("DH-906", "leg not modifiable")
        if leg_name == "TARGET_LEG":
            leg["price"] = float(targetPrice)
        else:
            leg["triggerPrice"] = float(stopLossPrice)
        self._check_legs(o)
        return ok({"orderId": o["orderId"], "orderStatus": "PENDING"})

    def cancel_super_order(self, order_id, order_leg):
        self._log("cancel_super_order", order_id=order_id, leg=order_leg)
        o, leg = self._leg(order_id, order_leg)
        if leg is None or leg["orderStatus"] != "PENDING":
            return fail("DH-906", "leg not cancellable")
        leg["orderStatus"] = "CANCELLED"
        return ok({"orderId": o["orderId"], "orderStatus": "CANCELLED"})

    def _check_legs(self, o):
        if o.get("orderStatus") != "TRADED":
            return
        ltp, bid, ask, _ = self.book.get(o["securityId"], (None, None, None, 0))
        if ltp is None:
            return
        _, tgt = self._leg(o["orderId"], "TARGET_LEG")
        _, sl = self._leg(o["orderId"], "STOP_LOSS_LEG")
        px = None
        if tgt["orderStatus"] == "PENDING" and bid >= tgt["price"]:
            tgt["orderStatus"], px = "TRADED", bid
            sl["orderStatus"] = "CANCELLED"
        elif sl["orderStatus"] == "PENDING" and ltp <= sl["triggerPrice"]:
            sl["orderStatus"], px = "TRADED", bid
            tgt["orderStatus"] = "CANCELLED"
        if px is not None:
            q, avg = self.net.get(o["securityId"], (0, 0.0))
            self.realized[o["securityId"]] = self.realized.get(o["securityId"], 0.0) + (px - avg) * q
            self.net[o["securityId"]] = (0, avg)

    # ---------------------------------------------------------- market data
    def intraday_minute_data(self, security_id, exchange_segment, instrument_type, from_date, to_date, interval=1,
                             oi=False):
        self._log("intraday_minute_data", security_id=security_id, instrument=instrument_type, oi=oi,
                  interval=interval)
        h = (self.history1 if int(interval) == 1 else self.history).get(str(security_id))
        if not h:
            return fail("DH-907", "no data")
        lo = D.epoch_from_ist(datetime.fromisoformat(from_date + "T00:00:00"))
        hi = D.epoch_from_ist(datetime.fromisoformat(to_date + "T00:00:00"))
        st = np.asarray(h["starts"])
        m = (st >= lo) & (st < hi)
        if self.hist_until is not None:
            m &= st < self.hist_until
        out = {k: list(np.asarray(h[k])[m]) for k in ("open", "high", "low", "close", "volume")}
        out["timestamp"] = [float(x) for x in st[m]]
        if oi and self.history_oi:
            out["open_interest"] = list(np.asarray(h["oi"])[m])
        return ok(out)

    def expired_options_data(self, security_id, exchange_segment, instrument_type, expiry_flag, expiry_code, strike,
                             drv_option_type, required_data, from_date, to_date, interval=1):
        self._log("expired_options_data", security_id=security_id, flag=expiry_flag, code=expiry_code, strike=strike,
                  type=drv_option_type, day=from_date, to=to_date, interval=interval)
        leg = self.rolling(str(security_id), expiry_flag, int(expiry_code), strike, drv_option_type, from_date) \
            if self.rolling is not None else None
        if not leg:
            return fail("DH-907", "no data")
        key = "ce" if drv_option_type == "CALL" else "pe"
        return ok({"data": {key: leg, "pe" if key == "ce" else "ce": None}})     # as Dhan: {"data": {"ce", "pe"}}

    def expiry_list(self, under_security_id, under_exchange_segment):
        return wrapped(self.expiries.get(str(under_security_id), []))

    def option_chain(self, under_security_id, under_exchange_segment, expiry):
        self._log("option_chain", under=under_security_id, expiry=expiry)
        return wrapped(self.chains.get(str(under_security_id), {}))

    def quote_data(self, securities):
        self._log("quote_data", securities=securities)
        out = {}
        for seg, ids in securities.items():
            out[seg] = {}
            for i in ids:
                b = self.book.get(str(i))
                if b is None:
                    continue
                ltp, bid, ask, oi = b
                out[seg][str(i)] = {"last_price": ltp, "oi": oi,
                                    "depth": {"buy": [{"price": bid, "quantity": 650, "orders": 3}],
                                              "sell": [{"price": ask, "quantity": 650, "orders": 3}]}}
        return wrapped(out)


def make_minute_history(cal, today, sessions, price, step, vol, today_until=None, today_step=0.0, today_vol=None,
                        seed=7, end_price=None):
    """1-minute futures bars: `sessions` earlier trading days of balanced flow (each bar moves +step or
    -step at random), then today's bars from 09:15 up to (not including) `today_until` ("HH:MM"),
    each moving `today_step`. `end_price` shifts every price so the last close is that price.
    Returns the same dict shape as make_history (oi all zero)."""
    rng = np.random.default_rng(seed)
    days, d = [], today - timedelta(days=1)
    while len(days) < sessions:
        if cal.is_trading_day(d):
            days.append(d)
        d -= timedelta(days=1)
    rows = []
    px = float(price)

    def bar(t, move, v):
        nonlocal px
        op, px = px, px + move
        rows.append((int(D.epoch_from_ist(t)), op, max(op, px) + 0.05, min(op, px) - 0.05, px, float(v)))

    for day in days[::-1]:
        t0 = datetime.combine(day, datetime.min.time()) + timedelta(hours=9, minutes=15)
        for i in range(375):
            bar(t0 + timedelta(minutes=i), step if rng.random() < 0.5 else -step, vol)
    if today_until:
        t = datetime.combine(today, datetime.min.time()) + timedelta(hours=9, minutes=15)
        hh, mm = (int(x) for x in today_until.split(":"))
        end = datetime.combine(today, datetime.min.time()) + timedelta(hours=hh, minutes=mm)
        while t < end:
            bar(t, today_step, vol if today_vol is None else today_vol)
            t += timedelta(minutes=1)
    a = np.array(rows, dtype=float)
    if end_price is not None:
        a[:, 1:5] += float(end_price) - a[-1, 4]
    return {"starts": [int(x) for x in a[:, 0]], "open": a[:, 1], "high": a[:, 2], "low": a[:, 3],
            "close": a[:, 4], "volume": a[:, 5], "oi": np.zeros(len(a))}


def make_history(cal, end_start, n, close_fn, oi_fn, vol=150000.0):
    """n closed 5-min candles ending with the candle that starts at `end_start` (naive IST datetime)."""
    starts = [end_start]
    t = end_start
    while len(starts) < n:
        t = t - timedelta(minutes=5)
        if t.time() < cal.start or t > cal.last_candle_start(t.date()) or not cal.is_trading_day(t.date()):
            d = t.date() - timedelta(days=1)
            while not cal.is_trading_day(d):
                d -= timedelta(days=1)
            t = cal.last_candle_start(d)
        starts.append(t)
    starts = starts[::-1]
    closes = np.array([close_fn(i, n) for i in range(n)], dtype=float)
    opens = np.r_[closes[0], closes[:-1]]
    return {"starts": [int(D.epoch_from_ist(s)) for s in starts], "open": opens,
            "high": np.maximum(opens, closes) + 1.0, "low": np.minimum(opens, closes) - 1.0, "close": closes,
            "volume": np.full(n, vol), "oi": np.array([oi_fn(i, n) for i in range(n)], dtype=float)}
