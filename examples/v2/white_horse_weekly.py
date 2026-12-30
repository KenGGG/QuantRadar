"""白马冷热切换 · 大 QMT 周调仓对照

研究回测选「预准备 / 日线开盘近似成交」，初始资金 100 万元。
每个自然周第一个交易日检查一次，周一休市时顺延。其余沿用月调仓复现版。
strict_five=True 可比较严格五只上限。pb_mode 可切换 'raw' 或 'rounded'。
默认 'cold_buffer' 由参考成交校准，仅在冷市要求 PB 保留两位后仍破净。
"""
import math

SIGNAL = '000300.XSHG'
BENCHMARK = '000001.XSHG'
TARGET = 5
BUFFER = 6
SLIP = 0.001
COMMISSION = 0.00025
MIN_FEE = 5.0
# 经营现金流入 / 扣非归母净利润下限，单季 ROE 下限，单季净利润同比下限
RULES = {'cold': (2.0, 1.5, -15.0), 'warm': (1.0, 2.0, 0.0), 'hot': (0.5, 3.0, 20.0)}


def initialize(context):
    set_benchmark(BENCHMARK)
    set_option('use_real_price', True)
    set_option('avoid_future_data', True)
    set_option('order_match_mode', 'immediate')
    set_option('preserve_simulated_fill_precision', True)
    set_option('equity_cash_budget', 'fees_included')
    set_option('equity_cash_decimals', None)
    set_option('dividend_tax_rate', 0.0)
    set_slippage(PriceRelatedSlippage(2 * SLIP))
    set_order_cost(OrderCost(open_tax=0, close_tax=.001, open_commission=COMMISSION,
                             close_commission=COMMISSION, min_commission=MIN_FEE), type='stock')
    g.temperature = 'warm'
    g.sessions = 0
    g.strict_five = False
    g.pb_mode = 'cold_buffer'
    run_daily(rebalance, '09:31')


def regime(closes, previous):
    if len(closes) != 220 or not all(math.isfinite(x) and x > 0 for x in closes):
        raise ValueError('缺少沪深 300 的 220 个已收盘交易日')
    floor, ceiling = min(closes), max(closes)
    height = (sum(closes[-5:]) / 5 - floor) / (ceiling - floor) if ceiling > floor else 0.5
    rebound = max(closes[-60:]) / floor
    if height < .20:
        state = 'cold'
    elif height > .90:
        state = 'hot'
    elif rebound > 1.20:
        state = 'warm'
    else:
        state = previous
    return state, height, rebound


def rank(frame, state, pb_mode='cold_buffer'):
    cf_min, roe_min, growth_min = RULES[state]
    frame = frame.dropna().copy()
    if pb_mode not in {'raw', 'rounded', 'cold_buffer'}:
        raise ValueError('未知的 PB 口径')
    use_rounded = pb_mode == 'rounded' or (pb_mode == 'cold_buffer' and state == 'cold')
    frame['pb_used'] = frame.pb_mrq.round(2) if use_rounded else frame.pb_mrq
    frame = frame[(frame.quarterly_adjusted_profit > 0) & (frame.quarterly_operating_inflow > 0)
                  & (frame.quarterly_roe > roe_min) & (frame.quarterly_profit_growth > growth_min)].copy()
    frame['cash_ratio'] = frame.quarterly_operating_inflow / frame.quarterly_adjusted_profit
    valuation_ok = (frame.pb_used > 3) if state == 'hot' else ((frame.pb_used > 0) & (frame.pb_used < 1))
    frame = frame[valuation_ok & (frame.cash_ratio > cf_min)].copy()
    frame['score'] = frame.quarterly_roa if state == 'hot' else frame.quarterly_roa / frame.pb_used
    return frame.sort_values(['score', 'code'], ascending=[False, True], kind='stable')


def affordable_lot(opening, budget):
    price = opening * (1 + SLIP)
    if price <= 0 or budget <= MIN_FEE:
        return 0
    shares = min((budget - MIN_FEE) / price, budget / (price * (1 + COMMISSION)))
    return int(shares // 100) * 100


def holdings(context):
    return {s: int(p.total_amount) for s, p in context.portfolio.positions.items() if p.total_amount > 0}


def trade(context, quotes, candidates):
    before = holdings(context)
    skipped = {}
    for s in before:
        if s in candidates[:BUFFER]:
            continue
        quote = quotes[s]
        if quote.paused or quote.last_price <= quote.low_limit:
            skipped[s] = 'sell_paused_or_lower_limit'
            continue
        bar = get_price(s, end_date=context.previous_date, count=1, frequency='daily',
                        fields=['close', 'high_limit'], fq='none').iloc[-1]
        if bar['close'] >= bar['high_limit']:
            skipped[s] = 'previous_limit_up'
            continue
        order_target(s, 0)
    retained = holdings(context)
    slots = TARGET - len(retained)
    cash = float(context.portfolio.available_cash)
    budget = .99 * cash / slots if slots > 0 else 0.0
    if slots > 0:
        # 留在第六名的旧仓也占一个名额。只遍历前五名，最后一笔受真实现金约束。
        for s in candidates[:TARGET]:
            if g.strict_five and len(holdings(context)) >= TARGET:
                break
            if s in retained:
                continue
            q = quotes[s]
            if q.paused or q.last_price <= q.low_limit or q.last_price >= q.high_limit:
                skipped[s] = 'buy_paused_or_limit'
                continue
            amount = affordable_lot(q.last_price, min(budget, context.portfolio.available_cash))
            if amount > 0:
                order(s, amount)
            else:
                skipped[s] = 'below_one_lot'
    return dict(before=before, retained=retained, after=holdings(context), skipped=skipped,
                cash_after_sells=cash, budget=budget, cash_after_buys=float(context.portfolio.available_cash))


def rebalance(context):
    g.sessions += 1
    today, asof = context.current_dt.date(), context.previous_date
    # 首日建立初始净值，下一交易日首次建仓。之后在每个自然周首个交易日调仓。
    if g.sessions == 1 or (g.sessions > 2 and today.isocalendar()[:2] == asof.isocalendar()[:2]):
        return
    closes = get_price(SIGNAL, end_date=asof, count=220, frequency='daily', fields=['close'], fq='none')
    g.temperature, height, rebound = regime(closes.close.tolist(), g.temperature)
    quotes = get_current_data()
    members = get_index_stocks(SIGNAL, date=today)
    pool = [s for s in members if s.startswith(('60', '00')) and not quotes[s].is_st and not quotes[s].paused]
    if not pool:
        raise ValueError('无可用沪深 300 主板成分')
    facts = get_fundamentals(query(
        valuation.code, valuation.pb_mrq, indicator.quarterly_roa, indicator.quarterly_roe,
        indicator.quarterly_profit_growth, indicator.quarterly_adjusted_profit,
        cash_flow.quarterly_operating_inflow, indicator.report_period, indicator.publication_date
    ).filter(valuation.code.in_(pool)), date=asof)
    if len(facts) != len(pool) or facts.dropna().empty:
        raise ValueError('当期 QMT 财报或估值不可用')
    if facts.publication_date.max() > int(asof.strftime('%Y%m%d')):
        raise ValueError('发现晚于决策截点的财务数据')
    ranked = rank(facts, g.temperature, g.pb_mode)
    selected = ranked.code.tolist()[:BUFFER]
    action = trade(context, quotes, selected)
    g.rebalance_audit = dict(date=str(today), asof=str(asof), temperature=g.temperature,
                             pb_mode=g.pb_mode, strict_five=g.strict_five,
                             height=height, rebound=rebound, pool=len(pool), complete=len(facts.dropna()),
                             periods={str(int(k)): int(v) for k, v in facts.report_period.value_counts().items()},
                             qualified=len(ranked), selected=selected, top=ranked.head(10).to_dict('records'),
                             **action)
