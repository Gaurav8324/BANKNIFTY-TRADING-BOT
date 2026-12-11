"""
broker.py - rate-limited, retrying wrapper around the official `dhanhq` SDK.

* Every REST call goes through the SDK (dhanhq 2.3.x). The SDK's HTTP parser is
  wrapped so failures keep their HTTP status and error body.
* Per-category token buckets keep us under Dhan's limits:
  Order APIs 10/s, Data APIs 5/s, Market Quote 1/s, Option Chain 1 per 3 s,
  Non-trading APIs 20/s (we run a little below each).
* Idempotent calls (reads, cancel, modify) retry with backoff on rate-limit and
  transient errors. Order *placement* is never blindly retried: after an
  unclear failure the caller looks the order up by its correlation id first.
"""

import logging
import random
import threading
import time
from dataclasses import dataclass

log = logging.getLogger("nbcb.broker")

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


@dataclass
class ApiResult:
    ok: bool
    data: object = None
    code: str = ""
    message: str = ""
    http_status: int = 0
    kind: str = ""          # auth | rate | transient | not_subscribed | input | order | data | unknown

    def short(self):
        if self.ok:
            return "ok"
        return "%s %s %s (http %s)" % (self.kind, self.code, (self.message or "")[:160], self.http_status)


def _first(x):
    if isinstance(x, list):
        return x[0] if x else None
    return x


def _fn_name(fn):
    try:
        return fn.__name__
    except AttributeError:
        return "?"


class Broker:
    def __init__(self, dhan, cfg):
        self.dhan = dhan
        self.cfg = cfg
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
        self.auth_failed = False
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
        """Pull (code, message) out of the various Dhan error shapes."""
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
                code, msg = self._error_fields(data)
                return self._classify(code, msg or str(data)[:300], hs)
            return ApiResult(True, data, http_status=hs)
        code, msg = self._error_fields(resp.get("raw"))
        if not code:
            code, msg2 = self._error_fields({"remarks": resp.get("remarks")})
            msg = msg or msg2
        if not msg:
            msg = str(resp.get("remarks") or resp.get("raw") or "")[:300]
        return self._classify(code, msg, hs)

    def _classify(self, code, msg, hs):
        code = (code or "").strip()
        if code in AUTH_CODES or hs in (401, 403):
            kind = "auth"
        elif code in RATE_CODES or hs == 429:
            kind = "rate"
        elif code in NOT_SUBSCRIBED_CODES:
            kind = "not_subscribed"
        elif code in TRANSIENT_CODES or hs >= 500 or hs == 0:
            kind = "transient"          # hs == 0: network error / timeout inside the SDK
        elif code == "DH-905":
            kind = "input"
        elif code == "DH-906":
            kind = "order"
        elif code == "DH-907":
            kind = "data"
        else:
            kind = "unknown"
        return ApiResult(False, None, code, msg, hs, kind)

    def call(self, category, fn, *args, idempotent=True, retries=3, **kwargs):
        attempt = 0
        while True:
            self.lim[category].acquire()
            self.calls[category] += 1
            try:
                resp = fn(*args, **kwargs)
            except Exception as e:  # SDK raises ValueError on local validation errors
                resp = {"status": "failure", "remarks": "%s: %s" % (type(e).__name__, e), "data": "",
                        "http_status": -1}
            res = self._to_result(resp)
            if res.ok:
                return res
            if res.kind == "auth":
                self.auth_failed = True
                log.critical("AUTH error from Dhan (%s). Token expired/invalid? New orders impossible.", res.short())
                return res
            if res.kind == "not_subscribed":
                self.not_subscribed = True
            if res.http_status == -1:
                res.kind = "input"
                return res
            retryable = res.kind == "rate" or (idempotent and res.kind == "transient")
            if not retryable or attempt >= retries:
                return res
            delay = (1.0 if res.kind == "rate" else 0.4) * (2 ** attempt) + random.uniform(0, 0.2)
            log.warning("API %s retry %d in %.1fs: %s", _fn_name(fn), attempt + 1, delay, res.short())
            time.sleep(delay)
            attempt += 1

    # ------------------------------------------------------------- accounts
    def fund_limits(self):
        return self.call("other", self.dhan.get_fund_limits)

    def positions(self):
        r = self.call("other", self.dhan.get_positions)
        if r.ok and not isinstance(r.data, list):
            r.data = [] if not r.data else [r.data] if isinstance(r.data, dict) else []
        return r

    def order_list(self):
        r = self.call("other", self.dhan.get_order_list)
        if r.ok and not isinstance(r.data, list):
            r.data = [] if not r.data else [r.data] if isinstance(r.data, dict) else []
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

    def trade_book(self):
        return self.call("other", self.dhan.get_trade_book)

    def kill_switch_status(self):
        return self.call("other", self.dhan.status_kill_switch, retries=1)

    def set_pnl_exit(self, profit_value, loss_value):
        return self.call("other", self.dhan.set_pnl_exit, profit_value, loss_value, ["INTRADAY"], False)

    # ---------------------------------------------------------------- orders
    def place_order(self, **kw):
        return self.call("order", self.dhan.place_order, idempotent=False, **kw)

    def modify_order(self, order_id, order_type, quantity, price, trigger_price, validity="DAY", leg_name="NA"):
        return self.call("order", self.dhan.modify_order, str(order_id), order_type, leg_name, int(quantity),
                         float(price), float(trigger_price), 0, validity, retries=2)

    def cancel_order(self, order_id):
        return self.call("order", self.dhan.cancel_order, str(order_id), retries=2)

    def place_super_order(self, **kw):
        return self.call("order", self.dhan.place_super_order, idempotent=False, **kw)

    def modify_super_order(self, order_id, leg_name, **kw):
        return self.call("order", self.dhan.modify_super_order, str(order_id), kw.pop("order_type", "LIMIT"),
                         leg_name, retries=2, **kw)

    def cancel_super_order(self, order_id, leg):
        return self.call("order", self.dhan.cancel_super_order, str(order_id), leg, retries=2)

    def super_order_list(self):
        return self.call("other", self.dhan.get_super_order_list)

    # ------------------------------------------------------------ market data
    def intraday(self, security_id, segment, instrument, from_date, to_date, interval=5, oi=False):
        return self.call("data", self.dhan.intraday_minute_data, str(security_id), segment, instrument,
                         from_date, to_date, interval=int(interval), oi=bool(oi))

    def rolling_option(self, under_id, expiry_flag, expiry_code, strike, option_type, from_date, to_date, interval=1):
        """Expired options data (/charts/rollingoption): 1-minute bars of the option `strike` ("ATM", "ATM+1", ...)
        of the underlying's `expiry_code` (1 near, 2 next, 3 far) WEEK / MONTH expiry; option_type CALL / PUT.
        One day per call."""
        try:
            fn = self.dhan.expired_options_data
        except AttributeError:
            return ApiResult(False, kind="input", message="this dhanhq version has no expired_options_data")
        return self.call("data", fn, str(under_id), "NSE_FNO", "OPTIDX", expiry_flag, int(expiry_code), strike,
                         option_type, ["open", "high", "low", "close", "iv", "spot", "strike"], from_date, to_date,
                         interval=int(interval))

    def expiry_list(self, under_id, under_segment):
        return self.call("chain", self.dhan.expiry_list, int(under_id), under_segment)

    def option_chain(self, under_id, under_segment, expiry):
        return self.call("chain", self.dhan.option_chain, int(under_id), under_segment, expiry)

    def quote(self, segment, ids):
        """Full market quote: returns {security_id(str): quote_dict}."""
        r = self.call("quote", self.dhan.quote_data, {segment: [int(i) for i in ids]})
        if r.ok:
            seg = (r.data or {}).get(segment, {}) if isinstance(r.data, dict) else {}
            r.data = {str(k): v for k, v in seg.items()}
        return r
