"""Paper1 frozen HMM selection; explicit next-session daily-open simulation."""
import pandas as pd
from quantradar2.hmm_reproduction import select_decile


def initialize(context):
    context.schedule=context.run_params['extras']['schedule']
    context.signal_dates=context.run_params['extras']['signal_dates']
    context.selection_audit=[]
    set_benchmark('000905.XSHG')
    set_option('use_real_price',True)
    set_option('avoid_future_data',True)
    set_option('order_volume_ratio',1.)
    set_slippage(FixedSlippage(0))
    set_order_cost(OrderCost(open_tax=0,close_tax=0,open_commission=.002,
        close_commission=.002,min_commission=0),type='stock')
    run_daily(rebalance,time='09:30')


def rebalance(context):
    today=str(context.current_dt.date())
    if today not in context.schedule:return
    source=context.signal_dates[today]
    if source>=today:raise ValueError('HMM signal must precede execution day')
    # The factor fits are frozen, but the 15% retention uplift uses actual
    # native positions, not the theoretical account's intended previous names.
    scores=pd.Series(context.schedule[today],dtype=float)
    chosen,_=select_decile(scores,list(context.portfolio.positions))
    weights=chosen.to_dict()
    current=get_current_data()
    equity=context.portfolio.total_value
    context.selection_audit.append({'execution_date':today,'signal_date':source,
        'weights':weights,'sizing_equity':equity,'holdings_before':list(context.portfolio.positions)})
    # Sells/reductions first; native engine retains T+1, volume caps, lots, fees
    # and rejects unavailable/limit-bound prices. Frozen target remains inspectable.
    for security in list(context.portfolio.positions):
        if current[security].paused:continue
        target=weights.get(security,0.)*equity
        if context.portfolio.positions[security].value>target:
            order_target_value(security,target)
    for security,weight in sorted(weights.items()):
        if current[security].paused or current[security].is_st:continue
        order_target_value(security,weight*equity)
