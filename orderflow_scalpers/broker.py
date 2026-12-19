"""
broker.py - rate-limited, retrying wrapper around the official `dhanhq` SDK (2.3.x).

* Every REST call goes through the SDK. Its HTTP parser is wrapped so failures keep their HTTP status and
  error body.
* Per-category token buckets keep the strategy under Dhan's limits (orders 10/s, data 5/s, quotes 1/s,
  option chain 1 per 3 s, other 20/s), well below them by default because up to five strategies share one
  account's limits.
* Idempotent calls (reads, cancel, modify) retry with backoff on rate-limit and transient errors. Order
  placement is never blindly retried: after an unclear failure the caller looks the order up by its
  correlation id first.
"""

import logging
import random
import threading
import time

blog = logging.getLogger("ofs.broker")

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


class ApiResult:
    __slots__ = ("ok", "data", "err_no", "message", "http_status", "kind")

    def __init__(self, ok, data=None, err_no="", message="", http_status=0, kind=""):
        self.ok, self.data, self.err_no, self.message = ok, data, err_no, message
        self.http_status, self.kind = http_status, kind   # kind: auth|rate|transient|not_subscribed|input|...

    def short(self):
        if self.ok:
            return "ok"
        return "%s %s %s (http %s)" % (self.kind, self.err_no, (self.message or "")[:160], self.http_status)


def _first(x):
    if isinstance(x, list):
        return x[0] if x else None
    return x


def _as_list(x):
    if isinstance(x, list):
        return x
    if isinstance(x, dict) and x:
        return [x]
    return []


class Broker:
    def __init__(self, dhan, cfg, now=time.time):
        self.dhan = dhan
        self.cfg = cfg
        self.now = now                  # the strategy's clock (epoch seconds)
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
        self.auth_failed = False        # Dhan refused the token at least once in this run
        self.auth_streak = 0            # refusals in a row, no call succeeding in between
        self.auth_streak_since = 0.0    # when the current run of refusals started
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
        """Pull (error number, message) out of the various Dhan error shapes."""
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
                err_no, msg = self._error_fields(data)
                return self._classify(err_no, msg or str(data)[:300], hs)
            return ApiResult(True, data, http_status=hs)
        err_no, msg = self._error_fields(resp.get("raw"))
        if not err_no:
            err_no, msg2 = self._error_fields({"remarks": resp.get("remarks")})
            msg = msg or msg2
        if not msg:
            msg = str(resp.get("remarks") or resp.get("raw") or "")[:300]
        return self._classify(err_no, msg, hs)

    def _classify(self, err_no, msg, hs):
        err_no = (err_no or "").strip()
        if err_no in AUTH_CODES or hs in (401, 403):
            kind = "auth"
        elif err_no in RATE_CODES or hs == 429:
            kind = "rate"
        elif err_no in NOT_SUBSCRIBED_CODES:
            kind = "not_subscribed"
        elif err_no in TRANSIENT_CODES or hs >= 500 or hs == 0:
            kind = "transient"          # hs == 0: network error / timeout inside the SDK
        elif err_no == "DH-905":
            kind = "input"
        elif err_no == "DH-906":
            kind = "order"
        elif err_no == "DH-907":
            kind = "data"
        else:
            kind = "unknown"
        return ApiResult(False, None, err_no, msg, hs, kind)

    def call(self, category, fn, *args, idempotent=True, retries=3, **kwargs):
        attempt = 0
        while True:
            self.lim[category].acquire()
            self.calls[category] += 1
            try:
                resp = fn(*args, **kwargs)
            except Exception as e:  # the SDK raises on local validation errors
                resp = {"status": "failure", "remarks": "%s: %s" % (type(e).__name__, e), "data": "",
                        "http_status": -1}
            res = self._to_result(resp)
            if res.ok:
                self.auth_streak = 0
                return res
            if res.kind == "auth":
                self.auth_failed = True
                self.auth_streak += 1
                if self.auth_streak == 1:       # once per run of refusals, not once per call
                    self.auth_streak_since = self.now()
                    blog.critical("AUTH error from Dhan (%s). Token expired/invalid? New orders impossible.",
                                  res.short())
                else:
                    blog.debug("AUTH error again (%d in a row): %s", self.auth_streak, res.short())
                return res
            if res.kind == "not_subscribed":
                self.not_subscribed = True
            if res.http_status == -1:
                res.kind = "input"
                return res
            retryable = res.kind == "rate" or (idempotent and res.kind == "transient")
            if not retryable or attempt >= retries:
                return res
            delay = (1.0 if res.kind == "rate" else 0.4) * (2 ** attempt) + random.uniform(0, 0.3)
            blog.warning("API retry %d in %.1fs: %s", attempt + 1, delay, res.short())
            time.sleep(delay)
            attempt += 1

    # ------------------------------------------------------------- accounts
    def fund_limits(self):
        return self.call("other", self.dhan.get_fund_limits)

    def positions(self):
        r = self.call("other", self.dhan.get_positions)
        if r.ok:
            r.data = _as_list(r.data)
        return r

    def order_list(self):
        r = self.call("other", self.dhan.get_order_list)
        if r.ok:
            r.data = _as_list(r.data)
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

    def kill_switch_status(self):
        return self.call("other", self.dhan.status_kill_switch, retries=1)

    # ---------------------------------------------------------------- orders
    def place_order(self, **kw):
        return self.call("order", self.dhan.place_order, idempotent=False, **kw)

    def modify_order(self, order_id, order_type, quantity, price, trigger_price, validity="DAY", leg_name="NA"):
        return self.call("order", self.dhan.modify_order, str(order_id), order_type, leg_name, int(quantity),
                         float(price), float(trigger_price), 0, validity, retries=2)

    def cancel_order(self, order_id):
        return self.call("order", self.dhan.cancel_order, str(order_id), retries=2)

    # ------------------------------------------------------------ market data
    def intraday(self, security_id, segment, instrument, from_date, to_date, interval=1, oi=False):
        return self.call("data", self.dhan.intraday_minute_data, str(security_id), segment, instrument,
                         from_date, to_date, interval=int(interval), oi=bool(oi))

    def daily(self, security_id, segment, instrument, from_date, to_date):
        return self.call("data", self.dhan.historical_daily_data, str(security_id), segment, instrument,
                         from_date, to_date)

    def rolling_option(self, under_id, segment, instrument, expiry_flag, expiry_code, strike, option_type,
                       from_date, to_date, interval=1):
        """Expired options data (/charts/rollingoption): 1-minute bars of the option `strike` ("ATM", "ATM+1",
        ...) of the underlying's `expiry_code` WEEK / MONTH expiry; option_type CALL / PUT."""
        try:
            fn = self.dhan.expired_options_data
        except AttributeError:
            return ApiResult(False, kind="input", message="this dhanhq version has no expired_options_data")
        return self.call("data", fn, str(under_id), segment, instrument, expiry_flag, int(expiry_code), strike,
                         option_type, ["open", "high", "low", "close", "iv", "spot", "strike", "volume"],
                         from_date, to_date, interval=int(interval))

    def expiry_list(self, under_id, under_segment):
        return self.call("chain", self.dhan.expiry_list, int(under_id), under_segment)

    def option_chain(self, under_id, under_segment, expiry):
        return self.call("chain", self.dhan.option_chain, int(under_id), under_segment, expiry)

    def quote(self, segment, ids, retries=3):
        """Full market quote of up to 1000 instruments of one segment: {security_id(str): quote_dict}."""
        r = self.call("quote", self.dhan.quote_data, {segment: [int(i) for i in ids]}, retries=retries)
        if r.ok:
            seg = (r.data or {}).get(segment, {}) if isinstance(r.data, dict) else {}
            r.data = {str(k): v for k, v in seg.items()}
        return r
