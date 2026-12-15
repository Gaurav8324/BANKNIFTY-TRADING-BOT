"""
data.py - clock, sessions, the instrument master, history parsing and option-expiry helpers.

Nothing here writes to disk: Dhan Cloud blocks file access, so the instrument master is downloaded into
memory (the SDK's fetch_security_list() would write a CSV file).
"""

import io
import logging
import math
import time
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import requests

dlog = logging.getLogger("ofs.data")

IST = timezone(timedelta(hours=5, minutes=30))


# --------------------------------------------------------------------------- #
# clock
# --------------------------------------------------------------------------- #
class Clock:
    """Wall clock in IST, with an optional correction measured against Dhan's servers."""

    def __init__(self):
        self.offset = 0.0

    def ts(self):
        return datetime.now(timezone.utc).timestamp() + self.offset

    def now(self):
        return datetime.fromtimestamp(self.ts(), IST).replace(tzinfo=None)

    def calibrate(self, http_date_header, max_apply=120.0, min_apply=1.5):
        """Use an HTTP `Date` header (1 s resolution) to detect gross clock skew."""
        if not http_date_header:
            return None
        try:
            from email.utils import parsedate_to_datetime
            server = parsedate_to_datetime(http_date_header).timestamp() + 0.5
            skew = server - datetime.now(timezone.utc).timestamp()
            if min_apply <= abs(skew) <= max_apply:
                self.offset = skew
            return skew
        except Exception:
            return None


def ist_from_epoch(ts):
    return datetime.fromtimestamp(float(ts), IST).replace(tzinfo=None)


def epoch_from_ist(dt):
    return dt.replace(tzinfo=IST).timestamp()


def minute_of(dt):
    return dt.hour * 60 + dt.minute


def day_int(d):
    return d.year * 10000 + d.month * 100 + d.day


def int_day(n):
    return date(n // 10000, (n // 100) % 100, n % 100)


def mhhmm(minute):
    return "%02d:%02d" % (int(minute) // 60, int(minute) % 60)


def to_minute(text):
    h, m = str(text).strip().split(":")[:2]
    return int(h) * 60 + int(m)


# --------------------------------------------------------------------------- #
# trading calendar
# --------------------------------------------------------------------------- #
class Calendar:
    def __init__(self, holidays):
        self.holidays = set()
        for h in holidays or []:
            try:
                self.holidays.add(date.fromisoformat(str(h)))
            except ValueError:
                dlog.warning("Ignoring bad holiday date %r", h)

    def is_trading_day(self, d):
        return d.weekday() < 5 and d not in self.holidays

    def next_trading_day(self, d):
        d = d + timedelta(days=1)
        while not self.is_trading_day(d):
            d += timedelta(days=1)
        return d

    def prev_trading_day(self, d):
        d = d - timedelta(days=1)
        while not self.is_trading_day(d):
            d -= timedelta(days=1)
        return d

    def trading_days_between(self, d0, d1):
        """Trading days after d0 up to and including d1."""
        n, d = 0, d0 + timedelta(days=1)
        while d <= d1:
            if self.is_trading_day(d):
                n += 1
            d += timedelta(days=1)
        return n


def us_dst(d):
    """True when US daylight saving time is in force on date d (second Sunday of March to the first Sunday of
    November): MCX then closes at 23:30 and the US EIA report is out at 20:00 IST (else 23:55 and 21:00)."""
    def nth_sunday(y, m, n):
        x = date(y, m, 1)
        x += timedelta(days=(6 - x.weekday()) % 7)
        return x + timedelta(days=7 * (n - 1))
    return nth_sunday(d.year, 3, 2) <= d < nth_sunday(d.year, 11, 1)


# --------------------------------------------------------------------------- #
# instrument master
# --------------------------------------------------------------------------- #
MASTER_COLS = ["EXCH_ID", "SEGMENT", "SECURITY_ID", "INSTRUMENT", "UNDERLYING_SECURITY_ID", "UNDERLYING_SYMBOL",
               "SYMBOL_NAME", "DISPLAY_NAME", "LOT_SIZE", "SM_EXPIRY_DATE", "STRIKE_PRICE", "OPTION_TYPE",
               "TICK_SIZE", "SERIES"]
SEGMENTS = {("NSE", "I"): "IDX_I", ("NSE", "D"): "NSE_FNO", ("NSE", "E"): "NSE_EQ", ("MCX", "M"): "MCX_COMM",
            ("MCX", "D"): "MCX_COMM", ("MCX", "C"): "MCX_COMM"}


class Contract:
    __slots__ = ("security_id", "segment", "instrument", "symbol", "display", "underlying", "lot_size",
                 "tick_size", "expiry", "strike", "option_type", "series")

    def __init__(self, security_id, segment, instrument, symbol, display="", underlying="", lot_size=1,
                 tick_size=0.05, expiry=None, strike=0.0, option_type="", series=""):
        self.security_id, self.segment, self.instrument = str(security_id), segment, instrument
        self.symbol, self.display, self.underlying = symbol, display, underlying
        self.lot_size, self.tick_size, self.expiry = int(lot_size or 1), float(tick_size or 0.05), expiry
        self.strike, self.option_type, self.series = float(strike or 0.0), option_type, series

    def label(self):
        return self.display or self.symbol

    def __repr__(self):
        return "Contract(%s %s %s)" % (self.label(), self.segment, self.security_id)


def normalise_tick(raw):
    """Dhan's master gives F&O / equity / MCX tick sizes in paise (5.0 = Rs 0.05) and index ticks in rupees."""
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return 0.05
    if v <= 0:
        return 0.05
    return v / 100.0 if v >= 1.0 else v


def download_master(url, keep, timeout=120, tries=3):
    """Download the detailed instrument master into memory; keep(df) -> boolean mask of the rows to keep."""
    last = None
    for i in range(tries):
        try:
            r = requests.get(url, timeout=timeout)
            r.raise_for_status()
            df = pd.read_csv(io.BytesIO(r.content), usecols=lambda c: c in MASTER_COLS, dtype=str,
                             low_memory=False)
            del r
            for c in MASTER_COLS:
                if c not in df.columns:
                    df[c] = ""
            df = df.fillna("")
            return df[keep(df)].reset_index(drop=True)
        except (requests.RequestException, ValueError) as e:
            last = e
            dlog.warning("Instrument master download failed (%d/%d): %s", i + 1, tries, type(e).__name__)
            time.sleep(5 * (i + 1))
    raise IOError("instrument master unavailable: %s" % last)


class InstrumentMaster:
    def __init__(self, df):
        self.df = df.copy()
        self.df["_expiry"] = pd.to_datetime(self.df["SM_EXPIRY_DATE"].astype(str).str.slice(0, 10),
                                            format="%Y-%m-%d", errors="coerce").dt.date
        self.df["_strike"] = pd.to_numeric(self.df["STRIKE_PRICE"], errors="coerce")
        self.by_id = {}
        for i in range(len(self.df)):
            row = self.df.iloc[i]
            self.by_id[(str(row["SECURITY_ID"]), str(row["EXCH_ID"]))] = row

    def contract(self, row):
        seg = SEGMENTS.get((str(row["EXCH_ID"]), str(row["SEGMENT"])), "")
        if not seg:
            seg = "MCX_COMM" if str(row["EXCH_ID"]) == "MCX" else "NSE_FNO"
        exp = row["_expiry"]
        exp = exp if isinstance(exp, date) and exp.year > 1900 else None
        strike = float(row["_strike"]) if not pd.isna(row["_strike"]) else 0.0
        try:
            lot = int(float(row["LOT_SIZE"]))
        except (TypeError, ValueError):
            lot = 1
        name = str(row["SYMBOL_NAME"])
        if seg == "NSE_EQ":
            # Dhan's detailed master keeps a stock's trading symbol (RELIANCE) in UNDERLYING_SYMBOL and its
            # company name (RELIANCE INDUSTRIES LTD) in SYMBOL_NAME
            name = str(row["UNDERLYING_SYMBOL"]) or name
            und = name
        else:
            und = str(row["UNDERLYING_SYMBOL"]) if seg != "IDX_I" else name
        opt = str(row["OPTION_TYPE"]) if str(row["OPTION_TYPE"]) in ("CE", "PE") else ""
        return Contract(str(row["SECURITY_ID"]), seg, str(row["INSTRUMENT"]), name,
                        str(row["DISPLAY_NAME"]), und or str(row["SYMBOL_NAME"]), lot,
                        normalise_tick(row["TICK_SIZE"]), exp, strike, opt, str(row["SERIES"]))

    def rows(self, exch=None, instrument=None, underlying=None, symbol=None, segment=None):
        d = self.df
        if exch is not None:
            d = d[d["EXCH_ID"] == exch]
        if segment is not None:
            d = d[d["SEGMENT"] == segment]
        if instrument is not None:
            d = d[d["INSTRUMENT"].isin(instrument if isinstance(instrument, (list, tuple, set)) else [instrument])]
        if underlying is not None:
            d = d[d["UNDERLYING_SYMBOL"] == underlying]
        if symbol is not None:
            d = d[d["SYMBOL_NAME"] == symbol]
        return d

    def index(self, symbol):
        rows = self.rows("NSE", segment="I", symbol=symbol)
        if rows.empty:
            raise LookupError("index %s not found in the instrument master" % symbol)
        return self.contract(rows.iloc[0])

    def future(self, underlying, today, exch="NSE", instrument="FUTIDX", roll_on_expiry_day=True, min_days=0):
        """Nearest future of `underlying` expiring after today (or on/after it), at least min_days away."""
        rows = self.rows(exch, instrument, underlying)
        rows = rows[rows["_expiry"].notna()]
        rows = rows[rows["_expiry"] > today] if roll_on_expiry_day else rows[rows["_expiry"] >= today]
        if min_days:
            rows = rows[[(e - today).days >= min_days for e in rows["_expiry"]]]
        if rows.empty:
            raise LookupError("no live %s %s future" % (exch, underlying))
        return self.contract(rows.sort_values("_expiry").iloc[0])

    def by_security(self, security_id, exch="NSE"):
        row = self.by_id.get((str(security_id), exch))
        return None if row is None else self.contract(row)

    def option_expiries(self, underlying, exch="NSE", instrument="OPTIDX"):
        rows = self.rows(exch, instrument, underlying)
        return sorted({d for d in rows["_expiry"] if isinstance(d, date) and d.year > 1900})

    def option_strikes(self, underlying, expiry, option_type, exch="NSE", instrument="OPTIDX"):
        rows = self.rows(exch, instrument, underlying)
        rows = rows[(rows["_expiry"] == expiry) & (rows["OPTION_TYPE"] == option_type)]
        return sorted({float(s) for s in rows["_strike"] if not pd.isna(s)})

    def option(self, underlying, expiry, strike, option_type, exch="NSE", instrument="OPTIDX"):
        rows = self.rows(exch, instrument, underlying)
        rows = rows[(rows["_expiry"] == expiry) & (rows["OPTION_TYPE"] == option_type)
                    & ((rows["_strike"] - float(strike)).abs() < 1e-6)]
        return None if rows.empty else self.contract(rows.iloc[0])

    def equity(self, symbol):
        """NSE stock by trading symbol. Dhan's detailed master has it in UNDERLYING_SYMBOL (SYMBOL_NAME holds the
        company name); SYMBOL_NAME is tried too, for masters that put the symbol there."""
        rows = self.rows("NSE", "EQUITY", underlying=symbol)
        if rows.empty:
            rows = self.rows("NSE", "EQUITY", symbol=symbol)
        if "SERIES" in rows and (rows["SERIES"] == "EQ").any():
            rows = rows[rows["SERIES"] == "EQ"]
        return None if rows.empty else self.contract(rows.iloc[0])

    def fno_stocks(self):
        """Symbols of NSE stocks with listed stock futures (the F&O list)."""
        return sorted(set(self.rows("NSE", "FUTSTK")["UNDERLYING_SYMBOL"]) - {""})


def atm_strike(price, strikes):
    """Listed strike nearest to price (ties: the lower)."""
    if not strikes:
        return None
    return min(strikes, key=lambda s: (abs(s - price), s))


def strike_step(strikes):
    """The usual gap between listed strikes (the most common one; ties: the smaller)."""
    s = sorted(set(float(x) for x in strikes))
    count = {}
    for a, b in zip(s, s[1:]):
        g = round(b - a, 2)
        if g > 0:
            count[g] = count.get(g, 0) + 1
    return float(max(count, key=lambda g: (count[g], -g))) if count else 0.0


def choose_expiry(expiries, today, min_days=1):
    """Nearest expiry at least `min_days` (>= 1) calendar days away: on an expiry's own day, the next one."""
    for d in sorted(expiries or []):
        if (d - today).days >= max(1, int(min_days)):
            return d
    return None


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


# --------------------------------------------------------------------------- #
# history
# --------------------------------------------------------------------------- #
_note = {"shift": False}


def epoch_shift(starts, lo_min=9 * 60, hi_min=23 * 60 + 59):
    """0 if the API's timestamps are true UTC epochs, 19800 if they are IST wall-clock epochs (decided from the
    data: real bars fall inside market hours, IST)."""
    a = np.asarray(starts, dtype=np.int64)
    if a.size == 0:
        return 0
    lo, hi = lo_min * 60, hi_min * 60

    def share(x):
        tod = x % 86400
        return ((tod >= lo) & (tod < hi)).mean()
    if share(a + 19800) >= 0.9:
        return 0
    if share(a) >= 0.9:
        if not _note["shift"]:
            _note["shift"] = True
            dlog.warning("History API timestamps look IST-shifted; correcting by -19800 s")
        return 19800
    return 0


def parse_bars(payload, now_ts=None, bar_seconds=60):
    """Dhan /charts/intraday arrays -> list of bars (day_int, minute, o, h, l, c, v, oi), oldest first, closed only
    (bar start + bar_seconds <= now_ts when now_ts is given). minute = IST minute of the day the bar STARTS."""
    if not isinstance(payload, dict) or not payload.get("timestamp"):
        return []
    ts = payload["timestamp"]
    n = len(ts)

    def col(name):
        v = payload.get(name)
        return v if isinstance(v, list) and len(v) == n else [0.0] * n
    o, h, l, c, v, oi = col("open"), col("high"), col("low"), col("close"), col("volume"), col("open_interest")
    starts = np.array([int(float(t)) for t in ts], dtype=np.int64)
    starts = starts - epoch_shift(starts)
    out = {}
    for i in range(n):
        s = int(starts[i])
        if now_ts is not None and s + bar_seconds > now_ts + 0.001:
            continue
        try:
            row = (float(o[i]), float(h[i]), float(l[i]), float(c[i]), float(v[i] or 0.0), float(oi[i] or 0.0))
        except (TypeError, ValueError):
            continue
        if not all(math.isfinite(x) for x in row[:4]) or row[3] <= 0:
            continue
        dt = ist_from_epoch(s)
        out[s] = (day_int(dt.date()), minute_of(dt)) + row
    return [out[k] for k in sorted(out)]


def fetch_bars(broker, contract, from_day, to_day, now_ts=None, interval=1, oi=False, chunk_days=85):
    """1-minute (or `interval`) bars of a contract from from_day to to_day inclusive, in chunks the API accepts
    (about 90 days a call). Returns (bars, last ApiResult)."""
    bars, res = [], None
    d0 = from_day
    while d0 <= to_day:
        d1 = min(to_day, d0 + timedelta(days=chunk_days))
        r = broker.intraday(contract.security_id, contract.segment, contract.instrument, d0.isoformat(),
                            (d1 + timedelta(days=1)).isoformat(), interval=interval, oi=oi)
        res = r
        if r.ok:
            bars.extend(parse_bars(r.data, now_ts, 60 * int(interval)))
        else:
            dlog.warning("history %s %s..%s: %s", contract.label(), d0, d1, r.short())
        d0 = d1 + timedelta(days=1)
    seen, out = set(), []
    for b in bars:
        if (b[0], b[1]) not in seen:
            seen.add((b[0], b[1]))
            out.append(b)
    out.sort(key=lambda b: (b[0], b[1]))
    return out, res


def parse_rolling(payload, side):
    """One leg ("CE" / "PE") of a /charts/rollingoption answer -> dict of numpy arrays, oldest first: day, minute
    (bar start, IST), open, high, low, close, strike, iv, spot, volume. None when empty."""
    d = payload
    if isinstance(d, dict) and isinstance(d.get("data"), dict):
        d = d["data"]
    leg = d.get("ce" if side == "CE" else "pe") if isinstance(d, dict) else None
    if not isinstance(leg, dict) or not leg.get("timestamp"):
        return None
    n = len(leg["timestamp"])

    def col(name):
        v = leg.get(name)
        if not isinstance(v, list) or len(v) != n:
            return np.full(n, np.nan)
        return pd.to_numeric(pd.Series(v), errors="coerce").to_numpy(dtype=float)
    ts = np.array([int(float(t)) for t in leg["timestamp"]], dtype=np.int64)
    ts = ts - epoch_shift(ts)
    out = {k: col(k) for k in ("open", "high", "low", "close", "strike", "iv", "spot", "volume")}
    c = out["close"]
    ok = np.isfinite(c) & (c > 0) & np.isfinite(out["strike"])
    order = np.argsort(ts[ok], kind="stable")
    res = {"ts": ts[ok][order]}
    for k, v in out.items():
        res[k] = v[ok][order]
    if not len(res["ts"]):
        return None
    dts = [ist_from_epoch(t) for t in res["ts"]]
    res["day"] = np.array([day_int(x.date()) for x in dts], dtype=np.int64)
    res["minute"] = np.array([minute_of(x) for x in dts], dtype=np.int64)
    c = res["close"]
    res["open"] = np.where(np.isfinite(res["open"]) & (res["open"] > 0), res["open"], c)
    res["high"] = np.fmax(np.fmax(res["high"], res["open"]), c)
    res["low"] = np.fmin(np.fmin(res["low"], res["open"]), c)
    return res


def expiry_rank(expiries, day, min_days=1):
    """(expiry, rank) of the option traded on `day`: the nearest expiry at least `min_days` (>= 1) calendar days
    after it, and its rank among the expiries on or after `day` (1 = nearest; the rolling-option expiryCode)."""
    upcoming = sorted(e for e in expiries if e >= day)
    for k, e in enumerate(upcoming):
        if (e - day).days >= max(1, int(min_days)):
            return e, k + 1
    return None, 0


def past_expiries(kind, weekday, first, last, cal, monthday=None):
    """Expiry dates from `first` to `last`: every week's `weekday` (WEEK), the last `weekday` of each month
    (MONTH), or day `monthday` of each month (MONTHDAY, e.g. 17 for MCX crude options), each moved back to the
    previous trading day when it is a holiday."""
    nominal = []
    if kind == "WEEK":
        d = first - timedelta(days=(first.weekday() - weekday) % 7)
        while d <= last + timedelta(days=7):
            nominal.append(d)
            d += timedelta(days=7)
    else:
        y, m = first.year, first.month
        while date(y, m, 1) <= last + timedelta(days=31):
            nxt = date(y + (m == 12), m % 12 + 1, 1)
            if kind == "MONTHDAY":
                nominal.append(date(y, m, int(monthday)))
            else:
                d = nxt - timedelta(days=1)
                nominal.append(d - timedelta(days=(d.weekday() - weekday) % 7))
            y, m = nxt.year, nxt.month
    out = set()
    for d in nominal:
        while not cal.is_trading_day(d):
            d -= timedelta(days=1)
        if first <= d <= last + timedelta(days=40):
            out.add(d)
    return sorted(out)


def expiry_pattern(dates):
    """("WEEK" or "MONTH", weekday) of an underlying's option expiries: WEEK when its nearest ones are at most
    8 days apart; the weekday is the most common one (ties: the later day, as holidays move expiries earlier)."""
    ds = sorted(set(dates))
    gaps = [(b - a).days for a, b in zip(ds[:4], ds[1:4])]
    kind = "WEEK" if any(g <= 8 for g in gaps) else "MONTH"
    count = {}
    for d in ds[:8]:
        count[d.weekday()] = count.get(d.weekday(), 0) + 1
    return kind, (max(count, key=lambda w: (count[w], w)) if count else 1)
