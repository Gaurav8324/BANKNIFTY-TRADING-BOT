"""
data.py - clock, instrument master, historical candles, candle store, option selection.

Nothing here writes to disk: the instrument master is downloaded into memory
(the SDK's fetch_security_list() writes a CSV file, which Dhan Cloud blocks).
"""

import io
import logging
import math
import time
from dataclasses import dataclass
from datetime import date, datetime, time as dtime, timedelta, timezone

import numpy as np
import pandas as pd
import requests

log = logging.getLogger("nbcb.data")

IST = timezone(timedelta(hours=5, minutes=30))
CANDLE_SECONDS = 300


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


def parse_hhmm(s):
    h, m = str(s).split(":")[:2]
    return dtime(int(h), int(m))


def at(d, hhmm):
    return datetime.combine(d, parse_hhmm(hhmm))


# --------------------------------------------------------------------------- #
# trading calendar
# --------------------------------------------------------------------------- #
class Calendar:
    def __init__(self, holidays, session_start="09:15", session_end="15:30"):
        self.holidays = set()
        for h in holidays or []:
            try:
                self.holidays.add(date.fromisoformat(str(h)))
            except ValueError:
                log.warning("Ignoring bad holiday date %r", h)
        self.start = parse_hhmm(session_start)
        self.end = parse_hhmm(session_end)

    def is_trading_day(self, d):
        return d.weekday() < 5 and d not in self.holidays

    def next_trading_day(self, d):
        d = d + timedelta(days=1)
        while not self.is_trading_day(d):
            d += timedelta(days=1)
        return d

    def last_candle_start(self, d):
        return datetime.combine(d, self.end) - timedelta(seconds=CANDLE_SECONDS)

    def next_candle_starts(self, last_start, n):
        """The next n 5-min candle start times inside market hours after `last_start`."""
        out = []
        t = last_start
        while len(out) < n:
            t = t + timedelta(seconds=CANDLE_SECONDS)
            if t.time() < self.start or t > self.last_candle_start(t.date()) or not self.is_trading_day(t.date()):
                d = t.date() if (t.time() < self.start and self.is_trading_day(t.date())) else self.next_trading_day(t.date())
                t = datetime.combine(d, self.start)
            out.append(t)
        return out


# --------------------------------------------------------------------------- #
# instrument master
# --------------------------------------------------------------------------- #
MASTER_COLS = ["EXCH_ID", "SEGMENT", "SECURITY_ID", "INSTRUMENT", "UNDERLYING_SECURITY_ID", "UNDERLYING_SYMBOL",
               "SYMBOL_NAME", "DISPLAY_NAME", "LOT_SIZE", "SM_EXPIRY_DATE", "STRIKE_PRICE", "OPTION_TYPE",
               "TICK_SIZE"]


@dataclass
class Contract:
    security_id: str
    segment: str            # IDX_I / NSE_FNO
    instrument: str         # INDEX / FUTIDX / OPTIDX
    symbol: str
    display: str
    underlying: str
    lot_size: int
    tick_size: float        # rupees
    expiry: object = None   # date or None
    strike: float = 0.0
    option_type: str = ""

    def label(self):
        return self.display or self.symbol


def normalise_tick(raw):
    """Dhan's master gives F&O tick sizes in paise (5.0 = Rs 0.05) and index ticks in rupees."""
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return 0.05
    if v <= 0:
        return 0.05
    return v / 100.0 if v >= 1.0 else v


def download_master(url, underlyings, timeout=90, tries=3):
    """Download the detailed instrument master into memory and keep only the rows we need."""
    last = None
    for i in range(tries):
        try:
            r = requests.get(url, timeout=timeout)
            r.raise_for_status()
            df = pd.read_csv(io.BytesIO(r.content), usecols=lambda c: c in MASTER_COLS, dtype=str,
                             low_memory=False)
            del r
            return filter_master(df, underlyings)
        except (requests.RequestException, ValueError) as e:
            last = e
            log.warning("Instrument master download failed (%d/%d): %s", i + 1, tries, type(e).__name__)
            time.sleep(5 * (i + 1))
    raise IOError("instrument master unavailable: %s" % last)


def filter_master(df, underlyings):
    und = set(underlyings)
    df = df[df["EXCH_ID"] == "NSE"]
    idx = df[(df["SEGMENT"] == "I") & (df["SYMBOL_NAME"].isin(und))]
    drv = df[(df["INSTRUMENT"].isin(["FUTIDX", "OPTIDX"])) & (df["UNDERLYING_SYMBOL"].isin(und))]
    out = pd.concat([idx, drv], ignore_index=True)
    return out.reset_index(drop=True)


class InstrumentMaster:
    def __init__(self, df):
        self.df = df.copy()
        self.df["_expiry"] = pd.to_datetime(self.df["SM_EXPIRY_DATE"].str.slice(0, 10), format="%Y-%m-%d",
                                            errors="coerce").dt.date
        self.df["_strike"] = pd.to_numeric(self.df["STRIKE_PRICE"], errors="coerce")
        self.by_id = {}
        for _, row in self.df.iterrows():
            self.by_id[str(row["SECURITY_ID"])] = row

    def _contract(self, row, underlying):
        seg = "IDX_I" if row["SEGMENT"] == "I" else "NSE_FNO"
        exp = row["_expiry"] if isinstance(row["_expiry"], date) and row["_expiry"].year > 1900 else None
        strike = float(row["_strike"]) if not pd.isna(row["_strike"]) else 0.0
        try:
            lot = int(float(row["LOT_SIZE"]))
        except (TypeError, ValueError):
            lot = 0
        return Contract(security_id=str(row["SECURITY_ID"]), segment=seg, instrument=str(row["INSTRUMENT"]),
                        symbol=str(row["SYMBOL_NAME"]), display=str(row["DISPLAY_NAME"]), underlying=underlying,
                        lot_size=lot, tick_size=normalise_tick(row["TICK_SIZE"]), expiry=exp, strike=strike,
                        option_type=str(row["OPTION_TYPE"]) if row["OPTION_TYPE"] in ("CE", "PE") else "")

    def spot(self, underlying):
        rows = self.df[(self.df["SEGMENT"] == "I") & (self.df["SYMBOL_NAME"] == underlying)]
        if rows.empty:
            raise LookupError("index %s not found in instrument master" % underlying)
        return self._contract(rows.iloc[0], underlying)

    def futures(self, underlying, today, roll_on_expiry_day=True):
        rows = self.df[(self.df["INSTRUMENT"] == "FUTIDX") & (self.df["UNDERLYING_SYMBOL"] == underlying)]
        rows = rows[rows["_expiry"].notna()]
        rows = rows[rows["_expiry"] > today] if roll_on_expiry_day else rows[rows["_expiry"] >= today]
        if rows.empty:
            raise LookupError("no live futures for %s" % underlying)
        return self._contract(rows.sort_values("_expiry").iloc[0], underlying)

    def by_security(self, security_id):
        row = self.by_id.get(str(security_id))
        if row is None:
            return None
        und = row["UNDERLYING_SYMBOL"] if row["SEGMENT"] != "I" else row["SYMBOL_NAME"]
        return self._contract(row, str(und))

    def option(self, underlying, expiry, strike, option_type):
        rows = self.df[(self.df["INSTRUMENT"] == "OPTIDX") & (self.df["UNDERLYING_SYMBOL"] == underlying)
                       & (self.df["_expiry"] == expiry) & (self.df["OPTION_TYPE"] == option_type)
                       & ((self.df["_strike"] - float(strike)).abs() < 1e-6)]
        if rows.empty:
            return None
        return self._contract(rows.iloc[0], underlying)

    def option_expiries(self, underlying):
        """Expiry dates of the underlying's listed options, oldest first."""
        rows = self.df[(self.df["INSTRUMENT"] == "OPTIDX") & (self.df["UNDERLYING_SYMBOL"] == underlying)]
        return sorted({d for d in rows["_expiry"] if pd.notna(d) and d.year > 1900})

    def option_strikes(self, underlying, expiry, option_type):
        """Listed strikes of one expiry and option type, ascending."""
        rows = self.df[(self.df["INSTRUMENT"] == "OPTIDX") & (self.df["UNDERLYING_SYMBOL"] == underlying)
                       & (self.df["_expiry"] == expiry) & (self.df["OPTION_TYPE"] == option_type)]
        return sorted({float(s) for s in rows["_strike"] if pd.notna(s)})


# --------------------------------------------------------------------------- #
# candles
# --------------------------------------------------------------------------- #
CANDLE_COLS = ["open", "high", "low", "close", "volume", "oi"]
_SESSION_LO, _SESSION_HI = 9 * 3600, 15 * 3600 + 30 * 60      # IST seconds of day (pre-open included)
_epoch_note = {"logged": False}


def epoch_shift(starts):
    """0 if the API's timestamps are true UTC epochs, 19800 if they are IST wall-clock epochs.

    Decided from the data itself: real candles fall inside market hours (IST)."""
    a = np.asarray(starts, dtype=np.int64)
    if a.size == 0:
        return 0
    tod_true = (a + 19800) % 86400
    if ((tod_true >= _SESSION_LO) & (tod_true < _SESSION_HI)).mean() >= 0.9:
        return 0
    tod_ist = a % 86400
    if ((tod_ist >= _SESSION_LO) & (tod_ist < _SESSION_HI)).mean() >= 0.9:
        if not _epoch_note["logged"]:
            _epoch_note["logged"] = True
            log.warning("History API timestamps look IST-shifted; correcting by -19800 s")
        return 19800
    return 0


def parse_intraday(payload, now_ts=None, closed_only=True, bar_seconds=CANDLE_SECONDS):
    """Dhan /charts/intraday arrays -> DataFrame indexed by candle start (UTC epoch seconds)."""
    if not isinstance(payload, dict) or not payload.get("timestamp"):
        return pd.DataFrame(columns=CANDLE_COLS)
    n = len(payload["timestamp"])

    def col(name):
        v = payload.get(name)
        if not isinstance(v, list) or len(v) != n:
            return [np.nan] * n
        return v

    df = pd.DataFrame({
        "open": col("open"), "high": col("high"), "low": col("low"), "close": col("close"),
        "volume": col("volume"), "oi": col("open_interest"),
    }, index=pd.Index([int(float(t)) for t in payload["timestamp"]], name="start"))
    shift = epoch_shift(df.index.to_numpy())
    if shift:
        df.index = df.index - shift
    df = df.apply(pd.to_numeric, errors="coerce")
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df = df.dropna(subset=["open", "high", "low", "close"])
    if closed_only and now_ts is not None:
        df = df[df.index + bar_seconds <= now_ts + 0.001]
    return df


class CandleStore:
    """Closed candles (5-min; 1-min for VPIN) of one instrument, keyed by candle start epoch."""

    def __init__(self, name, max_rows=3000):
        self.name = name
        self.max_rows = max_rows
        self.df = pd.DataFrame(columns=CANDLE_COLS + ["src"])

    def __len__(self):
        return len(self.df)

    def merge_api(self, api_df, overwrite_ticks=True):
        """Insert official candles; they replace tick-built ones for the same start."""
        if api_df is None or api_df.empty:
            return 0
        api = api_df[CANDLE_COLS].copy()
        api["src"] = "api"
        if self.df.empty:
            self.df = api
        else:
            keep = self.df.loc[~self.df.index.isin(api.index)] if overwrite_ticks else self.df
            if not overwrite_ticks:
                api = api.loc[~api.index.isin(self.df.index)]
            # live OI snapshots are kept when the API row has no OI
            if overwrite_ticks:
                common = self.df.index.intersection(api.index)
                for s in common:
                    if (pd.isna(api.at[s, "oi"]) or api.at[s, "oi"] <= 0) and not pd.isna(self.df.at[s, "oi"]):
                        api.at[s, "oi"] = self.df.at[s, "oi"]
            self.df = pd.concat([keep, api]).sort_index()
        self._trim()
        return len(api)

    def upsert(self, start, o, h, l, c, v, oi, src="tick"):
        row = {"open": float(o), "high": float(h), "low": float(l), "close": float(c),
               "volume": float(v), "oi": float(oi) if oi is not None else np.nan, "src": src}
        if start in self.df.index and self.df.at[start, "src"] == "api" and src != "api":
            if not pd.isna(row["oi"]) and (pd.isna(self.df.at[start, "oi"]) or self.df.at[start, "oi"] <= 0):
                self.df.at[start, "oi"] = row["oi"]
            return
        self.df.loc[int(start)] = row
        self.df = self.df.sort_index()
        self._trim()

    def _trim(self):
        if len(self.df) > self.max_rows:
            self.df = self.df.iloc[-self.max_rows:]

    def last_start(self):
        return int(self.df.index[-1]) if len(self.df) else None

    def has(self, start):
        return int(start) in self.df.index

    def tail(self, n):
        return self.df.iloc[-n:]

    def closes(self):
        return self.df["close"].to_numpy(dtype=float)

    def ois(self):
        return self.df["oi"].to_numpy(dtype=float)

    def ohlcv_for_kronos(self, n):
        t = self.df.iloc[-n:]
        x = t[["open", "high", "low", "close", "volume"]].astype(float).reset_index(drop=True)
        ts = pd.Series([ist_from_epoch(s) for s in t.index])
        return x, ts

    def today_rows(self, day):
        lo = epoch_from_ist(datetime.combine(day, dtime(0, 0)))
        return self.df[(self.df.index >= lo) & (self.df.index < lo + 86400)]


def session_vwap(store, day):
    """Fallback VWAP from today's candles (typical price x volume)."""
    t = store.today_rows(day)
    if t.empty:
        return float("nan")
    v = t["volume"].to_numpy(dtype=float)
    if np.nansum(v) <= 0:
        return float("nan")
    tp = (t["high"] + t["low"] + t["close"]).to_numpy(dtype=float) / 3.0
    return float(np.nansum(tp * v) / np.nansum(v))


def fetch_history(broker, contract, instrument, days_back, today, now_ts, oi, interval=5):
    """Closed candles for the last `days_back` calendar days up to now (toDate is exclusive)."""
    frm = (today - timedelta(days=int(days_back))).isoformat()
    to = (today + timedelta(days=1)).isoformat()
    r = broker.intraday(contract.security_id, contract.segment, instrument, frm, to, interval=interval, oi=oi)
    if not r.ok:
        return None, r
    return parse_intraday(r.data, now_ts=now_ts, closed_only=True, bar_seconds=60 * int(interval)), r


def bars_dict(df, strike=0.0):
    """Candles (parse_intraday) as the dict of arrays the option replay uses: ts, open, high, low, close, strike."""
    if df is None or not len(df):
        return None
    out = {"ts": df.index.to_numpy(dtype=np.int64)}
    for k in ("open", "high", "low", "close"):
        out[k] = df[k].to_numpy(dtype=float)
    out["strike"] = np.full(len(df), float(strike))
    return out


def parse_rolling(payload, side):
    """One leg ("CE" / "PE") of a /charts/rollingoption (expired options) answer -> dict of numpy arrays, oldest
    first: ts (bar start, UTC epoch seconds), open, high, low, close, strike, iv, spot. None when empty."""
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
    out = {k: col(k) for k in ("open", "high", "low", "close", "strike", "iv", "spot")}
    c = out["close"]
    ok = np.isfinite(c) & (c > 0) & np.isfinite(out["strike"])
    order = np.argsort(ts[ok], kind="stable")
    res = {"ts": ts[ok][order]}
    for k, v in out.items():
        res[k] = v[ok][order]
    c = res["close"]
    res["open"] = np.where(np.isfinite(res["open"]) & (res["open"] > 0), res["open"], c)
    res["high"] = np.fmax(np.fmax(res["high"], res["open"]), c)
    res["low"] = np.fmin(np.fmin(res["low"], res["open"]), c)
    return res if len(res["ts"]) else None


# --------------------------------------------------------------------------- #
# option selection
# --------------------------------------------------------------------------- #
def choose_expiry(expiries, today, min_days=1):
    """Nearest expiry at least `min_days` (>= 1) calendar days away: on an expiry's own day, the next one."""
    ds = []
    for e in expiries or []:
        try:
            ds.append(date.fromisoformat(str(e)[:10]))
        except ValueError:
            continue
    for d in sorted(ds):
        if (d - today).days >= max(1, int(min_days)):
            return d
    return None


def expiry_for(expiries, day, min_days=1):
    """(expiry, rank) of the option bought on `day`: the nearest expiry at least `min_days` (>= 1) calendar days
    after it, and its rank among the expiries on or after `day` (1 = the nearest; the expired-options data's
    expiryCode). (None, 0) if there is none."""
    upcoming = sorted(e for e in expiries if e >= day)
    for k, e in enumerate(upcoming):
        if (e - day).days >= max(1, int(min_days)):
            return e, k + 1
    return None, 0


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


def past_expiries(kind, weekday, first, last, cal):
    """Expiry dates from `first` to `last`: every week's `weekday` (WEEK) or the last `weekday` of each month
    (MONTH), moved back to the previous trading day when that day is a holiday."""
    nominal = []
    if kind == "WEEK":
        d = first - timedelta(days=(first.weekday() - weekday) % 7)
        while d <= last + timedelta(days=7):
            nominal.append(d)
            d += timedelta(days=7)
    else:
        y, m = first.year, first.month
        while date(y, m, 1) <= last:
            nxt = date(y + (m == 12), m % 12 + 1, 1)
            d = nxt - timedelta(days=1)
            nominal.append(d - timedelta(days=(d.weekday() - weekday) % 7))
            y, m = nxt.year, nxt.month
    out = set()
    for d in nominal:
        while not cal.is_trading_day(d):
            d -= timedelta(days=1)
        if first <= d <= last:
            out.add(d)
    return sorted(out)


def replay_expiries(listed, first, cal):
    """(flag, expiries from `first` on) for replayed days: past expiries from the pattern of the listed ones
    (expiry_pattern, past_expiries) before the first listed expiry, then the listed ones themselves."""
    listed = sorted(set(listed))
    if not listed:
        return "WEEK", []
    kind, wd = expiry_pattern(listed)
    return kind, [d for d in past_expiries(kind, wd, first, listed[0], cal) if d < listed[0]] + listed


def strike_step(strikes):
    """The usual gap between listed strikes (the most common one; ties: the smaller)."""
    s = sorted(set(float(x) for x in strikes))
    count = {}
    for a, b in zip(s, s[1:]):
        g = round(b - a, 2)
        if g > 0:
            count[g] = count.get(g, 0) + 1
    return float(max(count, key=lambda g: (count[g], -g))) if count else 0.0


def pick_strike(chain, side, offset=0):
    """From an option-chain payload: (spot, strike, leg dict) of the ATM strike (closest to spot; ties: the
    lower) moved `offset` strikes in the money (CE: lower strikes, PE: higher). None if there is no such strike."""
    if not isinstance(chain, dict):
        return None
    spot = float(chain.get("last_price") or 0)
    oc = chain.get("oc") or {}
    if spot <= 0 or not oc:
        return None
    rows = []
    for k, v in oc.items():
        try:
            rows.append((float(k), v))
        except (TypeError, ValueError):
            continue
    if not rows:
        return None
    rows.sort(key=lambda r: r[0])
    i = min(range(len(rows)), key=lambda n: (abs(rows[n][0] - spot), rows[n][0]))
    i += -int(offset) if side == "CE" else int(offset)
    if not 0 <= i < len(rows):
        return None
    strike, v = rows[i]
    return spot, strike, (v or {}).get("ce" if side == "CE" else "pe") or {}


def pick_atm(chain):
    """From an option-chain payload: (spot, strike, ce_dict, pe_dict) with strike closest to spot."""
    if not isinstance(chain, dict):
        return None
    spot = float(chain.get("last_price") or 0)
    oc = chain.get("oc") or {}
    if spot <= 0 or not oc:
        return None
    best = None
    for k, v in oc.items():
        try:
            s = float(k)
        except (TypeError, ValueError):
            continue
        d = abs(s - spot)
        if best is None or d < best[0] - 1e-9 or (abs(d - best[0]) <= 1e-9 and s < best[1]):
            best = (d, s, v)
    if best is None:
        return None
    _, strike, v = best
    return spot, strike, (v or {}).get("ce") or {}, (v or {}).get("pe") or {}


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
