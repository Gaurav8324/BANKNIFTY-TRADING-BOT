"""
tests/fakedhan.py - an offline Dhan for the tests (nothing here is uploaded to Dhan Cloud).

  FakeClock      simulated time; every advance (the strategies' time.sleep is patched to advance it) delivers the
                 market feed's ticks that fall in the step and lets the fake exchange work its orders
  Market         deterministic synthetic 1-minute bars of every instrument of the test instrument master: index
                 spots and futures, NSE options (Black-Scholes from the spot), MCX crude futures and options, NSE
                 stocks. Four trades a minute (open, high / low, low / high, close) at seconds 1, 16, 31, 56.
  FakeDhan       the dhanhq SDK calls the strategies make: history, expired options, quotes, funds, margin,
                 positions, orders (LIMIT fills when marketable, STOP_LOSS triggers and then fills like a LIMIT)
  FakeFeed       stands in for MarketFeed: records subscriptions; the clock pushes the ticks into LiveState
  run_day()      runs one strategy through a simulated session with all of the above patched in
"""

import contextlib
import logging
import math
import os
import sys
import time
import types
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from data import MASTER_COLS, epoch_from_ist, ist_from_epoch  # noqa: E402
from ofcore import bs_price  # noqa: E402

TEST_DAY = date(2026, 12, 14)          # a Monday
FIRST_DAY = TEST_DAY - timedelta(days=75)
TICK_OFFSETS = (1, 16, 31, 56)
LTT_SHIFT = 19800                      # the feed's LTT is an IST wall-clock epoch
NSE_SESSION = (555, 930)
MCX_SESSION = (540, 1435)
NIFTY_EXPIRIES = [TEST_DAY + timedelta(days=k) for k in range(-90, 60) if (TEST_DAY + timedelta(days=k)).weekday() == 1]
BN_EXPIRY = date(2026, 12, 29)
CRUDE_OPT_EXPIRY = date(2026, 12, 16)
CRUDE_FUT_EXPIRY = date(2026, 12, 18)


def trading_days(d0, d1):
    out, d = [], d0
    while d <= d1:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def epoch_of(d, minute):
    return epoch_from_ist(datetime(d.year, d.month, d.day)) + 60 * int(minute)


def round_tick(x, tick):
    return round(round(x / tick) * tick, 2)


# ----------------------------------------------------------------------------- clock
class FakeClock:
    def __init__(self, t):
        self.t = float(t)
        self.offset = 0.0
        self.hooks = []

    def ts(self):
        return self.t

    def now(self):
        return ist_from_epoch(self.t)

    def calibrate(self, *args, **kwargs):
        return None

    def advance(self, dt):
        t1 = self.t + max(0.0, float(dt))
        s = math.floor(self.t) + 1
        while s <= t1:                         # every whole second in the step, in order
            self.t = float(s)
            for h in self.hooks:
                h(float(s))
            s += 1
        self.t = t1


# ----------------------------------------------------------------------------- instruments
class Spec:
    def __init__(self, sid, segment, kind, base=0.0, vol=0.01, shares=1000, session=NSE_SESSION, tick=0.05,
                 shape=None, seed=0, parent=None, offset=0.0, strike=0.0, right="", expiry=None, iv=0.12):
        self.sid, self.segment, self.kind = str(sid), segment, kind
        self.base, self.vol, self.shares, self.session, self.tick = base, vol, shares, session, tick
        self.shape, self.seed, self.parent, self.offset = shape, seed, parent, offset
        self.strike, self.right, self.expiry, self.iv = strike, right, expiry, iv


def index_shape(m):
    """Today's index path: quiet until 10:00, a steady rally to 11:30, quiet after (cumulative return)."""
    if m < 600:
        return 0.0
    return 0.009 * min(1.0, (m - 600) / 90.0)


def crude_shape(m):
    if m < 1080:
        return 0.0
    return 0.016 * min(1.0, (m - 1080) / 75.0)


def stock_shape(k):
    def f(m):
        x = min(1.0, max(0.0, (m - 555) / 135.0))
        if k < 5:
            return (0.03 + 0.004 * k) * x
        if k < 10:
            return -(0.03 + 0.004 * (k - 5)) * x
        return 0.003 * x
    return f


class Market:
    """Synthetic bars: a random walk per instrument and day (seeded), today's path bent by `shape`."""

    def __init__(self, specs, today=TEST_DAY):
        self.specs = {s.sid: s for s in specs}
        self.today = today
        self.cache = {}
        self.closes = {}

    def _underlying_day(self, spec, d):
        key = (spec.sid, d)
        if key in self.cache:
            return self.cache[key]
        days = trading_days(FIRST_DAY, d)
        prev = self.closes.get((spec.sid, days[-2])) if len(days) > 1 else None
        if prev is None and len(days) > 1:
            for dd in days[:-1]:
                self._underlying_day(spec, dd)
            prev = self.closes.get((spec.sid, days[-2]))
        if prev is None:
            prev = spec.base
        s0, s1 = spec.session
        n = s1 - s0
        rng = np.random.default_rng(abs(hash((spec.seed, d.toordinal()))) % (2 ** 32))
        sig = spec.vol / math.sqrt(375.0)
        r = rng.normal(0.0, sig, n)
        minutes = np.arange(s0, s1)
        if d == self.today and spec.shape is not None:
            target = np.array([spec.shape(int(m) + 1) for m in minutes])
            r = r * 0.6 + np.diff(np.concatenate([[0.0], target]))
        gap = rng.normal(0.0, spec.vol * 0.2)
        c = prev * (1 + gap) * np.cumprod(1 + r)
        o = np.concatenate([[prev * (1 + gap)], c[:-1]])
        wig = np.abs(rng.normal(0.0, sig * 0.5, n))
        h = np.maximum(o, c) * (1 + wig)
        l = np.minimum(o, c) * (1 - wig)
        tick = spec.tick
        o, h, l, c = (np.round(np.round(x / tick) * tick, 2) for x in (o, h, l, c))
        h = np.maximum.reduce([h, o, c])
        l = np.minimum.reduce([l, o, c])
        v = np.maximum(1, np.round(spec.shares * (0.5 + rng.random(n)) * (1 + 2 * np.abs(r) / sig * 0.3)))
        if d == self.today and spec.shape is not None:
            v = v * np.where(np.abs(np.diff(np.concatenate([[0.0], np.array(
                [spec.shape(int(m) + 1) for m in minutes])]))) > 0, 2.0, 1.0)
        out = (minutes, o, h, l, c, v)
        self.cache[key] = out
        self.closes[(spec.sid, d)] = float(c[-1])
        return out

    def day(self, sid, d):
        """(minute, o, h, l, c, v) arrays of a security on day d (None on weekends / outside its life)."""
        if d.weekday() >= 5 or d < FIRST_DAY:
            return None
        spec = self.specs.get(str(sid))
        if spec is None:
            return None
        if spec.kind in ("index", "fut", "stock"):
            if spec.parent is not None:
                key = (spec.sid, d)
                if key not in self.cache:
                    m, o, h, l, c, v = self.day(spec.parent, d)
                    k = spec.offset
                    self.cache[key] = (m, o + k, h + k, l + k, c + k, v * (spec.shares / max(1.0, float(
                        self.specs[spec.parent].shares))))
                return self.cache[key]
            return self._underlying_day(spec, d)
        if spec.kind == "opt":
            if spec.expiry is not None and d > spec.expiry:
                return None
            key = (spec.sid, d)
            if key not in self.cache:
                self.cache[key] = self.option_day(spec.parent, d, spec.strike, spec.right, spec.expiry, spec.iv,
                                                  spec.session, spec.tick, spec.shares)
            return self.cache[key]
        return None

    def option_day(self, under_sid, d, strike, right, expiry, iv, session, tick, shares):
        m, o, h, l, c, v = self.day(under_sid, d)
        s0, s1 = session
        sel = (m >= s0) & (m < s1)
        m, o, h, l, c = m[sel], o[sel], h[sel], l[sel], c[sel]
        close_min = s1

        def price(spot, minute):
            t = max(((expiry - d).days * 1440 + (close_min - minute)) / 1440.0, 0.02) / 365.0
            return max(tick, bs_price(float(spot), float(strike), t, iv, right))
        po = np.array([price(o[i], m[i]) for i in range(len(m))])
        pc = np.array([price(c[i], m[i] + 1) for i in range(len(m))])
        if right == "CE":
            ph = np.array([price(h[i], m[i]) for i in range(len(m))])
            pl = np.array([price(l[i], m[i]) for i in range(len(m))])
        else:
            ph = np.array([price(l[i], m[i]) for i in range(len(m))])
            pl = np.array([price(h[i], m[i]) for i in range(len(m))])
        po, ph, pl, pc = (np.round(np.round(x / tick) * tick, 2) for x in (po, ph, pl, pc))
        ph = np.maximum.reduce([ph, po, pc])
        pl = np.maximum(tick, np.minimum.reduce([pl, po, pc]))
        vol = np.full(len(m), float(shares))
        return m, po, ph, pl, pc, vol

    # ------------------------------------------------------------ ticks / prices
    def bar_index(self, sid, ts):
        dt = ist_from_epoch(ts)
        arr = self.day(sid, dt.date())
        if arr is None:
            return None, None
        minute = dt.hour * 60 + dt.minute
        m = arr[0]
        i = int(np.searchsorted(m, minute))
        if i < len(m) and m[i] == minute:
            return arr, i
        return arr, None

    def tick_price(self, arr, i, sec):
        m, o, h, l, c, v = arr
        up = c[i] >= o[i]
        seq = (o[i], h[i] if up else l[i], l[i] if up else h[i], c[i])
        k = -1
        for j, off in enumerate(TICK_OFFSETS):
            if sec >= off:
                k = j
        if k < 0:
            return float(c[i - 1]) if i > 0 else float(o[i])
        return float(seq[k])

    def price_at(self, sid, ts):
        """Last traded price at ts (None before the session's first trade)."""
        arr, i = self.bar_index(sid, ts)
        if arr is None:
            return None
        if i is None:
            dt = ist_from_epoch(ts)
            minute = dt.hour * 60 + dt.minute
            j = int(np.searchsorted(arr[0], minute)) - 1
            return float(arr[4][j]) if j >= 0 else None
        return self.tick_price(arr, i, int(ts) % 60)

    def quote(self, sid, ts):
        p = self.price_at(sid, ts)
        if p is None:
            return None, None, None
        spec = self.specs[str(sid)]
        hs = max(spec.tick, round_tick(p * 0.0003, spec.tick)) if spec.kind == "opt" else spec.tick
        return p, round_tick(p - hs, spec.tick), round_tick(p + hs, spec.tick)

    def history(self, sid, d0, d1, now_ts, include_forming=True):
        """/charts/intraday payload for days d0 <= day < d1 (bars that started before now)."""
        o, h, l, c, v, t = [], [], [], [], [], []
        d = d0
        while d < d1:
            arr = self.day(sid, d)
            if arr is not None:
                m = arr[0]
                for i in range(len(m)):
                    st = epoch_of(d, int(m[i]))
                    if st + (0 if include_forming else 60) > now_ts:
                        break
                    o.append(float(arr[1][i]))
                    h.append(float(arr[2][i]))
                    l.append(float(arr[3][i]))
                    c.append(float(arr[4][i]))
                    v.append(float(arr[5][i]))
                    t.append(float(st))
            d += timedelta(days=1)
        return {"open": o, "high": h, "low": l, "close": c, "volume": v, "timestamp": t}


# ----------------------------------------------------------------------------- instrument master
def build_universe(n_stocks=30):
    """(specs, master DataFrame) of the test instruments."""
    specs, rows = [], []

    def row(**kw):
        r = {c: "" for c in MASTER_COLS}
        r.update({k: str(v) for k, v in kw.items()})
        rows.append(r)

    # NSE indices and futures
    specs.append(Spec(13, "IDX_I", "index", base=26000.0, vol=0.008, shares=1, shape=index_shape, seed=1))
    specs.append(Spec(25, "IDX_I", "index", base=59000.0, vol=0.009, shares=1, shape=index_shape, seed=2))
    row(EXCH_ID="NSE", SEGMENT="I", SECURITY_ID=13, INSTRUMENT="INDEX", SYMBOL_NAME="NIFTY", DISPLAY_NAME="Nifty 50",
        LOT_SIZE=1, TICK_SIZE=0.05)
    row(EXCH_ID="NSE", SEGMENT="I", SECURITY_ID=25, INSTRUMENT="INDEX", SYMBOL_NAME="BANKNIFTY",
        DISPLAY_NAME="Nifty Bank", LOT_SIZE=1, TICK_SIZE=0.05)
    for sid, und, usid, off, exp, lot in ((35001, "NIFTY", 13, 60.0, BN_EXPIRY, 65),
                                          (35002, "NIFTY", 13, 160.0, date(2027, 1, 26), 65),
                                          (35011, "BANKNIFTY", 25, 150.0, BN_EXPIRY, 30),
                                          (35012, "BANKNIFTY", 25, 400.0, date(2027, 1, 26), 30)):
        specs.append(Spec(sid, "NSE_FNO", "fut", shares=4000, parent=str(usid), offset=off))
        row(EXCH_ID="NSE", SEGMENT="D", SECURITY_ID=sid, INSTRUMENT="FUTIDX", UNDERLYING_SECURITY_ID=usid,
            UNDERLYING_SYMBOL=und, SYMBOL_NAME="%s-%s-FUT" % (und, exp.strftime("%b%Y")),
            DISPLAY_NAME="%s %s FUT" % (und, exp.strftime("%b")), LOT_SIZE=lot,
            SM_EXPIRY_DATE="%s 14:30:00" % exp.isoformat(), STRIKE_PRICE=-0.01, TICK_SIZE=5.0)
    sid = 40000
    for und, usid, center, step, lot, exps in (("NIFTY", 13, 26000, 50, 65,
                                                [e for e in NIFTY_EXPIRIES if e >= TEST_DAY][:3]),
                                               ("BANKNIFTY", 25, 59000, 100, 30, [BN_EXPIRY])):
        for exp in exps:
            for k in range(-24, 25):
                strike = center + k * step
                for right in ("CE", "PE"):
                    sid += 1
                    specs.append(Spec(sid, "NSE_FNO", "opt", shares=300, parent=str(usid), strike=float(strike),
                                      right=right, expiry=exp, iv=0.12 if und == "NIFTY" else 0.14))
                    row(EXCH_ID="NSE", SEGMENT="D", SECURITY_ID=sid, INSTRUMENT="OPTIDX", UNDERLYING_SECURITY_ID=usid,
                        UNDERLYING_SYMBOL=und, SYMBOL_NAME="%s-%s-%d-%s" % (und, exp.strftime("%b%Y"), strike, right),
                        DISPLAY_NAME="%s %s %d %s" % (und, exp.strftime("%d %b"), strike, right), LOT_SIZE=lot,
                        SM_EXPIRY_DATE="%s 14:30:00" % exp.isoformat(), STRIKE_PRICE="%.5f" % strike,
                        OPTION_TYPE=right, TICK_SIZE=5.0)
    # MCX crude
    specs.append(Spec(60001, "MCX_COMM", "fut", base=5200.0, vol=0.02, shares=3000, session=MCX_SESSION, tick=1.0,
                      shape=crude_shape, seed=3))
    specs.append(Spec(60011, "MCX_COMM", "fut", shares=800, session=MCX_SESSION, tick=1.0, parent="60001",
                      offset=0.0))
    for fsid, und, lot in ((60001, "CRUDEOIL", 100), (60011, "CRUDEOILM", 10)):
        row(EXCH_ID="MCX", SEGMENT="M", SECURITY_ID=fsid, INSTRUMENT="FUTCOM", UNDERLYING_SYMBOL=und,
            SYMBOL_NAME="%s-%s-FUT" % (und, CRUDE_FUT_EXPIRY.strftime("%b%Y")),
            DISPLAY_NAME="%s %s FUT" % (und, CRUDE_FUT_EXPIRY.strftime("%b")), LOT_SIZE=lot,
            SM_EXPIRY_DATE="%s 23:59:00" % CRUDE_FUT_EXPIRY.isoformat(), STRIKE_PRICE=-0.01, TICK_SIZE=100.0)
    sid = 70000
    for k in range(-16, 17):
        strike = 5200 + 50 * k
        for right in ("CE", "PE"):
            sid += 1
            specs.append(Spec(sid, "MCX_COMM", "opt", shares=50, session=MCX_SESSION, tick=0.1, parent="60011",
                              strike=float(strike), right=right, expiry=CRUDE_OPT_EXPIRY, iv=0.35))
            row(EXCH_ID="MCX", SEGMENT="M", SECURITY_ID=sid, INSTRUMENT="OPTFUT", UNDERLYING_SYMBOL="CRUDEOILM",
                SYMBOL_NAME="CRUDEOILM-%s-%d-%s" % (CRUDE_OPT_EXPIRY.strftime("%b%Y"), strike, right),
                DISPLAY_NAME="CRUDEOILM %s %d %s" % (CRUDE_OPT_EXPIRY.strftime("%d %b"), strike, right), LOT_SIZE=10,
                SM_EXPIRY_DATE="%s 23:59:00" % CRUDE_OPT_EXPIRY.isoformat(), STRIKE_PRICE="%.5f" % strike,
                OPTION_TYPE=right, TICK_SIZE=10.0)
    # NSE stocks
    for k in range(n_stocks):
        sid = 1000 + k
        sym = "STK%02d" % k
        base = 400.0 + 97.0 * k
        specs.append(Spec(sid, "NSE_EQ", "stock", base=base, vol=0.018, shares=int(4.0e6 / base), shape=stock_shape(k),
                          seed=100 + k))
        # as in Dhan's detailed master: the trading symbol in UNDERLYING_SYMBOL, the company name in SYMBOL_NAME
        row(EXCH_ID="NSE", SEGMENT="E", SECURITY_ID=sid, INSTRUMENT="EQUITY", UNDERLYING_SYMBOL=sym,
            SYMBOL_NAME="%s INDUSTRIES LIMITED" % sym, DISPLAY_NAME="%s Ltd" % sym, LOT_SIZE=1, TICK_SIZE=5.0,
            SERIES="EQ")
        if k < 20:
            row(EXCH_ID="NSE", SEGMENT="D", SECURITY_ID=90000 + k, INSTRUMENT="FUTSTK", UNDERLYING_SECURITY_ID=sid,
                UNDERLYING_SYMBOL=sym, SYMBOL_NAME="%s-DEC2026-FUT" % sym, LOT_SIZE=500,
                SM_EXPIRY_DATE="2026-12-29 14:30:00", TICK_SIZE=5.0)
    return specs, pd.DataFrame(rows, columns=MASTER_COLS)


# ----------------------------------------------------------------------------- the SDK
def ok(data):
    return {"status": "success", "remarks": "", "data": data}


def fail(code, msg, http=400):
    return {"status": "failure", "remarks": {"error_code": code, "error_message": msg}, "data": "",
            "http_status": http}


class FakeHttp:
    timeout = 10

    def _parse_response(self, response):
        return {}


class FakeDhan:
    """The dhanhq calls the strategies make, served from a Market; orders filled by the market's prices."""

    def __init__(self, market, clock, funds=500000.0, master=None):
        self.market = market
        self.clock = clock
        self.funds = funds
        self.master = master
        self.dhan_http = FakeHttp()
        self.orders = {}
        self.seq = 0
        self.calls = {}
        self.reject_next = 0
        self.quote_error = False        # True: every Market Quote call is refused with a rate-limit error
        self.kill_switch = "DEACTIVATE"
        self.carry = []                 # positions carried in from the previous day: {securityId, netQty, costPrice}
        clock.hooks.append(self.on_tick)

    def _count(self, name):
        self.calls[name] = self.calls.get(name, 0) + 1

    def _ts_text(self, ts=None):
        return ist_from_epoch(self.clock.ts() if ts is None else ts).strftime("%Y-%m-%d %H:%M:%S")

    # ------------------------------------------------------------ exchange
    def on_tick(self, ts):
        for o in self.orders.values():
            self._work(o, ts)

    def _work(self, o, ts):
        if o["orderStatus"] not in ("PENDING", "TRIGGERED", "TRANSIT"):
            return
        p, bid, ask = self.market.quote(o["securityId"], ts)
        if p is None:
            return
        side = o["transactionType"]
        if o["orderType"] in ("STOP_LOSS", "STOP_LOSS_MARKET") and o["orderStatus"] == "PENDING":
            trig = o["triggerPrice"]
            if (side == "SELL" and p <= trig) or (side == "BUY" and p >= trig):
                o["orderStatus"] = "TRIGGERED"
                o["updateTime"] = self._ts_text(ts)
            else:
                return
        limit = o["price"]
        if o["orderType"] == "STOP_LOSS_MARKET" or o["orderType"] == "MARKET":
            limit = ask * 10 if side == "BUY" else 0.0
        if side == "BUY" and limit >= ask:
            self._fill(o, ask, ts)
        elif side == "SELL" and limit <= bid:
            self._fill(o, bid, ts)

    def _fill(self, o, px, ts):
        o["orderStatus"] = "TRADED"
        o["filledQty"] = o["quantity"]
        o["averageTradedPrice"] = float(px)
        o["exchangeTime"] = o["updateTime"] = self._ts_text(ts)

    # ------------------------------------------------------------ accounts
    def get_fund_limits(self):
        self._count("funds")
        return ok({"availabelBalance": self.funds, "sodLimit": self.funds})

    def status_kill_switch(self):
        self._count("killswitch")
        return ok({"killSwitchStatus": self.kill_switch})

    def get_positions(self):
        self._count("positions")
        agg = {}
        for c in self.carry:
            agg[(str(c["securityId"]), "MARGIN")] = {"bq": 0, "sq": 0, "bv": 0.0, "sv": 0.0, "seg": "NSE_FNO",
                                                    "cf": int(c["netQty"]), "cost": float(c["costPrice"])}
        for o in self.orders.values():
            if o["orderStatus"] != "TRADED":
                continue
            a = agg.setdefault((o["securityId"], o["productType"]),
                               {"bq": 0, "sq": 0, "bv": 0.0, "sv": 0.0, "seg": o["exchangeSegment"], "cf": 0,
                                "cost": 0.0})
            if o["transactionType"] == "BUY":
                a["bq"] += o["filledQty"]
                a["bv"] += o["filledQty"] * o["averageTradedPrice"]
            else:
                a["sq"] += o["filledQty"]
                a["sv"] += o["filledQty"] * o["averageTradedPrice"]
        out = []
        for (sid, product), a in agg.items():
            bq, bv = a["bq"] + a["cf"], a["bv"] + a["cf"] * a["cost"]
            closed = min(bq, a["sq"])
            real = 0.0
            if closed:
                real = (a["sv"] / a["sq"] - bv / bq) * closed
            out.append({"securityId": sid, "exchangeSegment": a["seg"], "productType": product,
                        "netQty": bq - a["sq"], "buyQty": a["bq"], "sellQty": a["sq"], "realizedProfit": real,
                        "carryForwardBuyQty": a["cf"], "costPrice": a["cost"] if a["cf"] else
                        (a["bv"] / a["bq"] if a["bq"] else 0.0)})
        return ok(out)

    def get_order_list(self):
        self._count("orderlist")
        return ok([dict(o) for o in self.orders.values()])

    def get_order_by_id(self, order_id):
        self._count("orderbyid")
        o = self.orders.get(str(order_id))
        if o is None:
            return fail("DH-906", "order not found")
        self._work(o, self.clock.ts())
        return ok([dict(o)])

    def get_order_by_correlationID(self, tag):
        self._count("orderbytag")
        for o in self.orders.values():
            if o["correlationId"] == tag:
                return ok(dict(o))
        return fail("DH-906", "no order with this correlation id")

    # ------------------------------------------------------------ orders
    def place_order(self, security_id, exchange_segment, transaction_type, quantity, order_type, product_type, price,
                    trigger_price=0, disclosed_quantity=0, after_market_order=False, validity="DAY",
                    amo_time="OPEN", bo_profit_value=None, bo_stop_loss_Value=None, tag=None):
        self._count("place")
        if self.reject_next:
            self.reject_next -= 1
            return fail("DH-906", "RMS rejection (test)")
        if int(quantity) <= 0 or (order_type in ("LIMIT", "STOP_LOSS") and float(price) <= 0):
            return fail("DH-905", "invalid order")
        self.seq += 1
        oid = "9%07d" % self.seq
        o = {"orderId": oid, "correlationId": tag or "", "orderStatus": "PENDING",
             "transactionType": transaction_type, "securityId": str(security_id),
             "exchangeSegment": exchange_segment, "productType": product_type, "orderType": order_type,
             "quantity": int(quantity), "filledQty": 0, "price": float(price), "triggerPrice": float(trigger_price),
             "averageTradedPrice": 0.0, "createTime": self._ts_text(), "updateTime": self._ts_text(),
             "exchangeTime": "", "omsErrorDescription": ""}
        self.orders[oid] = o
        if order_type in ("STOP_LOSS", "STOP_LOSS_MARKET"):
            p = self.market.price_at(o["securityId"], self.clock.ts())
            if p is not None and ((transaction_type == "SELL" and p <= trigger_price) or
                                  (transaction_type == "BUY" and p >= trigger_price)):
                o["orderStatus"] = "REJECTED"
                o["omsErrorDescription"] = "trigger price already crossed"
                return ok({"orderId": oid, "orderStatus": "REJECTED"})
        self._work(o, self.clock.ts())
        return ok({"orderId": oid, "orderStatus": o["orderStatus"]})

    def modify_order(self, order_id, order_type, leg_name, quantity, price, trigger_price, disclosed_quantity,
                     validity):
        self._count("modify")
        o = self.orders.get(str(order_id))
        if o is None or o["orderStatus"] not in ("PENDING", "TRIGGERED", "TRANSIT"):
            return fail("DH-906", "order cannot be modified")
        o["orderType"], o["quantity"], o["price"] = order_type, int(quantity), float(price)
        o["triggerPrice"] = float(trigger_price)
        if order_type == "LIMIT":
            o["orderStatus"] = "PENDING"
        o["updateTime"] = self._ts_text()
        self._work(o, self.clock.ts())
        return ok({"orderId": o["orderId"], "orderStatus": o["orderStatus"]})

    def cancel_order(self, order_id):
        self._count("cancel")
        o = self.orders.get(str(order_id))
        if o is None or o["orderStatus"] not in ("PENDING", "TRIGGERED", "TRANSIT"):
            return fail("DH-906", "order cannot be cancelled")
        o["orderStatus"] = "CANCELLED"
        o["updateTime"] = self._ts_text()
        return ok({"orderId": o["orderId"], "orderStatus": "CANCELLED"})

    def margin_calculator(self, security_id, exchange_segment, transaction_type, quantity, product_type, price,
                          trigger_price=0):
        self._count("margin")
        need = float(quantity) * float(price) * 0.2
        if exchange_segment == "NSE_FNO" and transaction_type == "SELL":
            need = 120000.0
        return ok({"totalMargin": need, "insufficientBalance": max(0.0, need - self.funds),
                   "availableBalance": self.funds})

    # ------------------------------------------------------------ market data
    def quote_data(self, securities):
        self._count("quote")
        if self.quote_error:
            return fail("DH-904", "Too many requests", 429)
        out = {}
        for seg, ids in securities.items():
            out[seg] = {}
            for i in ids:
                p, bid, ask = self.market.quote(str(i), self.clock.ts())
                if p is None:
                    continue
                out[seg][str(i)] = {"last_price": p, "depth": {"buy": [{"price": bid, "quantity": 100}],
                                                               "sell": [{"price": ask, "quantity": 100}]}}
        return ok({"data": out, "status": "success"})

    def intraday_minute_data(self, security_id, exchange_segment, instrument_type, from_date, to_date, interval=1,
                             oi=False):
        self._count("intraday")
        d0 = date.fromisoformat(str(from_date)[:10])
        d1 = date.fromisoformat(str(to_date)[:10])
        if (d1 - d0).days > 90:
            return fail("DH-905", "date range too long")
        return ok(self.market.history(str(security_id), d0, d1, self.clock.ts()))

    def historical_daily_data(self, *args, **kwargs):
        self._count("daily")
        return fail("DH-907", "not in the test")

    def expired_options_data(self, security_id, exchange_segment, instrument_type, expiry_flag, expiry_code, strike,
                             drv_option_type, required_data, from_date, to_date, interval=1):
        """Rolling ATM option bars: per minute the strike nearest the spot plus the label's offset."""
        self._count("rolling")
        d0 = date.fromisoformat(str(from_date)[:10])
        d1 = date.fromisoformat(str(to_date)[:10])
        under = str(security_id)
        step = 50.0 if under == "13" else 100.0
        right = "CE" if drv_option_type == "CALL" else "PE"
        off = 0 if strike == "ATM" else int(str(strike)[3:])
        cols = {k: [] for k in ("open", "high", "low", "close", "iv", "spot", "strike", "volume", "oi", "timestamp")}
        d = d0
        while d < d1:
            arr = self.market.day(under, d)
            if arr is not None:
                exps = [e for e in NIFTY_EXPIRIES if e >= d] if under == "13" else [BN_EXPIRY]
                code = int(expiry_code)
                if 1 <= code <= len(exps):
                    exp = exps[code - 1]
                    m, o, h, l, c, v = arr
                    for i in range(len(m)):
                        k = round(c[i] / step) * step + off * step
                        t = max(((exp - d).days * 1440 + (930 - m[i])) / 1440.0, 0.02) / 365.0
                        px = [max(0.05, bs_price(float(x), k, t, 0.12, right)) for x in (o[i], h[i], l[i], c[i])]
                        hi, lo = (px[1], px[2]) if right == "CE" else (px[2], px[1])
                        cols["open"].append(round(px[0], 2))
                        cols["high"].append(round(max(hi, px[0], px[3]), 2))
                        cols["low"].append(round(min(lo, px[0], px[3]), 2))
                        cols["close"].append(round(px[3], 2))
                        cols["iv"].append(12.0)
                        cols["spot"].append(float(c[i]))
                        cols["strike"].append(float(k))
                        cols["volume"].append(1000.0)
                        cols["oi"].append(0.0)
                        cols["timestamp"].append(float(epoch_of(d, int(m[i]))))
            d += timedelta(days=1)
        leg = cols if cols["timestamp"] else None
        return ok({"data": {"ce": leg if right == "CE" else None, "pe": leg if right == "PE" else None}})

    def expiry_list(self, *args, **kwargs):
        return fail("DH-907", "not in the test")

    def option_chain(self, under_security_id, under_exchange_segment, expiry):
        """Dhan's /optionchain shape: {"data": {"last_price", "oc": {"<strike>.000000": {"ce": {...}, "pe": ...}}}}"""
        self._count("chain")
        exp = date.fromisoformat(str(expiry)[:10])
        now = self.clock.ts()
        oc = {}
        for spec in self.market.specs.values():
            if spec.kind != "opt" or spec.parent != str(under_security_id) or spec.expiry != exp:
                continue
            p, bid, ask = self.market.quote(spec.sid, now)
            if p is None:
                continue
            row = oc.setdefault("%.6f" % spec.strike, {})
            row[spec.right.lower()] = {"last_price": p, "top_bid_price": bid, "top_ask_price": ask,
                                       "security_id": int(spec.sid), "oi": 0, "volume": 1000}
        if not oc:
            return fail("DH-905", "no option chain for this expiry")
        spot = self.market.price_at(str(under_security_id), now)
        return ok({"data": {"last_price": spot, "oc": oc}, "status": "success"})


# ----------------------------------------------------------------------------- feed
class FakeFeed:
    """MarketFeed stand-in: keeps the subscriptions; ticks are pushed by the clock hook of run_day()."""

    instances = []

    def __init__(self, client_id, token, live, stale_seconds=20, market_open_fn=None):
        self.live = live
        self.subs = {}
        self.connected = False
        self.gave_up = False
        self.cum = {}
        FakeFeed.instances.append(self)

    def subscribe(self, segment, security_id, mode):
        self.subs[(segment, str(security_id))] = mode

    def unsubscribe(self, segment, security_id):
        self.subs.pop((segment, str(security_id)), None)

    def start(self):
        self.connected = True
        self.live.on_connected(True)

    def stop(self):
        self.connected = False

    def push(self, market, ts):
        """Deliver the trades of second ts (if it is one of the tick seconds) for every subscription."""
        if not self.connected:
            return
        sec = int(ts) % 60
        if sec not in TICK_OFFSETS:
            return
        pkts = []
        for (seg, sid), mode in list(self.subs.items()):
            arr, i = market.bar_index(sid, ts)
            if arr is None or i is None:
                continue
            m, o, h, l, c, v = arr
            px = market.tick_price(arr, i, sec)
            day = ist_from_epoch(ts).date()
            ck = (sid, day)
            if ck not in self.cum:
                self.cum[ck] = float(np.sum(v[:i]))      # joined mid-session: volume so far
            self.cum[ck] += float(v[i]) / 4.0
            ltt = int(ts) + LTT_SHIFT
            if mode == 15:
                pkts.append({"code": 2, "segment": seg, "security_id": sid, "ltp": px, "ltt": ltt})
                continue
            p = {"code": 4 if mode == 17 else 8, "segment": seg, "security_id": sid, "ltp": px, "ltq": 1, "ltt": ltt,
                 "atp": px, "volume": int(self.cum[ck]), "total_sell": 1000, "total_buy": 1000,
                 "day_open": float(o[0]), "day_close": 0.0, "day_high": float(np.max(h[:i + 1])),
                 "day_low": float(np.min(l[:i + 1]))}
            if mode == 21:
                _, bid, ask = market.quote(sid, ts)
                p.update({"oi": 0, "oi_high": 0, "oi_low": 0,
                          "bids": [(bid, 500, 5)] + [(bid - 0.05 * j, 500, 5) for j in range(1, 5)],
                          "asks": [(ask, 500, 5)] + [(ask + 0.05 * j, 500, 5) for j in range(1, 5)]})
            pkts.append(p)
        if pkts:
            self.live.on_packets(pkts, recv=float(ts) + 0.2)


# ----------------------------------------------------------------------------- running a day
class LogCapture(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.records = []

    def emit(self, record):
        self.records.append(record)

    def lines(self, level=logging.DEBUG):
        return [r.getMessage() for r in self.records if r.levelno >= level]

    def find(self, text):
        return [r.getMessage() for r in self.records if text in r.getMessage()]


@contextlib.contextmanager
def patched(ns, clock, sdk, master_df, feed_cls=FakeFeed):
    """Patch the runtime namespace `ns` (the runtime module, or a merged single-file module) for a fake day."""
    saved = {k: ns.__dict__[k] for k in ("Clock", "MarketFeed", "download_master")}
    saved_sleep, saved_mono = time.sleep, time.monotonic
    saved_mod = sys.modules.get("dhanhq")
    fake = types.ModuleType("dhanhq")
    fake.DhanContext = lambda client_id, token: (client_id, token)
    fake.dhanhq = lambda ctx: sdk
    ns.Clock = lambda: clock
    ns.MarketFeed = feed_cls
    ns.download_master = lambda url, keep, **kw: master_df[keep(master_df)].reset_index(drop=True)
    time.sleep = clock.advance           # every wait in the strategies runs on simulated time
    time.monotonic = clock.ts
    sys.modules["dhanhq"] = fake
    try:
        yield
    finally:
        for k, v in saved.items():
            ns.__dict__[k] = v
        time.sleep, time.monotonic = saved_sleep, saved_mono
        if saved_mod is not None:
            sys.modules["dhanhq"] = saved_mod
        else:
            sys.modules.pop("dhanhq", None)


TEST_OVERRIDES = {"CLIENT_ID": "1000000001", "ACCESS_TOKEN": "test-token", "ORDER_RATE_PER_SEC": 1000,
                  "DATA_RATE_PER_SEC": 1000, "NON_TRADING_RATE_PER_SEC": 1000, "QUOTE_MIN_INTERVAL_SECONDS": 0.001,
                  "OPTION_CHAIN_MIN_INTERVAL_SECONDS": 0.001, "LOOP_SLEEP_SECONDS": 1.0}


class Day:
    """One simulated session of one strategy."""

    def __init__(self, ns, cls, config, overrides=None, start="09:05", market=None, sdk=None, specs=None,
                 master=None, day=TEST_DAY, clock=None):
        if market is None:
            specs, master = build_universe()
            market = Market(specs, day)
        self.market, self.master = market, master
        h, m = (int(x) for x in start.split(":"))
        self.clock = clock or FakeClock(epoch_of(day, h * 60 + m))
        self.sdk = sdk or FakeDhan(market, self.clock)
        self.ns = ns
        self.cls = cls
        ov = dict(TEST_OVERRIDES)
        ov.update(overrides or {})
        self.config = config
        self.overrides = ov
        self.cap = LogCapture()
        self.strat = None
        self.feed = None

    def _hook(self, ts):
        if self.strat is not None and self.strat.feed is not None:
            self.strat.feed.push(self.market, ts)

    def run(self, until=None, replay=False, keep_open=False):
        """Run the strategy as run_strategy would (start + loop, or connect + replay); until="HH:MM" stops the
        loop there (positions stay open)."""
        root = logging.getLogger()
        root.addHandler(self.cap)
        root.setLevel(logging.INFO)
        self.clock.hooks.insert(0, self._hook)
        try:
            with patched(self.ns, self.clock, self.sdk, self.master):
                cfg = self.ns.build_config(self.config, self.overrides)
                self.strat = self.cls(cfg)
                if replay:
                    self.strat.log_banner()
                    if self.strat.connect():
                        self.strat.replay(int(cfg.REPLAY_DAYS))
                    return self.strat
                if until is not None:
                    hh, mm = (int(x) for x in until.split(":"))
                    stop_ts = epoch_of(self.clock.now().date(), hh * 60 + mm)
                    clock = self.clock

                    def stopper(ts, strat=self.strat):
                        if ts >= stop_ts:
                            strat.stop_flag = True
                    clock.hooks.append(stopper)
                if self.strat.start():
                    self.strat.loop()
                if not keep_open:
                    self.strat.shutdown()
            return self.strat
        finally:
            self.clock.hooks.remove(self._hook)
            for h in list(self.clock.hooks):
                if getattr(h, "__name__", "") == "stopper":
                    self.clock.hooks.remove(h)
            root.removeHandler(self.cap)

    def errors(self):
        return [r.getMessage() for r in self.cap.records if r.levelno >= logging.ERROR]
