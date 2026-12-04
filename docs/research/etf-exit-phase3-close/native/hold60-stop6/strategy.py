"""No overall holding cap: prespecified exit families, causal close confirmation."""
import builtins as _py
S='510500.XSHG'
DATA_REQUIREMENTS={'securities':[S],'warmup_bars':84}


def initialize(context):
    context.p=dict(context.run_params.get('extras') or {})
    context.sessions=context.p['sessions'];context.entry_index=None
    context.exit_pending=False;context.tracked_dividends=set();context.income=0.
    context.entry_notional=None;context.peak=1.;context.last_peak_index=None
    set_universe([S]);set_option('avoid_future_data',True);set_option('use_real_price',True)
    set_option('order_volume_ratio',.01)
    m=context.p.get('cost_multiplier',1)
    set_slippage(FixedSlippage(.001*m))
    set_order_cost(OrderCost(open_tax=0,close_tax=0,open_commission=.0003*m,
        close_commission=.0003*m,min_commission=5*m),type='fund')
    run_daily(on_open,time='09:30');run_daily(on_close,time='15:00')


def position(context):
    p=context.portfolio.positions.get(S)
    return p if p and p.total_amount>0 else None


def on_open(context):
    today=str(context.current_dt.date());i=context.sessions.index(today);p=position(context)
    if p:
        for action in context.p['actions']:
            if action['date']==today and action.get('cash_per_share',0)>0 and today not in context.tracked_dividends:
                context.income+=p.total_amount*action['cash_per_share'];context.tracked_dividends.add(today)
    if p and context.exit_pending:
        if i>=context.exit_due_index:order_target(S,0)
        return
    if not p:
        context.entry_index=None;context.exit_pending=False
        if today in context.p['entry_dates']:order_target_value(S,context.portfolio.available_cash*.99)


def decide(rule,age,wealth,previous_peak,no_high_count,close,ma,stall,hard_stop=True):
    family,value=rule.split('_');value=float(value)
    if family=='hold' and age>=int(value):return 'expiry'
    if hard_stop and wealth<=.94:return 'initial_stop'
    if family=='profit' and wealth>=1+value:return 'profit'
    if family=='trail' and wealth<=previous_peak*(1-value):return 'trailing'
    if family=='ma' and close<ma:return 'moving_average'
    if family=='nohigh' and no_high_count>=int(value) and wealth<=previous_peak:return 'no_new_high'
    if family=='stall' and stall:return 'volume_stall'
    return None


def on_close(context):
    p=position(context)
    if not p:return
    i=context.sessions.index(str(context.current_dt.date()))
    if context.entry_index is None:
        context.entry_index=i;context.entry_notional=p.total_amount*p.avg_cost
        context.income=0.;context.peak=1.;context.last_peak_index=i;context.tracked_dividends=set()
    rule=context.p['rule'];family,value=rule.split('_')
    count=_py.max(21,int(float(value)) if family=='ma' else 21)
    bars=get_price(S,end_date=context.current_dt,count=count,frequency='daily',fields=['close','money'],fq='none')
    if len(bars)!=count:raise ValueError('Missing causal technical history')
    # Comparable historical closes use only actions already effective today;
    # the current raw close remains unchanged. Do not use a future anchor.
    import pandas as _pd
    for action in context.p['actions']:
        if action['date']<=str(context.current_dt.date()):
            mask=bars.index<_pd.Timestamp(action['date'])
            bars.loc[mask,'close']/=float(action['qmt_dr'])
    close=float(bars.iloc[-1].close)
    wealth=(p.total_amount*close+context.income)/context.entry_notional
    ma=float(bars.close.tail(int(float(value))).mean()) if family=='ma' else 0.
    stall=float(bars.iloc[-1].money)>=1.5*float(bars.money.iloc[-21:-1].mean()) and close<=float(bars.iloc[-2].close)
    reason=decide(rule,i-context.entry_index+1,wealth,context.peak,i-context.last_peak_index,close,ma,stall,context.p.get('hard_stop',True))
    if wealth>context.peak:context.last_peak_index=i
    context.peak=_py.max(context.peak,wealth)
    if reason and not context.exit_pending:
        context.exit_pending=True;context.exit_due_index=i+1+context.p.get('extra_delay',0)
        if reason=='expiry':order_target(S,0)
        log.info('DISCOVERY_EXIT %s reason=%s' % (context.current_dt,reason))

_init=initialize
def initialize(context):
    from datetime import date
    set_option('fq_ref_date',date(2026,10,14))
    _init(context)
