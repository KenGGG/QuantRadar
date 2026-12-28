"""白马冷热切换 · 持仓上限、调仓频率与冷热区间研究。

本机研究回测使用日线开盘近似、100 万元和上证指数基准。
工作台附加参数示例 {"target":3,"frequency_code":"B","mode":"wide"}。
target 是买入名额，保留前 N+1 中的原有持仓，卖出受限时不强卖。
frequency_code 可选 W 周、B 隔周、M 月、Q 季。只把空余资金分给新仓。
mode 可选 base、rare、wide、broad、short、year、percentile、fresh、
trend、cold、warm、hot、nohot。具体口径见 regime()。
"""
import math

SIGNAL = '000300.XSHG'
BENCHMARK = '000001.XSHG'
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
    g.target = 5
    g.frequency_code = "M"
    g.mode = "base"
    g.memory = "warm"
    g.pb_mode = 'cold_buffer'
    run_daily(rebalance, '09:31')


def regime(closes, previous, mode):
    low, high = {"rare": (.15,.95), "wide": (.25,.85), "broad": (.30,.80)}.get(mode,(.20,.90))
    floor, ceiling = min(closes), max(closes)
    smooth = sum(closes[-5:]) / 5
    height = (smooth-floor)/(ceiling-floor) if ceiling > floor else .5
    if mode == "percentile":
        height = (sum(c < smooth for c in closes) + .5*sum(c == smooth for c in closes))/len(closes)
    rebound = max(closes[-60:]) / floor
    if mode in RULES:
        state = mode
    elif height < low:
        state = "cold"
    elif height > high:
        state = "hot"
    elif mode == "fresh" or rebound > 1.20:
        state = "warm"
    else:
        state = previous
    if mode == "trend":
        ma = sum(closes[-200:])/200
        if (state == "cold" and smooth >= ma) or (state == "hot" and smooth <= ma):
            state = "warm"
    return state, height, rebound


def clock_key(today):
    m = today.year * 12 + today.month - 1
    week = (today.toordinal()-1)//7
    return {"M":m, "W":week, "B":(week-g.first_week)//2, "Q":m//3}[g.frequency_code]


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
        if s in candidates[:(g.target + 1)]:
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
    slots = g.target - len(retained)
    cash = float(context.portfolio.available_cash)
    budget = .99 * cash / slots if slots > 0 else 0.0
    if slots > 0:
        # 缓冲位保留的旧仓也占一个名额。
        for s in candidates[:g.target]:
            if len(holdings(context)) >= g.target:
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
    if g.sessions == 1:
        return
    if g.sessions == 2:
        if g.target not in (2,3,5,8,10) or g.frequency_code not in ("M","W","B","Q"):
            raise ValueError("请检查持仓上限和调仓频率")
        if g.mode not in ("base","rare","wide","broad","short","year","percentile","fresh",
                         "trend","cold","warm","hot","nohot"):
            raise ValueError("请检查冷热规则")
        g.first_week = (today.toordinal()-1)//7
    elif clock_key(today) == clock_key(asof):
        return
    count = {"short":120,"year":250}.get(g.mode,220)
    closes = get_price(SIGNAL, end_date=asof, count=count, frequency="daily", fields=["close"], fq="none")
    if len(closes) != count or not all(math.isfinite(x) and x > 0 for x in closes.close):
        raise ValueError("缺少已收盘的指数历史")
    g.memory, height, rebound = regime(closes.close.tolist(), g.memory, g.mode)
    g.temperature = "warm" if g.mode == "nohot" and g.memory == "hot" else g.memory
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
    selected = ranked.code.tolist()[:(g.target + 1)]
    action = trade(context, quotes, selected)
    g.rebalance_audit = dict(date=str(today), asof=str(asof), temperature=g.temperature,
                             pb_mode=g.pb_mode, target=g.target, mode=g.mode, frequency_code=g.frequency_code,
                             height=height, rebound=rebound, pool=len(pool), complete=len(facts.dropna()),
                             periods={str(int(k)): int(v) for k, v in facts.report_period.value_counts().items()},
                             qualified=len(ranked), selected=selected, top=ranked.head(10).to_dict('records'),
                             **action)
