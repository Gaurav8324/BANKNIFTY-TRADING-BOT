"""
End-to-end sessions against FakeDhan (no network): warm-up from history, a
5-minute candle built from binary feed packets, S1-S3 + (stubbed) Kronos,
option-chain ATM selection, entry, exchange stop, breakeven, trailing, exits,
loss cap, kill switch, tie-break and restart rebuild.
"""

from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest

import data as D
import feed as F
import main
from broker import Broker
from conftest import FIXTURES
from fake_dhan import FakeDhan, make_history, make_minute_history
from risk import ChargeModel
from kronos_gate import GateResult
from orders import OrderManager
from test_feed import FakeClock, full, ticker

TODAY = date(2026, 12, 7)
FAST = dict(QUOTE_MIN_INTERVAL_SECONDS=0.001, OPTION_CHAIN_MIN_INTERVAL_SECONDS=0.001, DATA_RATE_PER_SEC=10000,
            ORDER_RATE_PER_SEC=10000, NON_TRADING_RATE_PER_SEC=10000, USE_20_LEVEL_DEPTH=False)
SPOT = {"NIFTY": 26000.0, "BANKNIFTY": 59000.0}
FUT = {"NIFTY": 26100.0, "BANKNIFTY": 59100.0}
STEP = {"NIFTY": 50.0, "BANKNIFTY": 100.0}


def at(hhmmss):
    return D.epoch_from_ist(datetime.fromisoformat("2026-12-07T" + hhmmss))


class StubGate:
    """Kronos stand-in: per-underlying (agree, median %) results."""

    def __init__(self, results=None):
        self.results = results or {}
        self.ready, self.error, self.calls = True, "", []

    def evaluate(self, store, direction):
        name = store.name.split("-")[0]
        self.calls.append((name, direction))
        agree, med = self.results.get(name, (8, 0.2))
        passed = agree >= 7 and med >= 0.10
        return GateResult(True, passed, agree, 10, agree if direction > 0 else 10 - agree,
                          10 - agree if direction > 0 else agree, med * direction, 0.3,
                          "PASS" if passed else "only %d/10 paths agree" % agree)

    def evaluate_either(self, store):
        name = store.name.split("-")[0]
        self.calls.append((name, 0))
        agree, med = self.results.get(name, (8, 0.2))
        passed = agree >= 7 and abs(med) >= 0.10
        d = (1 if med > 0 else -1) if passed else 0
        up, down = (agree, 10 - agree) if med > 0 else (10 - agree, agree)
        return d, GateResult(True, passed, agree, 10, up, down, med, 0.3, "PASS" if passed else "no direction")

    def shutdown(self):
        pass


class Harness:
    def __init__(self, dry=False, trading="true", gate=None, pre_orders=None, pre_net=None, tweak=None,
                 history_oi=True, minutes=None, **over):
        cfg = main.build_config(dict(FAST, CLIENT_ID="1000000001", ACCESS_TOKEN="test-token", DRY_RUN=dry,
                                     TRADING_ENABLED_VAR=trading, **over))
        self.cfg = cfg
        self.clock = FakeClock(at("09:58:00"))
        s = main.Strategy(cfg)
        s.clock, s.today = self.clock, TODAY
        s.live = F.LiveState(cfg, self.clock)
        df = pd.read_csv(FIXTURES / "master_subset.csv", dtype=str)
        s.master = m = D.InstrumentMaster(D.filter_master(df, cfg.UNDERLYINGS))
        end = datetime(2026, 12, 7, 9, 55)
        hist, chains = {}, {}
        for name in cfg.UNDERLYINGS:
            spot, fut = m.spot(name), m.futures(name, TODAY)
            sp, fp, step = SPOT[name], FUT[name], STEP[name]
            dip = 0.0004
            hist[spot.security_id] = make_history(
                s.cal, end, 450, lambda i, n, sp=sp: sp if i < n - 3 else sp * (1 - dip * (i - n + 4)), lambda i, n: 0)
            hist[fut.security_id] = make_history(
                s.cal, end, 450, lambda i, n, fp=fp: fp if i < n - 3 else fp * (1 - dip * (i - n + 4)),
                lambda i, n: 1e7 if i < n - 3 else 1e7 - 1e4 * (i - n + 4))
            oc = {}
            for k in (sp - step, sp, sp + step):
                ce = m.option(name, self.expiry(name), k, "CE")
                pe = m.option(name, self.expiry(name), k, "PE")
                oc["%.6f" % k] = {"ce": {"security_id": int(ce.security_id) if ce else 0},
                                  "pe": {"security_id": int(pe.security_id) if pe else 0}}
            chains[spot.security_id] = {"last_price": sp + 7.0, "oc": oc}
        if tweak is not None:
            tweak(hist, m)
        hist1 = {m.futures(name, TODAY).security_id: make_minute_history(s.cal, TODAY, **kw)
                 for name, kw in (minutes or {}).items()}           # 1-minute futures bars (VPIN)
        self.dhan = FakeDhan(self.clock, TODAY, history=hist, chains=chains,
                             expiries={"13": ["2026-12-08", "2026-12-15"], "25": ["2026-12-29", "2027-01-25"]},
                             history_oi=history_oi, history1=hist1)
        self.dhan.hist_until = at("10:00:00")
        for o in pre_orders or []:
            self.dhan.orders[o["orderId"]] = o
        for sid, (q, avg) in (pre_net or {}).items():
            self.dhan.net[sid] = (q, avg)
        s.broker = Broker(self.dhan, cfg)
        s.u = {n: main.UState(n, m.spot(n), m.futures(n, TODAY), D.CandleStore(n + "-spot"),
                              D.CandleStore(n + "-fut")) for n in cfg.UNDERLYINGS}
        s.gate = gate or StubGate()
        s.om = OrderManager(s.broker, cfg, self.clock, s.live, s.dry, cfg.TAG_PREFIX)
        s.warmup()
        s.load_expiries()
        for us in s.u.values():
            s.live.register(us.fut.security_id, "NSE_FNO", flow=True)
            s.live.register(us.spot.security_id, "IDX_I", flow=False)
        s.live.on_connected(True)
        self.s = s
        self.vol = {}
        self.opt_vol = 0
        self.set_option = {}

    @staticmethod
    def expiry(name):
        return date(2026, 12, 8) if name == "NIFTY" else date(2026, 12, 29)

    def start(self):
        s = self.s
        if not s.dry:
            s.rebuild_state()
        s.check_kill_switches(at_start=True)

    # ---------------------------------------------------------------- feed
    def candle(self, start, moves, atp=None):
        """Feed one 5-min candle. moves: {underlying: +1 bullish flow / -1 bearish / 0 flat}; atp: {underlying:
        the futures' average traded price (VWAP) to send instead of the default}."""
        s = self.s
        atps = dict(atp or {})
        for i in range(298):
            t = start + 0.5 + i
            self.clock.t = t
            pk = b""
            for name, d in moves.items():
                us = s.u[name]
                frac = i / 297.0
                sp = SPOT[name] * (1 + 0.0004 * d * (0.25 + frac)) if d else SPOT[name] * (1 - 0.0012)
                pk += ticker(int(us.spot.security_id), sp, int(t))
                fp = FUT[name] * (1 + 0.0004 * d * (0.25 + frac)) if d else FUT[name] * (1 - 0.0012)
                side = d if (d and i % 4) else -d if d else (1 if i % 2 else -1)
                trade = fp + 0.1 * side
                self.vol[name] = self.vol.get(name, 1_000_000) + 650
                heavy, light = 300, 200
                bids = [(trade - 0.1 * (k + 1), heavy if d >= 0 else light) for k in range(5)]
                asks = [(trade + 0.1 * (k + 1), light if d >= 0 else heavy) for k in range(5)]
                atp = atps.get(name, FUT[name] * (1 - 0.0002 * d))
                oi = int(1e7 + 50_000) if d else int(1e7 - 40_000)      # buildup: OI rises either way
                pk += full(int(us.fut.security_id), trade, int(t), self.vol[name], atp=atp, oi=oi, bids=bids,
                           asks=asks)
            s.live.on_market_packets(F.parse_market_feed(pk), recv=t)
            s.live.sample_depth(t)

    def option_market(self, ltp, bid=None, ask=None, push=True):
        pos = self.s.position
        sid = int(pos.contract.security_id) if pos else int(self.last_option_sid())
        bid = ltp - 0.05 if bid is None else bid
        ask = ltp + 0.05 if ask is None else ask
        self.dhan.set_market(sid, ltp, bid, ask)
        if push:
            self.opt_vol += 650
            pk = full(sid, ltp, int(self.clock.t), self.opt_vol, bids=[(bid - 0.05 * k, 650) for k in range(5)],
                      asks=[(ask + 0.05 * k, 650) for k in range(5)])
            self.s.live.on_market_packets(F.parse_market_feed(pk), recv=self.clock.t)

    def fut_tick(self, name, price):
        """One futures trade at `price` now (the scalp exits watch the futures LTP)."""
        us = self.s.u[name]
        self.vol[name] = self.vol.get(name, 1_000_000) + 650
        pk = full(int(us.fut.security_id), price, int(self.clock.t), self.vol[name], atp=FUT[name], oi=int(1e7))
        self.s.live.on_market_packets(F.parse_market_feed(pk), recv=self.clock.t)

    def last_option_sid(self):
        return [o for o in self.dhan.orders.values()][-1]["securityId"]

    def manage(self, seconds=2.5):
        self.clock.t += seconds
        if self.s.position is not None:
            self.s.manage_position(self.clock.ts(), self.clock.now())

    def evaluate(self, boundary):
        self.clock.t = boundary + 1.5
        self.s.on_candle(int(boundary))

    def orders(self, side=None, otype=None):
        return [o for o in self.dhan.orders.values() if (side is None or o["transactionType"] == side)
                and (otype is None or o["orderType"] == otype)]


def prime_option_book(h, name="NIFTY", ltp=100.0):
    m = h.s.master
    for side in ("CE", "PE"):
        c = m.option(name, Harness.expiry(name), SPOT[name], side)
        h.dhan.set_market(int(c.security_id), ltp, ltp - 0.05, ltp)


# ------------------------------------------------------------------- tests
def test_full_live_trade_breakeven_trail_and_stop(caplog):
    caplog.set_level("INFO")
    h = Harness()
    h.start()
    prime_option_book(h)
    h.candle(at("10:00:00"), {"NIFTY": +1, "BANKNIFTY": 0})
    h.evaluate(at("10:05:00"))
    s = h.s
    assert s.position is not None, caplog.text
    pos = s.position
    assert pos.side == "CE" and pos.underlying == "NIFTY" and pos.qty == 65
    assert pos.contract.strike == 26000 and pos.contract.expiry == date(2026, 12, 8)
    buy = h.orders("BUY")[0]
    assert buy["orderType"] == "LIMIT" and buy["price"] == 100.0 and buy["correlationId"].startswith("NBCB1-E1-")
    sl = h.orders("SELL", "STOP_LOSS")[0]
    assert sl["triggerPrice"] == 75.0 and sl["price"] == 71.25 and sl["orderStatus"] == "PENDING"
    assert s.gate.calls == [("NIFTY", 1)]
    assert "CANDLE 10:05 NIFTY" in caplog.text and "DECISION=ENTER CE" in caplog.text

    h.option_market(121.0)                       # +21%: stop to breakeven
    h.manage()
    assert pos.sl_trigger == 100.0 and pos.be_done
    assert h.dhan.orders[sl["orderId"]]["triggerPrice"] == 100.0
    h.option_market(140.0)                       # +40%: trail 15% below the high
    h.manage()
    assert pos.sl_trigger == 119.0
    h.option_market(140.5)                       # +0.5 on the high: below the 1% step, no modify
    h.manage()
    assert pos.sl_trigger == 119.0
    h.option_market(118.0, bid=117.95)           # falls through the stop: exchange fills it
    h.manage()
    assert s.position is None
    t = s.risk.trades[0]
    assert t.exit_price == pytest.approx(117.95) and t.gross == pytest.approx((117.95 - 100.0) * 65)
    assert t.charges > 0 and s.risk.entries == 1 and "stop-loss hit" in t.exit_reason
    # one full candle of cooldown after the exit (exit at ~10:05:14 -> 10:10 boundary blocked)
    assert "cooldown" in s.risk.entry_block_reason(at("10:10:00"), "10:10", 0)
    s.eod_summary()
    assert "EOD SUMMARY" in caplog.text and "Signals NIFTY" in caplog.text


def test_history_without_oi_waits_for_live_oi_then_trades(caplog):
    caplog.set_level("INFO")
    h = Harness(history_oi=False)                 # the history API returns candles but no open interest
    assert "OI from history API: NO -> live snapshots" in caplog.text
    h.start()
    prime_option_book(h)
    t = at("10:00:00")
    for _ in range(12):                           # live OI accumulates from the feed; S1 keeps waiting
        h.candle(t, {"NIFTY": 0, "BANKNIFTY": 0})
        h.evaluate(t + 300)
        t += 300
    assert h.s.position is None and "(12/13 with OI)" in caplog.text
    h.candle(t, {"NIFTY": +1, "BANKNIFTY": 0})    # 13th live candle: OI crosses its EMA with price up
    h.evaluate(t + 300)
    assert h.s.position is not None and h.s.position.side == "CE", caplog.text[-3000:]
    assert "S1=+1(long buildup)" in caplog.text


def test_signal_exit_converts_stop_to_limit():
    h = Harness()
    h.start()
    prime_option_book(h)
    h.candle(at("10:00:00"), {"NIFTY": +1, "BANKNIFTY": 0})
    h.evaluate(at("10:05:00"))
    pos = h.s.position
    assert pos is not None
    h.option_market(104.0)
    h.manage()
    h.candle(at("10:05:00"), {"NIFTY": 0, "BANKNIFTY": 0})      # index closes back below EMA9
    h.option_market(96.0, bid=95.95)
    h.evaluate(at("10:10:00"))
    assert h.s.position is None
    t = h.s.risk.trades[0]
    assert "signal exit" in t.exit_reason and t.exit_price == pytest.approx(95.95)
    sl = h.orders("SELL")[0]
    assert sl["orderType"] == "LIMIT" and sl["orderStatus"] == "TRADED"        # same order, converted
    assert not [o for o in h.dhan.orders.values() if o["orderStatus"] in ("PENDING", "TRIGGERED")]


def test_triggered_stop_limit_that_does_not_fill_is_chased():
    h = Harness()
    h.start()
    prime_option_book(h)
    h.candle(at("10:00:00"), {"NIFTY": +1, "BANKNIFTY": 0})
    h.evaluate(at("10:05:00"))
    pos = h.s.position
    h.option_market(73.0, bid=71.0, ask=73.1)       # through trigger 75, bid below the 71.25 limit
    sl = h.orders("SELL", "STOP_LOSS")[0]
    assert h.dhan.orders[sl["orderId"]]["orderStatus"] == "TRIGGERED"
    h.manage(1.0)
    assert h.s.position is pos and pos.triggered_ts
    h.manage(3.5)                                    # grace period over -> chase the bid
    assert h.s.position is None
    assert h.s.risk.trades[0].exit_price == pytest.approx(71.0) and not h.s.risk.halted
    assert h.dhan.net[pos.contract.security_id][0] == 0


def test_daily_loss_cap_exits_and_halts():
    h = Harness()
    h.start()
    h.s.risk.realized_gross = -1000.0                # earlier loss today
    prime_option_book(h)
    h.candle(at("10:00:00"), {"NIFTY": +1, "BANKNIFTY": 0})
    h.evaluate(at("10:05:00"))
    pos = h.s.position
    assert pos is not None and pos.sl_trigger > 75.0          # stop tightened to the remaining budget
    # market drops below the stop but the stop order does not fire (no set_market trigger)
    sid = pos.contract.security_id
    h.dhan.book[sid] = (84.0, 83.95, 84.05, 0)
    pk = full(int(sid), 84.0, int(h.clock.t), 999999, bids=[(83.95, 650)] * 5, asks=[(84.05, 650)] * 5)
    h.s.live.on_market_packets(F.parse_market_feed(pk), recv=h.clock.t + 2.5)
    h.manage()
    assert h.s.position is None and h.s.risk.halted and "loss cap" in h.s.risk.halt_reason
    assert h.s.risk.realized_net() < -1900


def test_skip_when_budget_makes_stop_tighter_than_10_percent(caplog):
    caplog.set_level("INFO")
    h = Harness()
    h.start()
    h.s.risk.realized_gross = -1500.0
    prime_option_book(h)
    h.candle(at("10:00:00"), {"NIFTY": +1, "BANKNIFTY": 0})
    h.evaluate(at("10:05:00"))
    assert h.s.position is None and not h.orders("BUY")
    assert "tighter than 10%" in caplog.text


def test_kill_switch_false_blocks_entries(caplog):
    caplog.set_level("INFO")
    h = Harness(trading="false")
    h.start()
    prime_option_book(h)
    h.candle(at("10:00:00"), {"NIFTY": +1, "BANKNIFTY": 0})
    h.evaluate(at("10:05:00"))
    assert h.s.position is None and not h.orders()
    assert "kill switch: TRADING_ENABLED=false" in caplog.text
    assert h.s.gate.calls == []                      # Kronos is not even run


def test_dhan_account_kill_switch_blocks_entries(caplog):
    caplog.set_level("INFO")
    h = Harness()
    h.dhan.kill_switch = "ACTIVATE"
    h.start()
    prime_option_book(h)
    h.candle(at("10:00:00"), {"NIFTY": +1, "BANKNIFTY": 0})
    h.evaluate(at("10:05:00"))
    assert h.s.position is None and "Dhan account kill switch" in caplog.text


def test_kronos_rejection_means_no_trade(caplog):
    caplog.set_level("INFO")
    h = Harness(gate=StubGate({"NIFTY": (6, 0.2)}))
    h.start()
    prime_option_book(h)
    h.candle(at("10:00:00"), {"NIFTY": +1, "BANKNIFTY": 0})
    h.evaluate(at("10:05:00"))
    assert h.s.position is None and "Kronos: only 6/10" in caplog.text


@pytest.mark.parametrize("results,winner", [({"NIFTY": (8, 0.2), "BANKNIFTY": (8, 0.3)}, "NIFTY"),
                                            ({"NIFTY": (7, 0.2), "BANKNIFTY": (9, 0.3)}, "BANKNIFTY")])
def test_both_indices_signal_tie_break(results, winner, caplog):
    caplog.set_level("INFO")
    h = Harness(gate=StubGate(results))
    h.start()
    prime_option_book(h, "NIFTY")
    prime_option_book(h, "BANKNIFTY", ltp=300.0)
    h.candle(at("10:00:00"), {"NIFTY": +1, "BANKNIFTY": +1})
    h.evaluate(at("10:05:00"))
    assert h.s.position is not None and h.s.position.underlying == winner, caplog.text
    assert len(h.orders("BUY")) == 1 and "other index won" in caplog.text


def test_bearish_buys_put():
    def rally(hist, m):              # index and futures rallied into the candle (mirror of the dip)
        for sid in (m.spot("NIFTY").security_id, m.futures("NIFTY", TODAY).security_id):
            hist[sid]["close"][-3:] = hist[sid]["close"][-3:] * 1.0016

    h = Harness(tweak=rally)
    h.start()
    prime_option_book(h)
    h.candle(at("10:00:00"), {"NIFTY": -1, "BANKNIFTY": 0})
    h.evaluate(at("10:05:00"))
    assert h.s.position is not None and h.s.position.side == "PE"


def test_dry_run_never_calls_order_endpoints(caplog):
    caplog.set_level("INFO")
    h = Harness(dry=True)
    h.start()
    prime_option_book(h)
    h.candle(at("10:00:00"), {"NIFTY": +1, "BANKNIFTY": 0})
    h.evaluate(at("10:05:00"))
    pos = h.s.position
    assert pos is not None and pos.entry_order_id.startswith("DRY-")
    h.option_market(130.0)
    h.manage()
    assert pos.sl_trigger == 100.0               # breakeven (+30% is not "above" +30%)
    h.option_market(60.0)
    h.manage()
    h.manage(3.5)
    assert h.s.position is None and h.s.risk.trades
    names = {c[0] for c in h.dhan.calls}
    assert not names & {"place_order", "modify_order", "cancel_order"}
    assert "[DRY_RUN] SIMULATED FILL" in caplog.text


def test_square_off_at_1515():
    h = Harness()
    h.start()
    prime_option_book(h)
    h.candle(at("10:00:00"), {"NIFTY": +1, "BANKNIFTY": 0})
    h.evaluate(at("10:05:00"))
    assert h.s.position is not None
    h.clock.t = at("15:15:00")
    h.option_market(101.0)
    h.manage(0.5)
    assert h.s.position is None and "EOD square-off" in h.s.risk.trades[0].exit_reason


def test_restart_rebuilds_and_adopts_open_position(caplog):
    caplog.set_level("INFO")
    sid = "42762"
    pre = [
        {"orderId": "9001", "correlationId": "NBCB1-E1-100506-1", "securityId": sid, "transactionType": "BUY",
         "orderType": "LIMIT", "productType": "INTRADAY", "quantity": 65, "price": 100.0, "triggerPrice": 0.0,
         "orderStatus": "TRADED", "filledQty": 65, "averageTradedPrice": 100.0,
         "createTime": "2026-12-07 10:05:06", "updateTime": "2026-12-07 10:05:06",
         "exchangeTime": "2026-12-07 10:05:06", "exchangeSegment": "NSE_FNO", "omsErrorDescription": ""},
        {"orderId": "9002", "correlationId": "NBCB1-S1-100507-2", "securityId": sid, "transactionType": "SELL",
         "orderType": "STOP_LOSS", "productType": "INTRADAY", "quantity": 65, "price": 95.0, "triggerPrice": 100.0,
         "orderStatus": "PENDING", "filledQty": 0, "averageTradedPrice": 0.0,
         "createTime": "2026-12-07 10:05:07", "updateTime": "2026-12-07 10:20:00",
         "exchangeTime": "2026-12-07 10:05:07", "exchangeSegment": "NSE_FNO", "omsErrorDescription": ""},
    ]
    h = Harness(pre_orders=pre, pre_net={sid: (65, 100.0)})
    h.dhan.set_market(int(sid), 125.0, 124.95, 125.05)
    h.start()
    pos = h.s.position
    assert pos is not None and pos.adopted and pos.sl_order_id == "9002" and pos.sl_trigger == 100.0
    assert pos.be_done and h.s.risk.entries == 1 and pos.qty == 65
    assert "REBUILD: entries today=1" in caplog.text
    assert not h.orders("SELL", "STOP_LOSS")[1:]                 # no duplicate stop placed


def test_restart_with_unprotected_position_places_stop():
    sid = "42762"
    pre = [{"orderId": "9001", "correlationId": "NBCB1-E1-100506-1", "securityId": sid, "transactionType": "BUY",
            "orderType": "LIMIT", "productType": "INTRADAY", "quantity": 65, "price": 100.0, "triggerPrice": 0.0,
            "orderStatus": "TRADED", "filledQty": 65, "averageTradedPrice": 100.0,
            "createTime": "2026-12-07 10:05:06", "updateTime": "2026-12-07 10:05:06",
            "exchangeTime": "2026-12-07 10:05:06", "exchangeSegment": "NSE_FNO", "omsErrorDescription": ""}]
    h = Harness(pre_orders=pre, pre_net={sid: (65, 100.0)})
    h.dhan.set_market(int(sid), 98.0, 97.95, 98.05)
    h.start()
    pos = h.s.position
    stops = h.orders("SELL", "STOP_LOSS")
    assert pos is not None and len(stops) == 1 and stops[0]["triggerPrice"] == pos.sl_trigger == 75.0


def test_entry_skipped_on_wide_spread_and_existing_position(caplog):
    caplog.set_level("INFO")
    h = Harness()
    h.start()
    prime_option_book(h)
    c = h.s.master.option("NIFTY", date(2026, 12, 8), 26000, "CE")
    h.dhan.set_market(int(c.security_id), 100.0, 98.0, 100.0)       # 2% spread
    h.candle(at("10:00:00"), {"NIFTY": +1, "BANKNIFTY": 0})
    h.evaluate(at("10:05:00"))
    assert h.s.position is None and "spread 2.00%" in caplog.text

    h2 = Harness()
    h2.start()
    prime_option_book(h2)
    h2.dhan.net[c.security_id] = (65, 90.0)                           # manual position in the same contract
    h2.candle(at("10:00:00"), {"NIFTY": +1, "BANKNIFTY": 0})
    h2.evaluate(at("10:05:00"))
    assert h2.s.position is None and "existing position" in caplog.text


def test_no_entries_outside_window_and_partial_first_candle(caplog):
    caplog.set_level("INFO")
    h = Harness()
    h.start()
    prime_option_book(h)
    h.candle(at("10:00:00"), {"NIFTY": +1, "BANKNIFTY": 0})
    h.s.risk.entries = 2                                              # daily limit already used
    h.evaluate(at("10:05:00"))
    assert h.s.position is None and "max entries per day" in caplog.text


def test_super_order_mode_entry_trail_and_exit():
    h = Harness(STOP_MODE="SUPER_ORDER")
    h.start()
    prime_option_book(h)
    h.candle(at("10:00:00"), {"NIFTY": +1, "BANKNIFTY": 0})
    h.evaluate(at("10:05:00"))
    pos = h.s.position
    assert pos is not None and pos.mode == "SUPER_ORDER"
    so = h.dhan.orders[pos.entry_order_id]
    legs = {l["legName"]: l for l in so["legDetails"]}
    assert legs["STOP_LOSS_LEG"]["triggerPrice"] == 75.0 and legs["TARGET_LEG"]["price"] == 400.0
    assert not h.orders("SELL")                                   # no separate stop order
    h.option_market(121.0)
    h.manage()
    assert pos.sl_trigger == 100.0 and legs["STOP_LOSS_LEG"]["triggerPrice"] == 100.0
    h.candle(at("10:05:00"), {"NIFTY": 0, "BANKNIFTY": 0})        # signal exit
    h.option_market(110.0, bid=109.95)
    h.evaluate(at("10:10:00"))
    assert h.s.position is None and h.dhan.net[pos.contract.security_id][0] == 0
    assert legs["TARGET_LEG"]["orderStatus"] == "TRADED"
    assert h.s.risk.trades[0].exit_price == pytest.approx(109.95)


def test_super_order_stop_leg_fills():
    h = Harness(STOP_MODE="SUPER_ORDER")
    h.start()
    prime_option_book(h)
    h.candle(at("10:00:00"), {"NIFTY": +1, "BANKNIFTY": 0})
    h.evaluate(at("10:05:00"))
    pos = h.s.position
    h.option_market(74.0, bid=73.9)
    h.manage()
    assert h.s.position is None and "stop-loss hit" in h.s.risk.trades[0].exit_reason


# ------------------------------------------------------------ strategy variants
def test_variant_ema_oi_only_ignores_order_flow_and_kronos(caplog):
    caplog.set_level("INFO")
    gate = StubGate({"NIFTY": (2, -0.5)})              # Kronos would reject; it must not be consulted
    h = Harness(gate=gate, SIGNALS=["S1", "S2"])
    h.start()
    prime_option_book(h)
    h.candle(at("10:00:00"), {"NIFTY": +1, "BANKNIFTY": 0})
    h.evaluate(at("10:05:00"))
    assert h.s.position is not None and h.s.position.side == "CE", caplog.text[-2000:]
    assert gate.calls == []


def test_variant_ema_oi_only_needs_both_signals(caplog):
    caplog.set_level("INFO")
    h = Harness(SIGNALS=["S1", "S2"])
    h.start()
    prime_option_book(h)
    h.candle(at("10:00:00"), {"NIFTY": 0, "BANKNIFTY": 0})    # no fresh EMA cross, OI falling
    h.evaluate(at("10:05:00"))
    assert h.s.position is None and "S1+S2 not aligned" in caplog.text


def test_variant_kronos_only_picks_direction_and_tie_break(caplog):
    caplog.set_level("INFO")
    gate = StubGate({"NIFTY": (8, -0.2), "BANKNIFTY": (7, -0.15)})
    h = Harness(gate=gate, SIGNALS=["S4"], EMA_EXIT_MODE="cross")
    h.start()
    prime_option_book(h)
    h.candle(at("10:00:00"), {"NIFTY": 0, "BANKNIFTY": 0})    # S1-S3 say nothing; Kronos decides
    h.evaluate(at("10:05:00"))
    pos = h.s.position
    assert pos is not None and pos.side == "PE" and pos.underlying == "NIFTY", caplog.text[-2000:]
    assert ("NIFTY", 0) in gate.calls and ("BANKNIFTY", 0) in gate.calls
    assert "other index won" in caplog.text


def test_variant_kronos_only_no_direction_no_trade(caplog):
    caplog.set_level("INFO")
    h = Harness(gate=StubGate({"NIFTY": (5, 0.05), "BANKNIFTY": (6, -0.02)}), SIGNALS=["S4"])
    h.start()
    prime_option_book(h)
    h.candle(at("10:00:00"), {"NIFTY": 0, "BANKNIFTY": 0})
    h.evaluate(at("10:05:00"))
    assert h.s.position is None and "Kronos: no direction" in caplog.text


def test_bad_signals_setting_is_rejected():
    with pytest.raises(ValueError):
        main.Strategy(main.build_config(dict(SIGNALS=["S9"])))


# ------------------------------------------------------------------ VPIN variant
VPIN = dict(SIGNALS=["S5"], EMA_EXIT_MODE="off")


def vpin_minutes(nifty_step, bank_step=0.0):
    """1-minute futures history: ten balanced sessions (2.0M a day -> 40,000 per bucket), then today's
    bars up to 09:58 moving `*_step` each, ending at the live feed's starting price."""
    base = dict(sessions=10, step=2.0, vol=5333.0, today_until="09:58", today_vol=5333.0)
    return {"NIFTY": dict(base, price=26000.0, today_step=nifty_step, end_price=FUT["NIFTY"]),
            "BANKNIFTY": dict(base, price=59000.0, today_step=bank_step, end_price=FUT["BANKNIFTY"] * (1 - 0.0012))}


def test_variant_vpin_toxic_selling_buys_put(caplog):
    caplog.set_level("INFO")
    gate = StubGate()
    h = Harness(gate=gate, minutes=vpin_minutes(-4.0), **VPIN)
    # 14 calendar days back = 9 sessions (24 Nov is a holiday) + today's 43 bars
    assert "NIFTY VPIN warm-up: 3418 one-minute futures bars, 9 sessions, bucket 39998" in caplog.text
    h.start()
    prime_option_book(h)
    h.candle(at("10:00:00"), {"NIFTY": -1, "BANKNIFTY": 0})     # heavy selling on NIFTY, BANKNIFTY flat
    h.evaluate(at("10:05:00"))
    pos = h.s.position
    assert pos is not None and pos.underlying == "NIFTY" and pos.side == "PE", caplog.text[-3000:]
    assert "S5=-1(toxic selling: VPIN pct 100" in caplog.text
    assert "BANKNIFTY | " in caplog.text and "S5 no signal" in caplog.text
    assert gate.calls == []                                     # Kronos is not part of this variant
    us = h.s.u["NIFTY"]
    assert us.vpin.ready and us.vpin.flow < -0.5 and us.min_store.df["src"].iloc[-1] == "tick"
    h.s.eod_summary()
    assert "S5 +0/-1" in caplog.text


def test_variant_vpin_flow_flip_exit(caplog):
    caplog.set_level("INFO")
    h = Harness(minutes=vpin_minutes(-4.0), **VPIN)
    h.start()
    prime_option_book(h)
    h.candle(at("10:00:00"), {"NIFTY": -1, "BANKNIFTY": 0})
    h.evaluate(at("10:05:00"))
    assert h.s.position is not None and h.s.position.side == "PE"
    h.option_market(101.0)
    h.manage()
    h.candle(at("10:05:00"), {"NIFTY": +1, "BANKNIFTY": 0})     # the flow turns to heavy buying
    h.option_market(97.0, bid=96.95)
    h.evaluate(at("10:10:00"))
    assert h.s.position is None, caplog.text[-3000:]
    t = h.s.risk.trades[0]
    assert t.exit_reason.startswith("flow exit: NIFTY net flow +") and t.exit_price == pytest.approx(96.95)
    assert len(h.orders("BUY")) == 1                            # no re-entry on the flip candle


def test_variant_vpin_balanced_flow_no_trade(caplog):
    caplog.set_level("INFO")
    h = Harness(minutes=vpin_minutes(0.0), **VPIN)
    h.start()
    prime_option_book(h)
    h.candle(at("10:00:00"), {"NIFTY": 0, "BANKNIFTY": 0})
    h.evaluate(at("10:05:00"))
    assert h.s.position is None and not h.orders("BUY")
    assert "flow not toxic" in caplog.text


def test_variant_vpin_waits_without_minute_history(caplog):
    caplog.set_level("INFO")
    h = Harness(**VPIN)                                         # the history API has no 1-minute bars
    assert "VPIN: 1-minute futures history unavailable" in caplog.text
    h.start()
    prime_option_book(h)
    h.candle(at("10:00:00"), {"NIFTY": -1, "BANKNIFTY": 0})
    h.evaluate(at("10:05:00"))
    assert h.s.position is None and "VPIN warm-up: no earlier session to size the buckets" in caplog.text


def test_variant_vpin_one_minute_reconcile_replaces_tick_bars():
    h = Harness(minutes=vpin_minutes(-4.0), **VPIN)
    h.start()
    h.candle(at("10:00:00"), {"NIFTY": -1, "BANKNIFTY": 0})
    h.evaluate(at("10:05:00"))
    us = h.s.u["NIFTY"]
    assert (us.min_store.df.loc[at("10:00:00"):, "src"] == "tick").all()
    sid = us.fut.security_id
    h1 = h.dhan.history1[sid]                                    # Dhan publishes the 10:00-10:04 bars
    for k in range(5):
        st = int(at("10:00:00")) + 60 * k
        h1["starts"].append(st)
        for col, val in (("open", 26090.0), ("high", 26091.0), ("low", 26089.0), ("close", 26090.0),
                         ("volume", 40000.0), ("oi", 0.0)):
            h1[col] = list(h1[col]) + [val]
    h.dhan.hist_until = at("10:05:00")
    h.clock.t = at("10:05:50")
    h.s.reconcile_history(int(at("10:05:00")))
    df = us.min_store.df.loc[at("10:00:00"):]
    assert len(df) == 5 and (df["src"] == "api").all() and (df["volume"] == 40000.0).all()
    calls = [kw for name, kw in h.dhan.calls if name == "intraday_minute_data" and kw["interval"] == 1]
    assert len(calls) == 2 * 2                                  # warm-up + reconcile, both indices


# --------------------------------------------------------------- scalp mode
SCALP = dict(VPIN, SCALP_MODE=True)


def scalp_entry(caplog, **over):
    caplog.set_level("INFO")
    h = Harness(minutes=vpin_minutes(-4.0), **dict(SCALP, **over))
    h.start()
    prime_option_book(h)
    h.candle(at("10:00:00"), {"NIFTY": -1, "BANKNIFTY": 0})
    h.evaluate(at("10:05:00"))
    pos = h.s.position
    assert pos is not None and pos.side == "PE" and pos.scalp is not None, caplog.text[-3000:]
    return h, pos, pos.scalp


def test_scalp_plan_and_target_exit(caplog):
    h, pos, p = scalp_entry(caplog)
    assert "SCALP PLAN #1 NIFTY PE: futures" in caplog.text and "| ATR=" in caplog.text
    us = h.s.u["NIFTY"]
    assert p.atr == pytest.approx(us.atr) and p.atr > 0
    assert p.target == pytest.approx(p.entry - 1.5 * p.atr) and p.stop == pytest.approx(p.entry + 1.0 * p.atr)
    assert p.deadline == pytest.approx(pos.entry_ts + 20 * 60)
    h.option_market(104.0)
    h.fut_tick("NIFTY", p.entry - 0.7 * p.atr)                 # halfway to the target: hold
    h.manage()
    assert h.s.position is pos
    h.fut_tick("NIFTY", p.target - 0.05)
    h.option_market(108.0, bid=107.95)
    h.manage()
    assert h.s.position is None, caplog.text[-2000:]
    t = h.s.risk.trades[0]
    assert t.exit_reason.startswith("scalp target: NIFTY futures") and t.exit_price == pytest.approx(107.95)
    (sl,) = h.orders("SELL")                                    # the exchange stop (the backstop throughout) ...
    assert sl["orderType"] == "LIMIT" and sl["orderStatus"] == "TRADED"        # ... converted into the exit
    assert [kw["type"] for name, kw in h.dhan.calls if name == "place_order" and kw["side"] == "SELL"] == ["STOP_LOSS"]
    h.s.eod_summary()
    assert "Exits: scalp target 1 | won 1 of 1 after charges" in caplog.text


def test_scalp_stop_exit(caplog):
    h, pos, p = scalp_entry(caplog)
    h.fut_tick("NIFTY", p.stop + 0.05)                          # futures rally against the put
    h.option_market(95.0, bid=94.95)
    h.manage()
    assert h.s.position is None
    t = h.s.risk.trades[0]
    assert t.exit_reason.startswith("scalp stop: NIFTY futures") and t.exit_price == pytest.approx(94.95)


def test_scalp_breakeven_then_stop_at_entry(caplog):
    h, pos, p = scalp_entry(caplog, SCALP_BREAKEVEN_ATR=0.5, SCALP_TARGET_ATR=3.0)
    h.option_market(103.0)
    h.fut_tick("NIFTY", p.entry - 0.6 * p.atr)
    h.manage()
    assert p.be_done and p.stop == p.entry and "SCALP #1 breakeven" in caplog.text
    h.fut_tick("NIFTY", p.entry + 0.1)
    h.option_market(99.5, bid=99.45)
    h.manage()
    assert h.s.position is None and h.s.risk.trades[0].exit_reason.startswith("breakeven stop: NIFTY futures")


def test_scalp_time_stop_needs_no_fresh_price(caplog):
    h, pos, p = scalp_entry(caplog)
    h.option_market(100.5, bid=100.45)
    h.clock.t = p.deadline - 2.0                                # no futures ticks since the entry: price stale
    h.manage()
    assert h.s.position is None, caplog.text[-2000:]
    assert h.s.risk.trades[0].exit_reason == "time stop: 20 min (NIFTY futures price stale)"


def test_scalp_plan_set_later_when_no_fresh_price_at_entry(caplog):
    h, pos, p = scalp_entry(caplog)
    pos.scalp, pos.adopted = None, True                         # as after a restart: no plan yet
    h.clock.t += 30
    h.manage()
    assert pos.scalp is None and h.s.position is pos            # still no fresh futures price: wait
    h.fut_tick("NIFTY", p.entry + 3.0)
    h.manage()
    assert pos.scalp is not None and pos.scalp.entry == pytest.approx(p.entry + 3.0)
    assert "(adopted after a restart: levels from the futures price now)" in caplog.text


def test_scalp_needs_atr(caplog):
    caplog.set_level("INFO")
    h = Harness(minutes=vpin_minutes(-4.0), **dict(SCALP, SCALP_ATR_PERIOD=10000))
    h.start()
    prime_option_book(h)
    h.candle(at("10:00:00"), {"NIFTY": -1, "BANKNIFTY": 0})
    h.evaluate(at("10:05:00"))
    assert h.s.position is None and "scalp: no ATR(10000) of the futures candles" in caplog.text


def squeezed_cap(dist_points=7.0, premium=100.0, qty=65):
    """A DAILY_LOSS_CAP that leaves room for only `dist_points` of option stop after the round-trip charges."""
    cm = ChargeModel(main.build_config())
    return dist_points * qty + cm.round_trip(premium * qty, premium * qty)


def test_scalp_trades_when_the_budget_stop_sits_beyond_the_scalp_stop(caplog):
    cap = squeezed_cap()                                        # a 7% stop: the plain rule skips it ...
    h = s5_entry(caplog, DAILY_LOSS_CAP=cap)
    assert h.s.position is None and "tighter than 10% of premium" in caplog.text
    caplog.clear()
    h, pos, p = scalp_entry(caplog, DAILY_LOSS_CAP=cap)         # ... scalp mode: the futures stop is the exit
    need = 0.5 * 1.0 * p.atr * 1.25                             # no greeks in the chain: delta 0.5
    assert need < 7.0
    assert "backstop beyond the scalp stop's expected %.2f" % need in caplog.text
    assert 92.0 < pos.sl_trigger < 94.0 and h.orders("SELL")    # exchange stop placed ~7 points down


def test_scalp_backstop_skips_when_it_would_sit_inside_the_scalp_stop(caplog):
    caplog.set_level("INFO")
    h = Harness(minutes=vpin_minutes(-4.0), **dict(SCALP, DAILY_LOSS_CAP=squeezed_cap(),
                                                    SCALP_BACKSTOP_BUFFER=1000.0))
    h.start()
    prime_option_book(h)
    h.candle(at("10:00:00"), {"NIFTY": -1, "BANKNIFTY": 0})
    h.evaluate(at("10:05:00"))
    assert h.s.position is None and "tighter than 10% of premium" in caplog.text  # floor above 10%: plain rule


def test_scalp_backstop_need_uses_the_chain_delta():
    h = Harness(minutes=vpin_minutes(-4.0), **SCALP)
    h.start()
    us = h.s.u["NIFTY"]
    us.atr = 40.0
    assert h.s._scalp_backstop_need(us, {"greeks": {"delta": -0.4}}) == pytest.approx(0.4 * 40.0 * 1.25)
    assert h.s._scalp_backstop_need(us, {"security_id": 1}) == pytest.approx(0.5 * 40.0 * 1.25)
    assert h.s._scalp_backstop_need(us, {"greeks": {"delta": "n/a"}}) == pytest.approx(0.5 * 40.0 * 1.25)
    h.s.cfg.SCALP_BACKSTOP_BUFFER = 0.0
    assert h.s._scalp_backstop_need(us, {}) is None
    h2 = Harness(minutes=vpin_minutes(-4.0), **VPIN)
    h2.start()
    if not h2.s.scalp:
        assert h2.s._scalp_backstop_need(h2.s.u["NIFTY"], {}) is None


def test_vwap_filter_keeps_s5_with_the_trend(caplog):
    caplog.set_level("INFO")
    h = Harness(minutes=vpin_minutes(-4.0), **dict(VPIN, VPIN_VWAP_FILTER=True))
    h.start()
    prime_option_book(h)
    h.candle(at("10:00:00"), {"NIFTY": -1, "BANKNIFTY": 0}, atp={"NIFTY": FUT["NIFTY"] * 0.99})
    h.evaluate(at("10:05:00"))                                  # selling, but the futures are above their VWAP
    assert h.s.position is None and "not below VWAP" in caplog.text
    h2 = Harness(minutes=vpin_minutes(-4.0), **dict(VPIN, VPIN_VWAP_FILTER=True))
    h2.start()
    prime_option_book(h2)
    h2.candle(at("10:00:00"), {"NIFTY": -1, "BANKNIFTY": 0})    # default ATP is above the falling futures
    h2.evaluate(at("10:05:00"))
    assert h2.s.position is not None and "futures below VWAP" in caplog.text


def test_entry_pause_blocks_entries(caplog):
    caplog.set_level("INFO")
    h = Harness(minutes=vpin_minutes(-4.0), **dict(VPIN, ENTRY_PAUSE="10:00-10:30"))
    h.start()
    prime_option_book(h)
    h.candle(at("10:00:00"), {"NIFTY": -1, "BANKNIFTY": 0})
    h.evaluate(at("10:05:00"))
    assert h.s.position is None and "skip=entry pause 10:00-10:30" in caplog.text


def test_bad_entry_pause_is_rejected():
    with pytest.raises(ValueError, match="ENTRY_PAUSE"):
        main.Strategy(main.build_config({"ENTRY_PAUSE": "lunch"}))


# ------------------------------------------------- S5 entry filters, contract choice
def s5_entry(caplog, tweak=None, **over):
    """A NIFTY sell-off candle under plain S5 (whatever the build's defaults) with `over` settings."""
    caplog.set_level("INFO")
    cfg = dict(VPIN, VPIN_VWAP_FILTER=False, SCALP_MODE=False, ENTRY_PAUSE="")
    cfg.update(over)
    h = Harness(minutes=vpin_minutes(-4.0), tweak=tweak, **cfg)
    h.start()
    prime_option_book(h)
    h.candle(at("10:00:00"), {"NIFTY": -1, "BANKNIFTY": 0})
    h.evaluate(at("10:05:00"))
    return h


def test_oi_filter_wants_new_positions_behind_the_flow(caplog):
    h = s5_entry(caplog, VPIN_OI_CONFIRM=True)
    assert h.s.position is not None and h.s.position.side == "PE", caplog.text[-3000:]
    assert "net flow -0.74, OI +60000 in 15 min)" in caplog.text  # 10,050,000 live vs 9,990,000 at 09:45

    def crowded(hist, m):                                        # OI was far higher 15 min ago: positions closing
        sid = m.futures("NIFTY", TODAY).security_id
        hist[sid]["oi"] = np.full(len(hist[sid]["oi"]), 2e7)

    caplog.clear()
    h = s5_entry(caplog, tweak=crowded, VPIN_OI_CONFIRM=True)
    assert h.s.position is None and not h.orders("BUY")
    assert "but futures OI -9950000 in 15 min (no new positions)" in caplog.text


def test_cost_and_stretch_filters(caplog):
    h = s5_entry(caplog, VPIN_MAX_COST_ATR=0.01)
    assert h.s.position is None and "net flow -0.74, but costs 3.0 pts = 0.48 ATR > 0.01)" in caplog.text
    caplog.clear()
    h = s5_entry(caplog, VPIN_MAX_VWAP_ATR=0.1)                  # the futures fell well below their VWAP
    assert h.s.position is None and "but futures 3.0 ATR below VWAP > 0.1)" in caplog.text
    caplog.clear()
    h = s5_entry(caplog, VPIN_MAX_VWAP_ATR=50.0, VPIN_MAX_COST_ATR=5.0)
    assert h.s.position is not None and "| ATR=6.14 |" in caplog.text   # loose limits: the entry goes ahead


def test_strike_offset_buys_in_the_money(caplog):
    caplog.set_level("INFO")
    h = Harness(minutes=vpin_minutes(-4.0), **dict(VPIN, VPIN_VWAP_FILTER=False, SCALP_MODE=False, ENTRY_PAUSE="",
                                                     OPTION_STRIKE_OFFSET=1))
    h.start()
    itm = h.s.master.option("NIFTY", Harness.expiry("NIFTY"), SPOT["NIFTY"] + STEP["NIFTY"], "PE")
    h.dhan.set_market(int(itm.security_id), 130.0, 129.95, 130.0)
    h.candle(at("10:00:00"), {"NIFTY": -1, "BANKNIFTY": 0})
    h.evaluate(at("10:05:00"))
    pos = h.s.position
    assert pos is not None and pos.side == "PE" and pos.contract.strike == 26050.0, caplog.text[-3000:]
    assert int(pos.contract.security_id) == int(itm.security_id)


def test_min_days_to_expiry_skips_the_weekly_due_tomorrow(caplog, monkeypatch):
    monkeypatch.setattr(Harness, "expiry", staticmethod(
        lambda name: date(2026, 12, 15) if name == "NIFTY" else date(2026, 12, 29)))
    h = s5_entry(caplog, OPTION_MIN_DAYS_TO_EXPIRY=3)
    assert "NIFTY option expiry: 2026-12-15" in caplog.text and "BANKNIFTY option expiry: 2026-12-29" in caplog.text
    pos = h.s.position
    assert pos is not None and pos.contract.expiry == date(2026, 12, 15), caplog.text[-3000:]
    assert [kw["expiry"] for name, kw in h.dhan.calls if name == "option_chain"] == ["2026-12-15"]
