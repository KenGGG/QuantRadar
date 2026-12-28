"""Screens and sizing shared by the QuantRadar strategy and the ledger check."""

# Driver keys are descriptive, fixed independently of portfolio performance.
CASES = {
    "base": "独立重建 · 严格10只",
    "platform": "允许保护仓额外占位",
    "literal": "截图字面 · 全池前10%与严格开板",
    "whole_pool": "按全池计前10%",
    "strict_exit": "严格涨停再开板",
    "no_exit": "只在月首卖出",
    "div_only": "只按三年股息率选前10",
    "yield_pe": "股息率加PE",
    "no_dy_cut": "移除前10%门槛，仍按股息率排",
    "dy_20": "分红池放宽至20%",
    "dy_5": "分红池收紧至5%",
    "no_pe": "取消PE上限，仍须为正",
    "no_roe": "取消扣非ROE门槛",
    "no_revenue": "取消营收增速门槛",
    "no_growth": "取消利润增速门槛，保留PEG",
    "no_peg": "取消PEG区间",
    "no_both": "同时取消净利增速及PEG",
    "no_growth_set": "取消营收、净利增速及PEG",
    "loose_roe": "扣非ROE门槛降至2%",
    "high_roe": "扣非ROE门槛提至4%",
    "low_pe": "合格后优先低PE",
    "low_peg": "合格后优先低PEG",
    "quality_rank": "合格后优先扣非ROE",
    "cash_cover": "非金融经营现金流覆盖年均股息",
    "cash_profit": "非金融经营现金流不少于利润八成",
    "positive_cash": "非金融经营现金流为正",
    "stable": "三个365日区间均有分红",
    "payout": "年均派息不超过滚动归母净利",
    "sustainable": "分红持续且年均派息不超过滚动利润",
    "positive_base": "去年同期盈利为正",
    "ttm_positive": "近四季营收、利润同比均为正",
    "ttm_roe": "滚动扣非ROE高于12%",
    "blend": "股息与扣非ROE等权排序",
    "mom_rank": "股息与半年动量等权排序",
    "cap2": "已知行业指数每组最多入选2只",
    "buffer12": "前10买、合格前12留",
    "buffer15": "前10买、合格前15留",
    "buffer20": "前10买、合格前20留",
    "n15": "最多15只",
    "n20": "最多20只",
    "strict_roster": "全池10%及月首调仓",
    "quarter": "仅每季首月换仓",
    "lagged_growth": "改用年初至今指标",
    "one_year": "只看近一年股息率",
    "raw_dps": "近三年每股股息直接加总",
    "adj_dps": "送转调整后每股股息",
    "peg_parent": "净利同比及PEG改用归母增速",
    "ttm_growth": "营收及净利改用滚动四季同比",
    "no_mom": "不买近半年跌幅居后20%",
    "rank_no_div": "去掉分红筛选后优先低PE",
    "dy_risk": "去掉低流动性尾部20%",
    "safety": "持续派息、现金覆盖与合格前15留",
    "strict_99": "99%涨停价开板线",
    "strict_97": "97%涨停价开板线",
    "no_peg_floor": "仅取消PEG下限",
    "no_peg_ceiling": "仅取消PEG上限",
    "parent_peg_only": "只有PEG改用归母增速",
    "parent_gate_only": "只有11%门槛改用归母增速",
    "parent_dual": "同时要求归母和合并净利增长超过11%",
    "bottom10": "排除半年动量后10%",
    "bottom30": "排除半年动量后30%",
    "no_mom_parent": "归母口径加半年动量过滤",
    "yield12": "分红池放宽至12%",
    "yield15": "分红池放宽至15%",
    "disclosure": "年报及季报法定窗口后排除陈旧财报",
    "peg_parent_disclosure": "归母口径并排除陈旧财报",
    "n15_fill": "15只按可选数量平分资金",
    "n20_fill": "20只按可选数量平分资金",
    "strict10_fill": "10只按可选数量平分资金",
    "low_vol": "剔除过去60日波动最高的20%",
    "pair_limit": "同类股历史相关性约束",
    "dy_third": "三年股息率优先，年均派息不超过利润的80%",
    "rev_rank": "合格后优先营收增速",
    "rev_blend": "股息与营收增速等权排序",
    "dual_wide": "分红池放宽至15%并加归母增速门槛",
}


def policy(case):
    assert case in CASES
    n = {"n15": 15, "n20": 20, "n15_fill": 15, "n20_fill": 20}.get(case, 10)
    keep = {"buffer12": 12, "buffer15": 15, "buffer20": 20, "safety": 15}.get(case, n)
    threshold = {
        "strict_exit": 1.0,
        "literal": 1.0,
        "strict_99": 0.99,
        "strict_97": 0.97,
        "no_exit": 0.0,
        "strict_roster": 0.0,
    }.get(case, 0.98)
    return n, keep, threshold


def order_lot(opening, budget, slip=0.001, commission=0.00025, transfer=0.0):
    if budget <= 5 or opening <= 0:
        return 0
    px = opening * (1 + slip)
    return (
        int(
            min((budget - 5) / (px * (1 + transfer)), budget / (px * (1 + commission + transfer)))
            // 100
        )
        * 100
    )


def select_stocks(df, case):
    """df has only stocks age >= 300 days, not ST, trading at this opening."""
    dycol = {"one_year": "dy_1", "raw_dps": "dy_raw", "adj_dps": "dy_adj"}.get(case, "dy")
    h = df.copy()
    h["yield_used"] = h[dycol]
    h = h.sort_values(["yield_used", "code"], ascending=[False, True], kind="stable")
    if case != "rank_no_div":
        pos = h[h.yield_used > 0]
        pool = len(h) if case in ("whole_pool", "literal", "strict_roster") else len(pos)
        f = {
            "dy_20": 0.20,
            "dy_5": 0.05,
            "no_dy_cut": 1.0,
            "yield12": 0.12,
            "yield15": 0.15,
            "dual_wide": 0.15,
        }.get(case, 0.1)
        h = pos.head(int(pool * f)).copy()
    if case == "div_only":
        return h
    h = h[(h.pe > 0) & ((h.pe < 25) | (case == "no_pe"))].copy()
    if case == "yield_pe":
        return h
    rev, earn, roe = "q_revenue", "q_growth", "q_roe"
    if case == "lagged_growth":
        rev, earn, roe = "y_revenue", "y_growth", "y_roe"
    if case in ("peg_parent", "no_mom_parent", "peg_parent_disclosure"):
        earn = "q_parent"
    if case == "ttm_growth":
        rev, earn = "ttm_revenue", "ttm_growth"
    if case == "ttm_roe":
        roe = "ttm_roe"
    bound = {"loose_roe": 2, "high_roe": 4, "ttm_roe": 12}.get(case, 3)
    if case != "no_roe":
        h = h[h[roe] > bound]
    if case not in ("no_revenue", "no_growth_set"):
        h = h[h[rev] > 5]
    if case not in ("no_growth", "no_both", "no_growth_set"):
        h = h[h["q_parent" if case == "parent_gate_only" else earn] > 11]
    if case in ("parent_dual", "dual_wide"):
        h = h[h.q_parent > 11]
    if case not in ("no_peg", "no_both", "no_growth_set"):
        pg = h.pe / h["q_parent" if case == "parent_peg_only" else earn]
        h = h[
            (pg > (0 if case == "no_peg_floor" else 0.08))
            & ((pg < 1.9) | (case == "no_peg_ceiling"))
        ]
    if case == "dy_third":
        h = h[(h.payout > 0) & (h.payout <= 0.8)]
    if case in ("disclosure", "peg_parent_disclosure"):
        asof = h["asof"].iloc[0] if len(h) else "2000-01-01"
        y = int(asof[:4])
        md = asof[5:]
        min_period = (
            y * 10000 + 930
            if md >= "10-31"
            else y * 10000 + 630
            if md >= "08-31"
            else y * 10000 + 331
            if md >= "04-30"
            else (y - 1) * 10000 + 930
        )
        h = h[h.report >= min_period]
    if case in ("cash_cover", "safety"):
        h = h[(h.fin == 1) | (h.cf_div >= 1.0)]
    if case == "cash_profit":
        h = h[(h.fin == 1) | (h.cf_profit >= 0.8)]
    if case == "positive_cash":
        h = h[(h.fin == 1) | (h.cf_div > 0)]
    if case in ("stable", "sustainable", "safety"):
        h = h[h.payers == 3]
    if case in ("payout", "sustainable"):
        h = h[(h.payout > 0) & (h.payout <= 1.0)]
    if case == "positive_base":
        h = h[h.old_positive == 1]
    if case == "ttm_positive":
        h = h[(h.ttm_growth > 0) & (h.ttm_revenue > 0)]
    if case == "cap2":
        h = h[(h.group_id == 0) | (h.groupby("group_id").cumcount() < 2)]
    if case in ("no_mom", "no_mom_parent", "bottom10", "bottom30"):
        h = h[h.mom >= df.mom.quantile({"bottom10": 0.1, "bottom30": 0.3}.get(case, 0.2))]
    if case == "low_vol":
        h = h[h.risk60 <= df.risk60.quantile(0.8)]
    if case == "dy_risk":
        h = h[h.liquidity >= df.liquidity.quantile(0.2)]
    if case in ("low_pe", "low_peg", "quality_rank", "rev_rank", "rank_no_div"):
        k = {"low_peg": "peg", "quality_rank": "q_roe", "rev_rank": "q_revenue"}.get(case, "pe")
        h = h.sort_values(
            [k, "code"], ascending=[case not in ("quality_rank", "rev_rank"), True], kind="stable"
        )
    if case in ("blend", "mom_rank", "rev_blend"):
        k = {"blend": "q_roe", "mom_rank": "mom", "rev_blend": "q_revenue"}[case]
        h = h.copy()
        h["composite"] = h.yield_used.rank(pct=True) + h[k].rank(pct=True)
        h = h.sort_values(
            ["composite", "yield_used", "code"], ascending=[False, False, True], kind="stable"
        )
    return h


def should_rotate(current, prior, start, case):
    if current == start:
        return True
    if current[:7] == prior[:7]:
        return False
    return case != "quarter" or current[5:7] in ("01", "04", "07", "10")
