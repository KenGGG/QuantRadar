"""Paper-study raw-share accounting across suspended corporate-action dates.

Frozen QMT action dates are economic effective dates. Suspension prevents trades,
but does not postpone the entitlement or make a carried pre-split quote tradable.
The generic JoinQuant adapter and other studies retain their existing policy.
"""
from .compat_engine import JoinQuantBacktestEngine


class HMMStockEngine(JoinQuantBacktestEngine):
    def _apply_dividends_for_day(self,trade_day):
        self._hmm_applying_actions=True
        try:return super()._apply_dividends_for_day(trade_day)
        finally:self._hmm_applying_actions=False

    def _is_security_paused_on_date(self,security,check_date):
        if getattr(self,'_hmm_applying_actions',False):return False
        return super()._is_security_paused_on_date(security,check_date)

    def _apply_cash_dividend(self,**kwargs):
        code=kwargs['code'];pos=kwargs['pos'];day=self.context.current_dt.date()
        if super()._is_security_paused_on_date(code,day):
            # A paused frozen bar carries the previous raw close. Mark the
            # ex-dividend receivable against that stale price, before net cash.
            reduction=kwargs['gross_div']/kwargs['base_lot']/kwargs['split_ratio']
            if pos.price<=reduction:raise ValueError('Invalid suspended ex-dividend reference')
            pos.update_price(pos.price-reduction)
        return super()._apply_cash_dividend(**kwargs)

    def _normalize_split_day_close_price(self,security,close_price):
        day=self.context.current_dt.date()
        if super()._is_security_paused_on_date(security,day):
            position=self.context.portfolio.positions.get(security)
            if position is not None:return position.price
        return super()._normalize_split_day_close_price(security,close_price)
