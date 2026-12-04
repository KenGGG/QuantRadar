"""Frozen HMM close decisions executed in actual 510300 shares next open."""
from jqdata import *

def initialize(context):
    context.schedule=context.run_params['extras']['schedule']
    set_option('use_real_price',True)
    set_option('avoid_future_data',True)
    set_option('order_volume_ratio',1.)
    set_slippage(FixedSlippage(0))
    set_order_cost(OrderCost(open_tax=0,close_tax=0,open_commission=.0015,close_commission=.0015,min_commission=0),type='fund')
    set_benchmark('000300.XSHG')
    context.timing_audit=[]
    run_daily(rebalance,time='09:30')

def rebalance(context):
    day=str(context.current_dt.date());row=context.schedule.get(day)
    if row is None:return
    assert row['signal_date']<day
    symbol='510300.XSHG';position=context.portfolio.positions.get(symbol)
    held=position.total_amount if position else 0
    context.timing_audit.append({'execution_date':day,'signal_date':row['signal_date'],'target':row['target'],
        'held_before':held,'cash_before':context.portfolio.available_cash})
    if row['target'] and not held:
        order_value(symbol,context.portfolio.available_cash/1.0015)
    elif not row['target'] and held:
        order_target(symbol,0)
