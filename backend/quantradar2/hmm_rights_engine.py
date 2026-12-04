"""Opt-in subscription scenario for the two documented HMM rights issues."""
from bullet_trade.core.models import Position

from .hmm_stock_engine import HMMStockEngine


class HMMRightsEngine(HMMStockEngine):
    def __init__(self, *, rights_issues, frozen_provider, **kwargs):
        super().__init__(**kwargs)
        self.rights_issues = rights_issues
        self.frozen_provider = frozen_provider
        self.rights_entitlements = {}
        self.pending_rights = {}
        self.rights_events = []
        self.pending_marks = []
        self.rights_error = None

    def _apply_dividends_for_day(self, trade_day):
        super()._apply_dividends_for_day(trade_day)
        try:
            self._process_rights_open(trade_day.date().isoformat())
        except Exception as exc:
            # BulletTrade logs and catches pre-open errors. Fail this scenario
            # at close so a partially applied event cannot produce a report.
            self.rights_error = exc
            raise

    def _process_rights_open(self, day):
        portfolio = self.context.portfolio
        for symbol, record, payment, _, ex_date, listing, percent, cents in self.rights_issues:
            if day == payment:
                quantity, remainder = divmod(self.rights_entitlements[symbol] * percent, 100)
                if remainder:
                    raise ValueError(f"Fractional entitlement requires allocation rules: {symbol}")
                cost = quantity * cents / 100
                if portfolio.available_cash < cost:
                    raise ValueError(f"Insufficient cash for full subscription: {symbol}")
                portfolio.available_cash -= cost
                portfolio.transferable_cash = min(portfolio.transferable_cash, portfolio.available_cash)
                portfolio.locked_cash += cost
                self.pending_rights[symbol] = (quantity, cost, cost)
                self.rights_events.append(dict(date=day, symbol=symbol, event="subscribe", shares=quantity, cash=-cost))
            if day == listing:
                quantity, cost, mark = self.pending_rights.pop(symbol)
                portfolio.locked_cash -= mark
                if quantity:
                    position = portfolio.positions.get(symbol)
                    if position is None:
                        position = Position(symbol, price=mark / quantity, buy_time=self.context.current_dt)
                        portfolio.positions[symbol] = position
                    total = position.total_amount + quantity
                    position.avg_cost = (position.avg_cost * position.total_amount + cost) / total
                    position.acc_avg_cost = position.avg_cost
                    position.total_amount = total
                    position.closeable_amount += quantity
                    position.update_price(position.price)
                self.rights_events.append(dict(date=day, symbol=symbol, event="list", shares=quantity, cash=0.0))
        portfolio.update_value()

    def _update_positions(self):
        if self.rights_error is not None:
            raise RuntimeError("Rights processing failed") from self.rights_error
        super()._update_positions()
        day = self.context.current_dt.date().isoformat()
        portfolio = self.context.portfolio
        for symbol, record, payment, _, ex_date, listing, _, _ in self.rights_issues:
            if day == record:
                position = portfolio.positions.get(symbol)
                self.rights_entitlements[symbol] = position.total_amount if position else 0
            if payment <= day < listing:
                quantity, cost, previous_mark = self.pending_rights[symbol]
                mark = cost
                if day >= ex_date:
                    close = float(self.frozen_provider._frame(symbol).loc[day, "close"])
                    if not 0 < close < float("inf"):
                        raise ValueError(f"Invalid pending-share close for {symbol} on {day}")
                    mark = quantity * close
                portfolio.locked_cash += mark - previous_mark
                self.pending_rights[symbol] = (quantity, cost, mark)
                self.pending_marks.append(dict(date=day, symbol=symbol, shares=quantity, value=mark))
        portfolio.update_value()
