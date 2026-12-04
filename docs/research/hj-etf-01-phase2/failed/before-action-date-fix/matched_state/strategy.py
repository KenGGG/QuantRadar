"""Exploratory 510500 candidate. Daily causal decisions; no external I/O."""
import builtins as _py

SECURITY = '510500.XSHG'
DATA_REQUIREMENTS = {'securities': ['510500.XSHG'], 'warmup_bars': 84}


def initialize(context):
    context.params = {'mode': 'signal', 'threshold': 2., 'cooldown': 60, 'horizon': 20,
                      'stop': 0., 'allocation': .99, 'cost_multiplier': 1.}
    context.params.update(context.run_params.get('extras') or {})
    context.sessions = context.params['sessions']
    context.last_signal = -100000
    context.entry_index = None
    context.exit_pending = False
    context.buy_pending = False
    set_universe([SECURITY])
    set_option('avoid_future_data', True)
    set_option('use_real_price', True)
    set_option('order_volume_ratio', .01)
    multiplier = context.params['cost_multiplier']
    set_slippage(FixedSlippage(.001 * multiplier))
    set_order_cost(OrderCost(open_tax=0, close_tax=0, open_commission=.0003 * multiplier,
                            close_commission=.0003 * multiplier, min_commission=5 * multiplier), type='fund')
    run_daily(open_session, time='09:30')
    run_daily(close_session, time='15:00')


def position(context):
    p = context.portfolio.positions.get(SECURITY)
    return p if p and p.total_amount > 0 else None


def open_session(context):
    today = str(context.current_dt.date())
    i = context.sessions.index(today)
    pos = position(context)
    if pos is None:
        context.entry_index = None
        context.exit_pending = False
    elif context.exit_pending:
        order_target(SECURITY, 0)
        return
    mode = context.params['mode']
    if mode == 'cash':
        return
    if mode == 'hold':
        chosen = i == 0
    elif mode == 'matched':
        chosen = today in context.params['entry_dates']
    else:
        bars = attribute_history(SECURITY, 21, '1d', ['money'], skip_paused=False, df=True, fq='none')
        if len(bars) != 21 or (bars.money <= 0).any():
            raise ValueError('Signal needs 21 valid prior daily money records')
        values = [float(x) for x in bars.money]
        ratio = values[-1] / (_py.sum(values[:-1]) / 20)
        # i-1 is yesterday's index in the fixed study calendar. Selection is
        # independent of portfolio state, preserving the original cooldown.
        chosen = ratio >= context.params['threshold'] and i - 1 - context.last_signal > context.params['cooldown']
        if chosen:
            context.last_signal = i - 1
            log.info('HJ_SIGNAL %s ratio=%.12g' % (today, ratio))
    if chosen and pos is None:
        order_target_value(SECURITY, context.portfolio.available_cash * context.params['allocation'])
        context.buy_pending = True


def close_session(context):
    pos = position(context)
    if pos is None:
        context.buy_pending = False
        context.entry_index = None
        context.exit_pending = False
        return
    i = context.sessions.index(str(context.current_dt.date()))
    if context.entry_index is None:
        context.entry_index = i
        context.buy_pending = False
    mode = context.params['mode']
    if mode == 'hold':
        return
    # Entry day is day one. Expiry is known before today's close; auction
    # execution at daily close is a daily-model assumption, not a fill claim.
    if i - context.entry_index + 1 >= context.params['horizon']:
        order_target(SECURITY, 0)
        context.exit_pending = True
        return
    stop = context.params['stop']
    if stop > 0:
        bar = get_price(SECURITY, end_date=context.current_dt, count=1, frequency='daily',
                        fields=['close'], fq='none')
        if len(bar) != 1:
            raise ValueError('Missing stop confirmation close')
        # Native ledger adjusts cost for splits and cash dividends. Close-only
        # confirmation, execute next open; never assume an intraday -8% fill.
        if float(bar.iloc[-1]['close']) <= pos.avg_cost * (1 - stop):
            context.exit_pending = True
            log.info('HJ_STOP_CONFIRMED %s' % context.current_dt)
