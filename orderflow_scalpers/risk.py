"""
risk.py - the day's limits (daily loss cap, entries, open positions, cooldown), charge estimates and the trade
log shared by the three strategies.

The daily loss cap counts realised P&L, the open positions' mark-to-market and the estimated charges of every
order placed and still to place. Once it is reached no new entry is taken that day and open positions are
closed.
"""

import logging

from ofcore import CHARGE_RATES, Charges

rklog = logging.getLogger("ofs.risk")


class TradeRecord:
    __slots__ = ("no", "key", "symbol", "side", "units", "entry_time", "entry_price", "exit_time", "exit_price",
                 "reason", "gross", "charges", "note")

    def __init__(self, no, key, symbol, side, units, entry_time, entry_price, exit_time="", exit_price=0.0,
                 reason="", gross=0.0, charges=0.0, note=""):
        self.no, self.key, self.symbol, self.side, self.units = no, key, symbol, side, units
        self.entry_time, self.entry_price, self.exit_time, self.exit_price = entry_time, entry_price, exit_time, \
            exit_price
        self.reason, self.gross, self.charges, self.note = reason, gross, charges, note

    @property
    def net(self):
        return self.gross - self.charges


def charge_model(kind):
    """Charges of one executed order for NSE_OPT, MCX_OPT or NSE_EQ_INTRADAY (ofcore.CHARGE_RATES)."""
    return Charges(CHARGE_RATES[kind])


class DayRisk:
    def __init__(self, loss_cap, max_entries, max_open, cooldown_seconds, charges):
        self.loss_cap = float(loss_cap)
        self.max_entries = int(max_entries)
        self.max_open = int(max_open)
        self.cooldown = float(cooldown_seconds)
        self.ch = charges
        self.entries = 0
        self.realized_gross = 0.0
        self.charges = 0.0
        self.last_exit_ts = 0.0
        self.halted = False
        self.halt_reason = ""
        self.trades = []

    def realized_net(self):
        return self.realized_gross - self.charges

    def remaining_budget(self):
        """Loss still allowed today before the cap (never negative)."""
        return max(0.0, self.loss_cap + self.realized_net())

    def total_pnl(self, open_mtm=0.0, open_exit_charges=0.0):
        return self.realized_net() + open_mtm - open_exit_charges

    def loss_cap_hit(self, open_mtm=0.0, open_exit_charges=0.0):
        return self.total_pnl(open_mtm, open_exit_charges) <= -self.loss_cap

    def halt(self, reason):
        if not self.halted:
            self.halted = True
            self.halt_reason = reason
            rklog.warning("ENTRIES HALTED for the day: %s", reason)

    def entry_block_reason(self, now_ts, open_positions):
        if self.halted:
            return "halted: %s" % self.halt_reason
        if open_positions >= self.max_open:
            return "max open positions (%d)" % self.max_open
        if self.entries >= self.max_entries:
            return "max entries a day (%d) reached" % self.max_entries
        if self.last_exit_ts and now_ts < self.last_exit_ts + self.cooldown:
            return "cooldown %.0f s after the last exit" % self.cooldown
        if self.loss_cap_hit():
            return "daily loss cap reached"
        return ""
