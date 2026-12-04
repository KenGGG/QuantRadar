"""HJ-ETF-02 causal close-confirmed exit comparison, single-position only."""
import builtins as _py

S = '510500.XSHG'
DATA_REQUIREMENTS = {'securities': [S], 'warmup_bars': 84}


def exit_decision(version, age, wealth, previous_peak, active, cap, activation=.10, trail=.08):
    if version != 'A' and wealth <= .92:
        return 'initial_stop'
    if version == 'C' and wealth >= 1.10:
        return 'take_profit'
    if version in ['D', 'E'] and active and wealth <= previous_peak * (1-trail):
        return 'trailing_stop'
    if age >= cap:
        return 'expiry'
    return None


def initialize(context):
    context.p = dict(context.run_params.get('extras') or {})
    context.sessions = context.p['sessions']
    context.entry_index = None
    context.exit_pending = False
    context.tracked_dividends = set()
    context.income = 0.
    context.entry_notional = None
    context.peak = 1.
    context.active = False
    context.exit_reason = None
    set_universe([S]);set_option('avoid_future_data', True);set_option('use_real_price', True)
    set_option('order_volume_ratio', .01)
    m = context.p.get('cost_multiplier', 1)
    set_slippage(FixedSlippage(.001*m))
    set_order_cost(OrderCost(open_tax=0,close_tax=0,open_commission=.0003*m,
        close_commission=.0003*m,min_commission=5*m),type='fund')
    run_daily(on_open,time='09:30');run_daily(on_close,time='15:00')


def pos(context):
    p=context.portfolio.positions.get(S)
    return p if p and p.total_amount>0 else None


def on_open(context):
    today=str(context.current_dt.date());i=context.sessions.index(today)
    held=pos(context)
    # Income belongs to this position even when payment happens after exit.
    if held:
        for action in context.p['actions']:
            if action['date']==today and action.get('cash_per_share',0)>0 and today not in context.tracked_dividends:
                context.income += held.total_amount*action['cash_per_share']
                context.tracked_dividends.add(today)
    if held and context.exit_pending:
        if i>=context.exit_due_index:
            order_target(S,0)
        return
    if not held:
        context.entry_index=None;context.exit_pending=False
        if today in context.p['entry_dates']:
            order_target_value(S,context.portfolio.available_cash*.99)


def on_close(context):
    held=pos(context)
    if not held:return
    i=context.sessions.index(str(context.current_dt.date()))
    if context.entry_index is None:
        context.entry_index=i;context.entry_notional=held.total_amount*held.avg_cost
        context.income=0.;context.peak=1.;context.active=False
        context.tracked_dividends=set();context.exit_reason=None
    bar=get_price(S,end_date=context.current_dt,count=1,frequency='daily',fields=['close'],fq='none')
    if len(bar)!=1:raise ValueError('Missing observed close')
    wealth=(held.total_amount*float(bar.iloc[-1].close)+context.income)/context.entry_notional
    age=i-context.entry_index+1
    previous_peak=context.peak
    reason=exit_decision(context.p['version'],age,wealth,previous_peak,context.active,
        context.p['cap'],context.p.get('activation',.10),context.p.get('trail',.08))
    # The new peak/activation is available only AFTER testing today's barrier.
    context.peak=_py.max(previous_peak,wealth)
    if wealth>=1+context.p.get('activation',.10):context.active=True
    if reason and not context.exit_pending:
        context.exit_reason=reason
        context.exit_pending=True
        # Expiry is known before close. Other signals execute at a later open.
        if reason=='expiry':order_target(S,0)
        context.exit_due_index=i+1+context.p.get('extra_delay',0)
        log.info('HJ02_EXIT_SIGNAL %s reason=%s wealth=%.12g previous_peak=%.12g' %
                 (context.current_dt,reason,wealth,previous_peak))
