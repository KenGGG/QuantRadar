# ruff: noqa: F821
# Strategy globals, pandas and rule functions are injected by native.py.
"""Appended to rules.py for native execution using the custom frozen study fields."""

import builtins as _py

from quantradar2.fundamental_query import Field


def get_selection(context, today, asof):
    needed = (
        "dy",
        "dy_raw",
        "dy_adj",
        "dy_1",
        "payers",
        "pe",
        "peg",
        "q_roe",
        "q_revenue",
        "q_total",
        "q_growth",
        "cf_profit",
        "cf_div",
        "cf_assets",
        "payout",
        "ttm_growth",
        "ttm_revenue",
        "ttm_roe",
        "quality",
        "debt",
        "old_positive",
        "mom",
        "liquidity",
        "dy_min",
        "adjusted_growth",
        "pe_adj",
        "y_revenue",
        "y_growth",
        "y_roe",
        "peg_y",
        "q_parent",
        "peg_par",
        "last_div",
        "ttm_net",
        "ttm_parent",
        "close",
        "idx",
    )
    fields = [Field("study", k) for k in needed]
    facts = get_fundamentals(
        query(valuation.code, indicator.report_period, indicator.publication_date, *fields),
        date=asof,
    )
    facts = facts[facts.idx.notna()].copy()
    facts["report"] = facts.report_period
    facts["asof"] = asof
    if facts.empty or facts.publication_date.max() > int(asof.replace("-", "")):
        raise ValueError("缺失调仓数据，或使用了晚于截止日的财报")
    if CASE in ("positive_cash", "cash_profit", "cash_cover", "safety"):
        facts["fin"] = facts.code.isin(GROUPS[today]).astype(int)
    if CASE == "cap2":
        facts["group_id"] = facts.code.map(GROUPS[today]).fillna(0).astype(int)
    if CASE in ("low_vol", "pair_limit"):
        # Use only observations through the day before the simulated order.
        import numpy as _np
        from market import Market

        market = Market()
        j = market.dmap[today]
        if CASE == "low_vol":
            values = market.tr[facts.idx.to_numpy(dtype=int), j - 61 : j]
            facts["risk60"] = _np.nanstd(values[:, 1:] / values[:, :-1] - 1, axis=1)
    selected = select_stocks(facts, CASE)
    if CASE == "pair_limit" and len(selected):
        values = market.tr[selected.idx.to_numpy(dtype=int), j - 121 : j]
        corr = pd.DataFrame(values[:, 1:] / values[:, :-1] - 1).T.corr(min_periods=90).to_numpy()
        accepted = []
        for i in range(len(selected)):
            if (corr[i, accepted] >= 0.6).sum() < 2:
                accepted.append(i)
        selected = selected.iloc[accepted]
    return selected.code.tolist(), len(facts), int(facts.publication_date.notna().sum())


def rebalance(context):
    today = str(context.current_dt.date())
    asof = str(context.previous_date)
    rotate = should_rotate(today, asof, BEGIN, CASE)
    n, keep, cut = policy(CASE)
    if not rotate and cut == 0:
        return
    before = holdings(context)
    ranked = []
    pool = reports = 0
    if rotate:
        ranked, pool, reports = get_selection(context, today, asof)
    quotes = get_current_data()
    reasons = {}
    for s in before:
        bars = get_price(
            s, end_date=asof, count=2, frequency="daily", fields=["close", "high_limit"], fq="none"
        )
        recent = bars["close"].to_numpy()
        limits = bars["high_limit"].to_numpy()
        cracked = cut > 0 and recent[-2] >= limits[-2] * cut and recent[-1] < limits[-1] * cut
        dropped = rotate and s not in ranked[:keep] and recent[-1] < limits[-1]
        if not (cracked or dropped):
            continue
        quote = quotes[s]
        if quote.paused or quote.last_price <= quote.low_limit:
            continue
        reasons[s] = "开板" if cracked else "换仓"
        order_target(s, 0)
    retained = holdings(context)
    slots = n - len(retained)
    if rotate and CASE.endswith("_fill"):
        slots = _py.min(slots, len(set(ranked[:n]) - set(retained)))
    cash = float(context.portfolio.available_cash)
    budget = 0.99 * cash / slots if slots > 0 else 0.0
    if rotate and slots > 0:
        for s in ranked[:n]:
            if s in retained:
                continue
            if CASE != "platform" and len(holdings(context)) >= n:
                break
            quote = quotes[s]
            if (
                quote.paused
                or quote.last_price <= quote.low_limit
                or quote.last_price >= quote.high_limit
            ):
                continue
            amount = order_lot(
                quote.last_price, _py.min(budget, float(context.portfolio.available_cash))
            )
            if amount:
                order(s, amount)
    if rotate or reasons:
        g.rebalance_audit = {
            "date": today,
            "asof": asof,
            "pool": pool,
            "reports": reports,
            "qualified": len(ranked),
            "before": before,
            "sells": reasons,
            "budget": budget,
            "top": ranked[:keep],
            "after": holdings(context),
        }
