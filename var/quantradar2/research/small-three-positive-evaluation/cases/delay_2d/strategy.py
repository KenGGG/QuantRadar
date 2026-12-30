# 克隆自聚宽文章：https://www.joinquant.com/post/48789
# 标题：致敬市场(15)——小盘三正低风险中等收益策略
# 作者：Gyron
import pandas as pd
import json


def initialize(context):
    log.set_level('order', 'error')
    set_option('use_real_price', True)
    set_option('avoid_future_data', True)
    run_daily(iUpdate, 'before_open')
    run_daily(iTrader, '9:35')
    run_daily(iReport, 'after_close')
    g.days = 0


def iUpdate(context):
    nposition = 100
    nchoice = 30
    g.days = g.days + 1
    g.stocks = _choice_small(context, nchoice)
    g.funds = _choice_funds(context)
    g.position_size = 1.0/nposition * context.portfolio.total_value


def iTrader(context):
    stocks = g.stocks
    funds = g.funds
    position_size = g.position_size
    cash_size = 5 * position_size
    cdata = get_current_data()
    choice = stocks + funds
    for s in context.portfolio.positions:
        if cdata[s].paused:
            continue
        if s not in choice:
            log.info('sell', s, cdata[s].name)
            order_target(s, 0, MarketOrderStyle(0.99*cdata[s].last_price))
    for s in stocks:
        if context.portfolio.available_cash < position_size:
            break
        if cdata[s].paused:
            continue
        if s not in context.portfolio.positions:
            log.info('buy', s, cdata[s].name)
            value = max(position_size, 100*cdata[s].last_price)
            order_value(s, value, MarketOrderStyle(1.01*cdata[s].last_price))
    for s in funds:
        if context.portfolio.available_cash < cash_size:
            break
        if not cdata[s].paused:
            log.info('save', s, cdata[s].name)
            order_value(s, position_size, MarketOrderStyle(cdata[s].last_price))


def iReport(context):
    cdata = get_current_data()
    tvalue = context.portfolio.total_value
    ptable = pd.DataFrame(columns=['amount', 'value', 'weight', 'name'])
    for s in context.portfolio.positions:
        ps = context.portfolio.positions[s]
        ptable.loc[s] = [ps.total_amount, int(ps.value), 100*ps.value/tvalue, cdata[s].name]
    ptable = ptable.sort_values(by='weight', ascending=False)
    pd.set_option('display.max_rows', None)
    log.info('  positions', len(ptable), '\n', ptable.head())
    log.info('  total win %i, return %.2f%%',
             int(tvalue - context.portfolio.inout_cash), 100*context.portfolio.returns)
    log.info('  total value %.2f, cash %.2f',
             context.portfolio.total_value/10000, context.portfolio.available_cash/10000)
    log.info('running days', g.days)


def _choice_small(context, nchoice):
    index = '399317.XSHE'
    dt_now = context.current_dt.date()
    stocks = get_index_stocks(index, dt_now)
    cdata = get_current_data()
    stocks = [s for s in stocks if not cdata[s].is_st]
    m = int(0.1*len(stocks))
    df = get_fundamentals(query(
        valuation.code,
        valuation.market_cap,
        valuation.pb_ratio,
        indicator.inc_return,
        indicator.ocf_to_revenue,
    ).filter(
        valuation.code.in_(stocks),
    ).order_by(valuation.market_cap.asc()
    ).limit(m)
    ).dropna().set_index('code')
    df = df[(df.pb_ratio > 0) & (df.inc_return > 0) & (df.ocf_to_revenue > 0)]
    n = int(1.2 * nchoice)
    stocks = df.head(n).index.tolist()
    stocks_0 = [s for s in stocks if s in context.portfolio.positions]
    stocks_1 = [s for s in stocks if s not in context.portfolio.positions]
    choice = (stocks_0 + stocks_1)[:nchoice]
    df = df[['market_cap']].loc[choice]
    df['name'] = [cdata[s].name for s in df.index]
    log.info('small-quality stocks', len(choice), '\n', df.head())
    return choice


def _choice_funds(context):
    funds = ['511220.XSHG', '518880.XSHG', '513500.XSHG']
    cdata = get_current_data()
    funds = [s for s in funds if not cdata[s].paused]
    if len(funds) == 0:
        funds = ['000012.XSHG']
    return funds
