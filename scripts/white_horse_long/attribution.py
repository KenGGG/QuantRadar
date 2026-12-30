"""Industry-controlled cross sections and exact monthly P&L bridges.

This is an attribution model, not a claim that ranks cause prices to change.
All quantities here are local-universe diagnostics, not published factor data.
"""

from __future__ import annotations

import numpy as np
from scipy.stats import rankdata

from . import BASE, save
from .experiments import span, table
from .panel import SECTORS, Panel
from .sim import Case, Research, schedule
from .stats import hac, holm

STYLES = {
    "value": "低 PB",
    "roa": "高 ROA",
    "roe": "高 ROE",
    "growth": "单季净利增长",
    "inflow": "经营流入／扣非利润",
    "combined": "ROA／PB",
    "ep": "近四季盈利收益率",
    "net": "经营净现金流／总市值",
    "dividend": "过去一年现金股息率",
    "size": "较小市值",
    "mom": "12 个月动量，跳过近月",
    "risk": "低波动",
}
BASE_STYLE = ["value", "roa", "growth", "inflow", "dividend", "size", "mom", "risk"]
COMPONENTS = dict(
    market="主板候选池等权",
    industry="行业偏离",
    **STYLES,
    residual="个股及未解释部分",
    overnight="月初隔夜与开盘缺口",
    costs="佣金、税费和滑点",
    rounding="股数取整及权益差异",
)


def demean(y, sector):
    vals = np.zeros(len(y))
    for i in np.unique(sector):
        sel = sector == i
        vals[sel] = y[sel] - np.mean(y[sel])
    return vals


def ranked(x):
    v = np.isfinite(x)
    ans = np.zeros(len(x))
    if v.sum() > 1:
        z = rankdata(x[v])
        ans[v] = (z - z.mean()) / max(z.std(), 1.0e-12)
    return ans


def corr(a, b):
    a, b = a - a.mean(), b - b.mean()
    denom = np.sqrt((a @ a) * (b @ b))
    return float((a @ b) / denom) if denom > 1.0e-10 else np.nan


def total_returns(p):
    # Corporate actions use their tradable effective day. Proceeds are included,
    # unexercised rights are not given a fictitious market value.
    with np.errstate(invalid="ignore", divide="ignore"):
        ret = (p.close[1:] * p.split[1:] + p.dividends[1:]) / p.close[:-1] - 1.0
    return np.vstack([np.full(len(p.codes), np.nan), ret])


def forward(p, t, b):
    # Buy at t open, keep all cash distributions in cash to the final close.
    shares = np.ones(len(p.codes))
    payouts = np.zeros(len(shares))
    for i in range(t + 1, b + 1):
        payouts += shares * p.dividends[i]
        shares *= p.split[i]
    with np.errstate(invalid="ignore", divide="ignore"):
        return (p.close[b] * shares + payouts) / p.opening[t] - 1


def features(p, extra, t, ret):
    pb, roa, roe, growth, adj, inflow, _, _ = p.fin[t].T
    with np.errstate(invalid="ignore", divide="ignore"):
        inflow_multiple = np.where((adj > 0) & (inflow > 0), inflow / adj, np.nan)
        yield_past = np.zeros(len(pb))
        # Prior cash payments per split-adjusted share, no lookahead.
        for j in range(t - 250, t):
            yield_past = (yield_past + p.dividends[j]) / p.split[j]
        return dict(
            value=-pb,
            roa=roa,
            roe=roe,
            growth=growth,
            inflow=inflow_multiple,
            combined=roa / pb,
            ep=extra["ep"][t],
            net=extra["ttm_cfo"][t] / extra["cap"][t],
            dividend=yield_past / p.close[t - 1],
            size=-np.log(extra["cap"][t]),
            mom=np.prod(1.0 + ret[t - 250 : t - 21], axis=0) - 1,
            risk=-np.std(ret[t - 60 : t], axis=0),
        )


def cross_sections(s, a, b, tradable=False):
    p = s.p
    ex = s.extras()
    rets = total_returns(p)
    points = schedule(p, a, b, "M")
    result = []
    obs = []
    for t, u in zip(points, np.r_[points[1:], b + 1], strict=True):
        y = forward(p, t, u - 1)
        feat = features(p, ex, t, rets)
        ids = np.flatnonzero(p.valid[t] & (p.buy[t] if tradable else True) & np.isfinite(y))
        sectors = p.sector[t, ids]
        if len(ids) < (60 if tradable else 100) or not np.all(sectors > 0):
            raise ValueError("Missing industry or coverage at " + str(p.days[t]))
        z = {key: demean(ranked(value[ids]), sectors) for key, value in feat.items()}
        complete = (
            p.day[t] <= 15
            and p.day[u - 1] >= 20
            and p.month[t] != p.month[t - 1]
            and p.days[u - 1] != "2026-12-28"
        )
        for key, value in feat.items():
            pick = np.isfinite(value[ids])
            idx = ids[pick]
            if len(idx) < 30:
                raise ValueError(key + " coverage at " + str(p.days[t]))
            ix = np.argsort(value[idx], kind="stable")
            cut = int(len(ix) * 0.2)
            rx, ry = ranked(value[idx]), ranked(y[idx])
            industry = p.sector[t, idx]
            obs.append(
                dict(
                    date=str(p.days[t]),
                    end=str(p.days[u - 1]),
                    complete=bool(complete),
                    style=key,
                    n=len(idx),
                    ic=corr(rx, ry),
                    neutral=corr(demean(rx, industry), demean(ry, industry)),
                    spread=float(100 * (y[idx[ix[-cut:]]].mean() - y[idx[ix[:cut]]].mean())),
                )
            )
        result.append(
            dict(
                t=int(t),
                end=int(u - 1),
                ids=ids,
                sector=sectors,
                stock=y,
                styles=z,
                complete=bool(complete),
            )
        )
    return result, obs


def summarize_ic(observations, segment):
    # Exclude the two clipped months when matching the partial reference run.
    def include(v):
        if not v["complete"]:
            return False
        if segment == "pre":
            return v["end"] < "2021-10-15"
        if segment == "known":
            return v["date"] > "2021-10-15"
        return True

    results = {}
    for key in STYLES:
        points = [o for o in observations if o["style"] == key and include(o)]
        results[key] = dict(
            coverage=int(np.median([r["n"] for r in points])),
            **{k: hac([r[k] for r in points]) for k in ("ic", "neutral", "spread")},
        )
    for k in ("ic", "neutral", "spread"):
        holm({i: t[k] for i, t in results.items()})
    return results


def decompose(section, p, r, styles):
    """Fit per-month sector fixed effects and rank styles for equal-weight peer returns.

    Each contribution is measured on the actual portfolio's post-fill shares.
    Split rounding, noninvested capital and share/cash accounting are not silently
    pushed into the value coefficient. Factor residuals are explicit.
    """
    t, b = section["t"], section["end"]
    ids, industry = section["ids"], section["sector"]
    ret = section["stock"]
    y = ret[ids]
    average = float(y.mean())
    dif = demean(y, industry)
    mat = np.column_stack([section["styles"][k] for k in styles])
    premia, _, rank, _ = np.linalg.lstsq(mat, dif, rcond=None)
    if rank != len(styles):
        raise ValueError("Collinear style predictors")
    q = r.hold[t - r.start - 1]
    nav = r.nav[t - r.start - 1]
    nav_end = r.nav[b - r.start]
    w = np.zeros(len(ret))
    for name, n in q.items():
        j = p.idx[name]
        w[j] = n * p.opening[t, j] / nav
    drag = float(sum(r.level[t - r.start, 1:3]) / nav)
    opening = w.sum() + r.level[t - r.start, 5] / nav
    gap = opening - 1 + drag
    industry_excess = w[ids] @ (y - dif - average)
    exposure = w[ids] @ mat
    prediction = premia * exposure
    invested = np.flatnonzero(w)
    if not np.isfinite(ret[invested]).all():
        raise ValueError("Cannot value a held security")
    gross = ret[invested] @ w[invested]
    net = nav_end / nav - 1.0
    pieces = dict(
        market=average * w.sum(),
        industry=industry_excess,
        **dict(zip(styles, prediction)),
        residual=gross - average * w.sum() - industry_excess - prediction.sum(),
        overnight=gap,
        costs=-drag,
        rounding=net - gap - gross + drag,
    )
    if abs(sum(pieces.values()) - net) > 1.0e-8:
        raise ValueError("Monthly attribution is not additive")
    return dict(
        date=str(p.days[t]),
        end=str(p.days[b]),
        state=r.decisions[next(i for i, d in enumerate(r.decisions) if d["date"] == p.days[t])]["state"],
        start_equity=nav,
        net=net,
        components=pieces,
        premia=dict(zip(styles, premia)),
        exposures=dict(zip(styles, exposure)),
        outside=float(w.sum() - w[ids].sum()),
        sector_weight={SECTORS[k]: float(w[ids][industry == k].sum()) for k in range(1, 11)},
    )


def aggregate(lines, daily_count):
    total_nav = sum(x["net"] * x["start_equity"] for x in lines)
    log_total = np.sum(np.log1p([x["net"] for x in lines]))
    if abs(log_total - np.log1p(total_nav / lines[0]["start_equity"])) > 1.0e-7:
        raise ValueError("Period accounting mismatch")
    parts = {}
    for k in lines[0]["components"]:
        series = np.array([x["components"][k] for x in lines])
        matched = np.array([np.log1p(v["net"]) / v["net"] if v["net"] != 0 else 1.0 for v in lines])
        parts[k] = dict(
            yuan=float(series @ np.array([x["start_equity"] for x in lines])),
            annual_log=float(25000 / daily_count * (series @ matched)),
            mean_test=hac(series * 1200.0),
        )
        if k in lines[0]["exposures"]:
            parts[k].update(
                exposure=float(np.mean([x["exposures"][k] for x in lines])),
                premium=hac([x["premia"][k] * 100 for x in lines]),
            )
    if abs(sum(v["yuan"] for v in parts.values()) - total_nav) > 0.01:
        raise ValueError("Attribution does not match total profit")
    state = {}
    for k in ("cold", "warm", "hot"):
        q = [x for x in lines if x["state"] == k]
        state[k] = dict(
            n=len(q),
            stock_period_yuan=float(
                sum(x["start_equity"] * (x["net"] - x["components"]["overnight"]) for x in q)
            ),
            net_yuan=float(sum(x["start_equity"] * x["net"] for x in q)),
            log_point=float(100 * sum(np.log1p(x["net"]) for x in q)),
            test=hac([100 * (x["net"] - x["components"]["market"]) for x in q]),
        )
    return dict(
        components=parts,
        total=float(total_nav),
        annual_log=float(log_total * 25000 / daily_count),
        states=state,
        outside=float(np.mean([x["outside"] for x in lines])),
        max_rounding_yuan=float(max(abs(x["components"]["rounding"] * x["start_equity"]) for x in lines)),
        sector={
            k: float(np.mean([x["sector_weight"][k] for x in lines])) for k in lines[0]["sector_weight"]
        },
    )


def build(s, group, folder):
    p = s.p
    a, b = span(p, group)
    sections, ic = cross_sections(s, a, b)
    tradable, ic_trade = cross_sections(s, a, b, tradable=True)
    table(folder / (group + "_rankIC.csv"), ic)
    table(folder / (group + "_rankIC_buyable.csv"), ic_trade)
    pieces = dict(all=summarize_ic(ic, "all"))
    if group == "main":
        for k in ["pre", "known"]:
            pieces[k] = summarize_ic(ic, k)
    stats = dict(ic=pieces, buyable_ic=summarize_ic(ic_trade, "all"))
    for size in ["legacy", "strict"]:
        r = s.run(Case(size=size), a, b, detail=True)
        main = [decompose(m, p, r, BASE_STYLE) for m in sections]
        rows = []
        for x in main:
            fixed = {i: v for i, v in x.items() if not isinstance(v, dict)}
            for name in ["components", "exposures", "premia", "sector_weight"]:
                fixed.update({name + "_" + k: v for k, v in x[name].items()})
            rows.append(fixed)
        table(folder / (group + "_" + size + "_attribution.csv"), rows)
        stats[size] = aggregate(main, len(r.nav))
        permitted = [decompose(m, p, r, BASE_STYLE) for m in tradable]
        stats[size]["buyable"] = aggregate(permitted, len(r.nav))["components"]
        for name, keys in [
            ("augmented", BASE_STYLE + ["ep", "net"]),
            ("small", ["value", "roa", "growth", "inflow"]),
        ]:
            checks = [decompose(m, p, r, keys) for m in sections]
            stats[size][name] = aggregate(checks, len(r.nav))["components"]
        if abs(stats[size]["total"] - (r.nav[-1] - r.nav[0])) > 0.01:
            raise ValueError("Attribution not reconciled to NAV")
        print(
            "bridge",
            group,
            size,
            round(stats[size]["total"]),
            round(stats[size]["max_rounding_yuan"], 2),
            {k: round(v["annual_log"], 2) for k, v in stats[size]["components"].items()},
        )
    save(folder / (group + "_factor.json"), stats)
    return stats


if __name__ == "__main__":
    import sys

    s = Research(Panel(sys.argv[1]))
    for group in sys.argv[2:]:
        build(s, group, BASE / "results")
