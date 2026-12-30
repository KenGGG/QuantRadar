def initialize(context):
    set_option('use_real_price',True)
    set_benchmark('000905.XSHG')
    set_slippage(FixedSlippage(0))
    set_order_cost(OrderCost(open_tax=0,close_tax=0,open_commission=0,close_commission=0,min_commission=0),type='stock')
    run_daily(trade,time='09:30')
def trade(context):
    if str(context.current_dt.date())=='2015-07-03':order('600073.XSHG',100)
    elif str(context.current_dt.date())=='2015-07-06':order_target('600073.XSHG',0)
