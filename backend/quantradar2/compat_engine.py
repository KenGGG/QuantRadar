"""Application-owned JoinQuant legacy adjusted-price execution semantics."""
import math
import ast
import inspect
import textwrap
from decimal import Decimal
import numpy as np
from bullet_trade.core.engine import BacktestEngine
from bullet_trade.core import pricing
from bullet_trade.core.settings import get_settings
from bullet_trade.data.api import get_price, _get_default_provider
from bullet_trade.core.models import SecurityPositionMap


class JoinQuantPositionMap(SecurityPositionMap):
    """JQ permits selling while iterating the current position keys."""
    def __iter__(self):
        return iter(list(dict.keys(self)))

def _partial_fill_matcher():
    """Adapt lot handling and optional sub-tick simulated slippage.

    Keep native cash, fees, T+1, order and trade bookkeeping. Only orders already
    limited by bar volume use share-level partial fills. The installed engine
    and its globals remain untouched; unexpected source layout fails closed.
    """
    native=BacktestEngine._process_orders
    tree=ast.parse(textwrap.dedent(inspect.getsource(native)))
    assignments=[node for node in ast.walk(tree) if isinstance(node,ast.Assign)
                 and any(isinstance(t,ast.Name) and t.id=='min_trade_size' for t in node.targets)]
    if len(assignments)!=1 or not isinstance(assignments[0].value,ast.Constant) or assignments[0].value.value!=100:
        raise RuntimeError('Unsupported native matching lot-size layout')
    assignments[0].value=ast.Call(func=ast.Attribute(value=ast.Name(id='self',ctx=ast.Load()),
                attr='_matching_trade_size',ctx=ast.Load()),args=[ast.Name(id='order',ctx=ast.Load())],keywords=[])
    minimum_checks=[node for node in ast.walk(tree) if isinstance(node,ast.Compare)
        and isinstance(node.left,ast.Name) and node.left.id=='final_amount'
        and len(node.ops)==1 and isinstance(node.ops[0],ast.Lt)
        and isinstance(node.comparators[0],ast.Name) and node.comparators[0].id=='min_trade_size']
    if len(minimum_checks)!=2:raise RuntimeError('Unsupported native minimum-order checks')
    for node in minimum_checks:
        node.comparators[0]=ast.Call(func=ast.Attribute(value=ast.Name(id='self',ctx=ast.Load()),
            attr='_minimum_trade_amount',ctx=ast.Load()),args=[ast.Name(id='order',ctx=ast.Load())],keywords=[])
    # Native 0.10.0 also rounds inside clamp_price_to_trade_bounds. Adapt
    # only the simulated fill assignments, never the submitted limit price.
    fill_calls = [n.value for n in ast.walk(tree) if isinstance(n, ast.Assign)
                  and any(isinstance(t, ast.Name) and t.id == 'trade_price' for t in n.targets)
                  and isinstance(n.value, ast.Call) and isinstance(n.value.func, ast.Attribute)]
    rounds = [call for call in fill_calls if call.func.attr == '_round_to_tick']
    clamps = [call for call in fill_calls if call.func.attr == 'clamp_price_to_trade_bounds']
    if len(rounds) != 2 or len(clamps) != 1:
        raise RuntimeError('Unsupported native simulated-fill layout')
    for call in rounds:
        call.func.attr = '_round_simulated_fill'
    clamps[0].func = ast.Attribute(value=ast.Name(id='self', ctx=ast.Load()),
                                   attr='_clamp_simulated_fill', ctx=ast.Load())
    ast.fix_missing_locations(tree)
    namespace=dict(native.__globals__)
    exec(compile(tree,__file__+':partial_fill_matcher','exec'),namespace)
    return namespace['_process_orders']

class JoinQuantBacktestEngine(BacktestEngine):
    _process_orders=_partial_fill_matcher()

    def _mark_non_futures_intraday(self,current_dt):
        result=super()._mark_non_futures_intraday(current_dt)
        if getattr(self,'_dynamic_query_run',False):
            portfolio=self.context.portfolio
            portfolio.returns=portfolio.total_value/portfolio.starting_cash-1
        return result

    def _execute_time_point(self,current_dt,**kwargs):
        result=super()._execute_time_point(current_dt,**kwargs)
        if getattr(self,'_quarterly_query_run',False) and current_dt>=kwargs['open_dt']:
            from bullet_trade.core.globals import g
            audit = getattr(g, 'rebalance_audit', None)
            if isinstance(audit, dict) and audit.get('date') == str(current_dt.date()):
                if not hasattr(self, 'dynamic_selection_audit'):
                    self.dynamic_selection_audit = {}
                self.dynamic_selection_audit[audit['date']] = dict(audit)
        if getattr(self,'_dynamic_query_run',False) and current_dt<kwargs['open_dt']:
            from bullet_trade.core.globals import g
            stocks=getattr(g,'stocks',None)
            if isinstance(stocks,list) and kwargs.get('schedule_map',{}).get(current_dt):
                if not hasattr(self,'dynamic_selection_audit'): self.dynamic_selection_audit={}
                self.dynamic_selection_audit[str(current_dt.date())]={
                    'date':str(current_dt.date()),'selected':list(stocks),'funds':list(getattr(g,'funds',[])),
                    'holdings_before_trade':list(self.context.portfolio.positions),
                    'sizing_equity':self.context.portfolio.total_value,'position_size':getattr(g,'position_size',None)}
        return result

    def _inject_globals(self,module):
        super()._inject_globals(module)
        from bullet_trade.data.api import _get_default_provider
        from .dynamic_prepared import DynamicProvider
        provider=_get_default_provider()
        self._dynamic_query_run=isinstance(provider,DynamicProvider)
        self._quarterly_query_run = (self._dynamic_query_run and
                                     'indicator.quarterly_roa' in provider.dataset.get('features', ()))
        if self._dynamic_query_run:
            from .fundamental_query import namespace
            import sys
            for target in [module,sys.modules['jqdata']]:
                for name,value in namespace().items(): setattr(target,name,value)
                target.get_current_data=lambda:provider.current(self.context.current_dt)

    def _matching_trade_size(self,order):
        if self._dynamic_star(order.security):return 1
        return 1 if getattr(order,'_qr_volume_limited',False) else 100

    def _dynamic_star(self,security):
        return getattr(self,'_dynamic_query_run',False) and security.startswith(('688','689'))

    def _minimum_trade_amount(self,order):
        if self._dynamic_star(order.security) and not getattr(order,'_qr_volume_limited',False):return 200
        return self._matching_trade_size(order)

    def load_strategy(self):
        self.volume_audit = {"version": 1, "basis": "daily_bar", "checks": 0,
                             "limited": 0, "zero_limit": 0, "examples": [], "omitted": 0}
        result=super().load_strategy()
        if getattr(self,'_dynamic_query_run',False):
            initialize=self.initialize_func
            def compatible_initialize(context):
                # This offline account has no external deposits/withdrawals.
                context.portfolio.inout_cash=context.portfolio.starting_cash
                context.portfolio.positions=JoinQuantPositionMap(context.portfolio.positions)
                if initialize: return initialize(context)
            self.initialize_func=compatible_initialize
        # JQ logs preserve fees below one cent. An explicit strategy setting
        # can still override this default during initialize.
        get_settings().options.setdefault('equity_cash_decimals',None)
        get_settings().options['order_volume_ratio']=1.0
        return result

    def _calculate_order_amount(self,order,current_price):
        if getattr(self,'_dynamic_query_run',False) and order.security.endswith(('.XBJE','.BJ')):
            raise ValueError('当前策略范围禁止北交所交易')
        amount=super()._calculate_order_amount(order,current_price)
        if self._dynamic_star(order.security) and hasattr(order,'_target_value'):
            amount=int(float(order._target_value)/current_price)
            if getattr(order,'_is_target_value',False):
                amount-=self._current_held_amount(order.security,getattr(order,'side','long'))
            elif not order.is_buy:amount=-amount
        order._qr_volume_limited=False
        if amount==0:return amount
        settings=get_settings()
        ratio=float(settings.options.get('order_volume_ratio',1.0))
        if not math.isfinite(ratio) or not 0<=ratio<=1:
            raise ValueError('order_volume_ratio must be between 0 and 1')
        # Execution-only bar volume: JQ daily matching is capped by the day's
        # complete adjusted volume. Do not expose this to strategy callbacks.
        provider=_get_default_provider()
        kwargs={'security':order.security,'end_date':self.context.current_dt,
                'frequency':'daily','fields':['volume'],'count':1,
                'fq':'pre' if self._legacy_adjusted() else 'none'}
        if self._legacy_adjusted():kwargs['pre_factor_ref_date']=settings.options.get('fq_ref_date')
        frame=provider.get_price(**kwargs)
        if frame.empty:self._fail_required_price(order.security,self.context.current_dt)
        volume=float(frame.iloc[-1]['volume'])
        if not math.isfinite(volume) or volume<0:
            self._fail_required_price(order.security,self.context.current_dt)
        limit=int(math.floor(volume*ratio))
        order._qr_volume_limited=abs(amount)>limit
        # Count sizing checks, not fills. An order can still be rejected after this
        # point. Never request an extra bar or change the original rounding rules.
        audit = getattr(self, "volume_audit", None)
        if audit is not None:
            audit["checks"] += 1
            if order._qr_volume_limited:
                audit["limited"] += 1
                audit["zero_limit"] += int(limit == 0)
                if len(audit["examples"]) < 200:
                    audit["examples"].append({
                        "decision_time": str(self.context.current_dt), "symbol": order.security,
                        "requested": int(amount), "daily_volume": volume, "adjustment": kwargs["fq"],
                        "ratio": ratio, "limit": limit, "after_cap": limit if amount > 0 else -limit,
                    })
                else:
                    audit["omitted"] += 1
        # Requested buys already obey the native 100-share lot rule. JQ can
        # partially fill that order with an odd quantity when volume binds
        # (exported 2020-11-13 ETF fill: 60,772 shares, not 60,700).
        if amount>0:return min(amount,limit)
        return -min(-amount,limit)

    def _precise_fills(self):
        return (getattr(self, '_quarterly_query_run', False)
                and get_settings().options.get('preserve_simulated_fill_precision') is True)

    def _round_simulated_fill(self, value, security, *, is_buy=None):
        if self._precise_fills():
            return float(value)
        return self._round_to_tick(value, security, is_buy=is_buy)

    def _clamp_simulated_fill(self, security, price, last_price, high_limit, low_limit, is_buy):
        if not self._precise_fills():
            return pricing.clamp_price_to_trade_bounds(security, price, last_price, high_limit, low_limit, is_buy)
        lower, upper = pricing.compute_trade_price_bounds(security, last_price, high_limit, low_limit, is_buy)
        if lower is not None:
            price = max(price, lower)
        return min(price, upper) if upper is not None else price

    def _round_to_tick(self,value,security,*,is_buy=None):
        if is_buy is not None:
            return super()._round_to_tick(value,security,is_buy=is_buy)
        step=self._tick_step_for_security(security)
        if step not in {.01,.001}:
            return super()._round_to_tick(value,security,is_buy=is_buy)
        decimals=max(0,-Decimal(str(step)).as_tuple().exponent)
        return float(np.round(float(value),decimals))

    def _legacy_adjusted(self):
        return not bool(get_settings().options.get('use_real_price', False))

    def _resolve_base_exec_price(self, security, current_dt, fq_mode):
        # JQ defaults to adjusted prices for orders as well as history. Native
        # BulletTrade uses raw orders but adjusted current-data price limits.
        return super()._resolve_base_exec_price(
            security, current_dt, 'pre' if self._legacy_adjusted() else fq_mode)

    def _apply_dividends_for_day(self, trade_day):
        # A fixed adjusted-price ledger already contains the action in prices.
        # Applying raw share changes again would double count a split.
        if not self._legacy_adjusted():
            return super()._apply_dividends_for_day(trade_day)

    def _update_positions(self):
        if not self._legacy_adjusted():return super()._update_positions()
        portfolio=self.context.portfolio
        for security, position in list(portfolio.positions.items()):
            frame=get_price(security=security,end_date=self.context.current_dt,
                            frequency='daily',fields=['close'],count=1,fq='pre')
            if frame.empty:
                self._fail_required_price(security,self.context.current_dt)
                continue
            self._assert_price_row_visible(frame,security,self.context.current_dt,daily=True)
            price=float(frame.iloc[-1]['close'])
            if not math.isfinite(price) or price<=0:
                self._fail_required_price(security,self.context.current_dt)
                continue
            position.update_price(price)
        self._mark_futures_positions()
        self._raise_if_backtest_data_error()
        portfolio.update_value()
