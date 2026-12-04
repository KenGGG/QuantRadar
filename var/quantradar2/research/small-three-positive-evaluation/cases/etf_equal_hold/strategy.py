def initialize(context):
    set_option('use_real_price',True)
    set_option('avoid_future_data',True)
    g.entered=False
    run_daily(enter,'09:35')
def enter(context):
    if g.entered:return
    g.entered=True
    cdata=get_current_data()
    for s in ['511220.XSHG','518880.XSHG','513500.XSHG']:
        if not cdata[s].paused:
            order_value(s,context.portfolio.starting_cash/3,MarketOrderStyle(cdata[s].last_price))
