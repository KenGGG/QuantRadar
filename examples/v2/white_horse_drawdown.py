"""白马冷热切换的日线止损实验。仅供 QuantRadar 本地回测。

月首按原排名换仓，保留前六名的旧仓，严格上限五只。可选的 stop_mode 为
half12、lowhalf12、loss12、loss5、down3、down5、hold。收盘后判断，
lowhalf12 使用当日最低价，其余信号使用收盘价。
次日用日线开盘近似成交。停牌、开盘跌停、前日涨停时保留待卖信号。
"""

# ruff: noqa: F821
import math

SIGNAL = "000300.XSHG"
BENCHMARK = "000001.XSHG"
SLIP = 0.001
COMMISSION = 0.00025
MIN_FEE = 5.0
# 经营现金流入 / 扣非归母净利润下限，单季 ROE 下限，单季净利润同比下限
RULES = {"cold": (2.0, 1.5, -15.0), "warm": (1.0, 2.0, 0.0), "hot": (0.5, 3.0, 20.0)}


def initialize(context):
    set_benchmark(BENCHMARK)
    set_option("use_real_price", True)
    set_option("avoid_future_data", True)
    set_option("order_match_mode", "immediate")
    set_option("preserve_simulated_fill_precision", True)
    set_option("equity_cash_budget", "fees_included")
    set_option("equity_cash_decimals", None)
    set_option("dividend_tax_rate", 0.0)
    set_slippage(PriceRelatedSlippage(2 * SLIP))
    set_order_cost(
        OrderCost(
            open_tax=0,
            close_tax=0.001,
            open_commission=COMMISSION,
            close_commission=COMMISSION,
            min_commission=MIN_FEE,
        ),
        type="stock",
    )
    g.temperature = "warm"
    g.sessions = 0
    g.target = 5
    g.pb_mode = "cold_buffer"
    g.stop_mode = "half12"
    g.lots = {}
    g.stop_trades = []
    run_daily(rebalance, "09:31")
    run_daily(check_closes, "after_close")


def regime(closes, previous):
    floor, ceiling = min(closes), max(closes)
    height = (sum(closes[-5:]) / 5 - floor) / (ceiling - floor) if ceiling > floor else 0.5
    if height < 0.20:
        return "cold"
    if height > 0.90:
        return "hot"
    if max(closes[-60:]) / floor > 1.20:
        return "warm"
    return previous


def rank(frame, state, pb_mode="cold_buffer"):
    cf_min, roe_min, growth_min = RULES[state]
    frame = frame.dropna().copy()
    if pb_mode not in {"raw", "rounded", "cold_buffer"}:
        raise ValueError("未知的 PB 口径")
    use_rounded = pb_mode == "rounded" or (pb_mode == "cold_buffer" and state == "cold")
    frame["pb_used"] = frame.pb_mrq.round(2) if use_rounded else frame.pb_mrq
    frame = frame[
        (frame.quarterly_adjusted_profit > 0)
        & (frame.quarterly_operating_inflow > 0)
        & (frame.quarterly_roe > roe_min)
        & (frame.quarterly_profit_growth > growth_min)
    ].copy()
    frame["cash_ratio"] = frame.quarterly_operating_inflow / frame.quarterly_adjusted_profit
    valuation_ok = (frame.pb_used > 3) if state == "hot" else ((frame.pb_used > 0) & (frame.pb_used < 1))
    frame = frame[valuation_ok & (frame.cash_ratio > cf_min)].copy()
    frame["score"] = frame.quarterly_roa if state == "hot" else frame.quarterly_roa / frame.pb_used
    return frame.sort_values(["score", "code"], ascending=[False, True], kind="stable")


def affordable_lot(opening, budget):
    price = opening * (1 + SLIP)
    if price <= 0 or budget <= MIN_FEE:
        return 0
    shares = min((budget - MIN_FEE) / price, budget / (price * (1 + COMMISSION)))
    return int(shares // 100) * 100


def holdings(context):
    return {s: int(p.total_amount) for s, p in context.portfolio.positions.items() if p.total_amount > 0}


def check_closes(context):
    today = context.current_dt.date()
    mode = g.stop_mode.removeprefix("low")
    if mode == "hold":
        return
    for s, n in holdings(context).items():
        h = g.lots[s]
        if h["cut"] or h["signal"]:
            continue
        # The prepared day bar is visible after the close. Count dividends only if
        # held before the ex-date. Shares reflect actual native capital adjustments.
        bar = get_price(
            s, end_date=today, count=1, frequency="daily", fields=["close", "low", "paused"], fq="none"
        ).iloc[-1]
        if bool(bar["paused"]):
            continue
        if h["day"] < today:
            for event in get_split_dividend(s, start_date=h["day"], end_date=today):
                if h["day"] < event["date"] <= today:
                    h["paid"] += h["qty"] * event["bonus_pre_tax"]
        h["day"], h["qty"] = today, n
        field = "low" if g.stop_mode == "lowhalf12" else "close"
        if not 0 < float(bar[field]) <= float(bar["close"]):
            raise ValueError("日线价格不完整")
        value = (n * float(bar[field]) + h["paid"]) / h["spent"]
        h["down"] = h["down"] + 1 if value < h["last"] - 1.0e-12 else 0
        h["last"] = value
        if mode.startswith("down"):
            hit = h["down"] >= int(mode[4:])
        else:
            hit = value <= 1 - int(mode[4:]) / 100 + 1.0e-12
        if hit:
            h["signal"] = str(today)


def trade(context, quotes, candidates):
    review = candidates is not None
    before = holdings(context)
    locked = 0.0
    unavailable = set()
    for s, n in before.items():
        h = g.lots[s]
        normal = review and s not in candidates
        if not normal and not h["signal"]:
            continue
        q = quotes[s]
        if q.paused or q.last_price <= q.low_limit:
            continue
        prior = get_price(
            s,
            end_date=context.previous_date,
            count=1,
            frequency="daily",
            fields=["close", "high_limit"],
            fq="none",
        ).iloc[-1]
        if prior["close"] >= prior["high_limit"]:
            continue
        half = not normal and g.stop_mode.removeprefix("low").startswith("half")
        qty = (n // 200 * 100 or n) if half else n
        initial = float(context.portfolio.available_cash)
        order_target(s, n - qty)
        remains = holdings(context).get(s, 0)
        if remains == n:
            continue
        if remains != n - qty:
            raise ValueError("需要核验部分成交")
        if not normal:
            g.stop_trades.append((h["signal"], str(context.current_dt.date()), s, qty))
            locked += float(context.portfolio.available_cash) - initial
            if not remains:
                unavailable.add(s)
            h["cut"] = True
            h["signal"] = None
        if not remains:
            del g.lots[s]
    if not review:
        return
    retained = holdings(context)
    slots = 5 - len(retained) - len(unavailable)
    budget = 0.99 * max(0, float(context.portfolio.available_cash) - locked) / slots if slots > 0 else 0.0
    if slots > 0:
        for s in candidates[:5]:
            if len(holdings(context)) + len(unavailable) >= 5:
                break
            if s in retained or s in unavailable:
                continue
            q = quotes[s]
            if q.paused or q.last_price <= q.low_limit or q.last_price >= q.high_limit:
                continue
            initial = float(context.portfolio.available_cash)
            qty = affordable_lot(q.last_price, min(budget, initial - locked))
            if qty:
                order(s, qty)
                if holdings(context).get(s, 0) == qty:
                    g.lots[s] = dict(
                        spent=initial - float(context.portfolio.available_cash),
                        day=context.current_dt.date(),
                        qty=qty,
                        paid=0.0,
                        last=0.0,
                        down=0,
                        cut=False,
                        signal=None,
                    )
    return dict(before=before, retained=retained, after=holdings(context), budget=budget)


def rebalance(context):
    g.sessions += 1
    today, asof = context.current_dt.date(), context.previous_date
    if g.sessions == 1:
        if g.stop_mode not in ("half12", "lowhalf12", "loss12", "loss5", "down3", "down5", "hold"):
            raise ValueError("未知止损模式")
        return
    if g.sessions > 2 and today.month == asof.month:
        if any(h["signal"] for h in g.lots.values()):
            trade(context, get_current_data(), None)
        return
    prices = get_price(SIGNAL, end_date=asof, count=220, frequency="daily", fields=["close"], fq="none")
    if len(prices) != 220 or not all(math.isfinite(x) and x > 0 for x in prices.close):
        raise ValueError("缺少指数历史")
    g.temperature = regime(prices.close.tolist(), g.temperature)
    quotes = get_current_data()
    members = get_index_stocks(SIGNAL, date=today)
    pool = [
        s for s in members if s.startswith(("60", "00")) and not quotes[s].is_st and not quotes[s].paused
    ]
    if not pool:
        raise ValueError("无可用沪深 300 主板成分")
    facts = get_fundamentals(
        query(
            valuation.code,
            valuation.pb_mrq,
            indicator.quarterly_roa,
            indicator.quarterly_roe,
            indicator.quarterly_profit_growth,
            indicator.quarterly_adjusted_profit,
            cash_flow.quarterly_operating_inflow,
            indicator.report_period,
            indicator.publication_date,
        ).filter(valuation.code.in_(pool)),
        date=asof,
    )
    if len(facts) != len(pool) or facts.dropna().empty:
        raise ValueError("当期 QMT 财报或估值不可用")
    if facts.publication_date.max() > int(asof.strftime("%Y%m%d")):
        raise ValueError("发现晚于决策截点的财务数据")
    ranked = rank(facts, g.temperature, g.pb_mode)
    selected = ranked.code.tolist()[: (g.target + 1)]
    action = trade(context, quotes, selected)
    g.rebalance_audit = dict(
        date=str(today),
        asof=str(asof),
        temperature=g.temperature,
        qualified=len(ranked),
        selected=selected,
        **action,
    )
