"""Cross-sectional and conditional tests, separately from portfolio returns."""

import numpy as np
import pandas as pd
from audit_stats import blocks
from common import END, OUT, PRE, START, export, read_json
from events import HAIRCUT, RATIO, SWAP_DATE, SWAP_FROM, SWAP_TO
from market import Market
from quantradar2.dynamic_prepared import qmt
from reconcile import audit, repair
from rules import select_stocks
from scipy.stats import rankdata
from sectors import add_groups

FACTOR = {
    "dy": 1,
    "pe": -1,
    "q_roe": 1,
    "q_revenue": 1,
    "q_growth": 1,
    "q_parent": 1,
    "peg": -1,
    "cf_profit": 1,
    "mom": 1,
    "mv": -1,
    "ttm_growth": 1,
}


def future(m, idx, j, k):
    """Open to open, with splits and distributions credited, no round-trip fee."""
    shares = np.ones(len(idx))
    cash = np.zeros(len(idx))
    entry = m.op[idx, j]
    ids = idx.copy()
    valid = m.canbuy[idx, j].copy()
    for t in range(j + 1, k + 1):
        if t in m.actions:
            cash += shares * m.ex[ids, t]
            shares *= 1 + m.split[ids, t]
        if m.days[t] == SWAP_DATE:
            exchange = ids == m.ids[SWAP_FROM]
            ids[exchange] = m.ids[SWAP_TO]
            shares[exchange] *= RATIO
        if m.days[t] in HAIRCUT:
            shares[ids == m.ids[HAIRCUT[m.days[t]]]] = 0.0
    return np.where(valid, (cash + shares * m.op[ids, k]) / entry - 1, np.nan), ~m.able[ids, k]


def factor_metrics(panel, timeframe, day, label):
    out = []
    r = panel.fwd.to_numpy()
    for name, direction in FACTOR.items():
        x = panel[name].to_numpy() * direction
        cond = np.isfinite(r) & np.isfinite(x)
        if name == "peg":
            cond &= x < 0
        n = cond.sum()
        if n < 8:
            continue
        signal = x[cond]
        real = r[cond]
        if np.std(signal) < 1e-9 or np.std(real) < 1e-9:
            continue
        rank = rankdata(signal)
        y = rankdata(real)
        ic = np.corrcoef(rank, y)[0, 1]
        bins = np.minimum(4, ((rank - 1) * 5 / n).astype(int))
        quint = [float(real[bins == g].mean()) if np.any(bins == g) else np.nan for g in range(5)]
        out.append(
            {
                "period": timeframe,
                "d": day,
                "sample": label,
                "factor": name,
                "n": int(n),
                "ic": ic,
                "spread": quint[4] - quint[0],
                "q1": quint[0],
                "q2": quint[1],
                "q3": quint[2],
                "q4": quint[3],
                "q5": quint[4],
            }
        )
    return out


def summarize(raw, metric, group):
    out = []
    for keys, df in raw.groupby(group):
        r = df[metric].dropna().to_numpy()
        if not len(r):
            continue
        ii = blocks(len(r), 3, 5000)
        mean = r[ii].mean(axis=1)
        out.append(
            dict(
                **dict(zip(group, keys)),
                months=len(r),
                mean_n=df.n.mean(),
                mean=r.mean(),
                median=np.median(r),
                positive=(r > 0).mean(),
                low=np.quantile(mean, 0.025),
                high=np.quantile(mean, 0.975),
            )
        )
    return pd.DataFrame(out)


def factor_tests(m):
    from ledger import fast_data

    fast_data(m)
    df = pd.read_pickle(OUT / "panel.pkl")
    panels = add_groups(df)
    report = []
    ic = []
    gates = []
    reference = []
    hold = []
    fit = []
    frictions = []
    x = repair(m)
    _a, b, _z, portfolio = audit(m, x, False)
    native = read_json(OUT / "native/base/selection_audit.json")
    actual = {item["date"]: {qmt(s) for s in item["after"]} for item in native if item["pool"]}
    buys = {(t.d, t.sym) for t in b.itertuples()}
    for period, lo, hi in [("main", START, END), ("earlier", PRE, "2021-10-14")]:
        month = m.months(lo, hi)
        for n, j in enumerate(month):
            d = m.days[j]
            h = panels[d].copy()
            qualify = select_stocks(h, "base")
            h = h.sort_values(["dy", "sym"], ascending=[False, True], kind="stable")
            h["rdy"] = np.arange(1, len(h) + 1)
            paid = int((h.dy > 0).sum())
            high = h.rdy <= int(0.1 * paid)
            valid = h.pe.gt(0) & h.pe.lt(25)
            earn = h.q_growth > 11
            lower = h.peg > 0.08
            upper = h.peg < 1.9
            flags = [high, valid, h.q_roe > 3, h.q_revenue > 5, earn, lower, upper]
            joint = np.logical_and.reduce(flags)
            assert set(h.sym[joint]) == set(qualify.sym)
            alt = select_stocks(h, "parent_dual")
            base_set = set(qualify.sym[:10])
            stats0 = [int(np.logical_and.reduce(flags[:t]).sum()) for t in range(1, len(flags) + 1)]
            row = dict(
                period=period,
                d=d,
                eligible=len(h),
                payers=paid,
                **dict(
                    zip(("top10pct", "pe", "qroe", "revenue", "growth", "floor", "ceiling"), stats0)
                ),
                base_n=len(base_set),
                dual_n=len(alt[:10]),
                divergent_growth=int((qualify[:10].q_parent <= 11).sum()),
                changed_dual=len(base_set - set(alt.sym[:10])),
                short=int(len(qualify) < 10),
                changed_ceiling=len(base_set - set(select_stocks(h, "no_peg_ceiling").sym[:10])),
                changed_floor=len(base_set - set(select_stocks(h, "no_peg_floor").sym[:10])),
                changed_growth=len(base_set - set(select_stocks(h, "no_growth").sym[:10])),
            )
            report.append(row)
            if period == "main":
                exp = set(portfolio[d])
                ans = actual[d]
                fit.append(
                    {
                        "d": d,
                        "target": len(exp),
                        "rebuilt": len(ans),
                        "overlap": len(exp & ans),
                        "missing": ",".join(sorted(exp - ans)),
                        "extra": ",".join(sorted(ans - exp)),
                    }
                )
                for name in (
                    "base",
                    "whole_pool",
                    "low_pe",
                    "low_peg",
                    "quality_rank",
                    "one_year",
                    "raw_dps",
                    "adj_dps",
                    "lagged_growth",
                    "peg_parent",
                ):
                    p = select_stocks(h, name).head(10)
                    hold.append(
                        {
                            "d": d,
                            "rule": name,
                            "n_selected": len(p),
                            "n_target": len(exp),
                            "common": len(set(p.sym) & exp),
                        }
                    )
                pick = h[h.sym.isin(exp)].copy()
                pick["bought"] = [(d, s) in buys for s in pick.sym]
                pick["rebuilt"] = pick.sym.isin(ans)
                pick["paid_rank_pct"] = pick.rdy / paid
                pick["gate"] = pick.sym.isin(set(qualify.sym))
                reference.append(
                    pick[
                        [
                            "d",
                            "asof",
                            "sym",
                            "bought",
                            "rebuilt",
                            "gate",
                            "paid_rank_pct",
                            "report",
                            "publication",
                            "q_roe",
                            "q_growth",
                            "q_parent",
                            "q_revenue",
                            "pe",
                            "peg",
                            "dy",
                            "ann_yield",
                            "quality",
                            "cf_profit",
                            "mv",
                        ]
                    ]
                )
            if n + 1 >= len(month):
                continue
            k = month[n + 1]
            h["fwd"], h["not_tradable_exit"] = future(m, h.idx.to_numpy(dtype=int), j, k)
            for label, sample in [
                ("all", h),
                ("high_div", h[high]),
                ("qualified", h[joint]),
                ("high_div_exit_clear", h[high & ~h.not_tradable_exit]),
            ]:
                ic.extend(factor_metrics(sample, period, d, label))
                frictions.append(
                    {
                        "period": period,
                        "d": d,
                        "sample": label,
                        "selected": len(sample),
                        "priced": int(sample.fwd.notna().sum()),
                        "blocked_exit": int((sample.not_tradable_exit & sample.fwd.notna()).sum()),
                    }
                )
            other = high & valid & (h.q_roe > 3) & (h.q_revenue > 5) & earn
            tests = {
                "ROE": (
                    high & valid & (h.q_revenue > 5) & earn & lower & upper & h.q_roe.notna(),
                    h.q_roe > 3,
                ),
                "Revenue": (
                    high & valid & (h.q_roe > 3) & earn & lower & upper & h.q_revenue.notna(),
                    h.q_revenue > 5,
                ),
                "Growth": (high & valid & (h.q_roe > 3) & (h.q_revenue > 5) & lower & upper, earn),
                "Floor": (other & upper, lower),
                "Ceiling": (other & lower, upper),
                "Parent": (joint & h.q_parent.notna(), h.q_parent > 11),
                "MA": (joint & h.mom.notna(), h.mom >= h.mom.quantile(0.20)),
                "PEG": (other, lower & upper),
                "PE": (
                    high & h.pe.gt(0) & (h.q_roe > 3) & (h.q_revenue > 5) & earn & lower & upper,
                    h.pe < 25,
                ),
            }
            for name, (pool, passing) in tests.items():
                ok = h[pool & passing].fwd.dropna()
                fail = h[pool & ~passing].fwd.dropna()
                gates.append(
                    {
                        "period": period,
                        "d": d,
                        "factor": name,
                        "n": len(ok) + len(fail),
                        "passed": len(ok),
                        "excluded": len(fail),
                        "mean_pass": ok.mean(),
                        "mean_fail": fail.mean(),
                        "spread": ok.mean() - fail.mean(),
                    }
                )
    ic = pd.DataFrame(ic)
    g = pd.DataFrame(gates)
    info = summarize(ic, "ic", ["period", "sample", "factor"])
    info = info.merge(
        ic.groupby(["period", "sample", "factor"])[["q1", "q2", "q3", "q4", "q5", "spread"]]
        .mean()
        .reset_index(),
        on=["period", "sample", "factor"],
    )
    gateinfo = summarize(g, "spread", ["period", "factor"])
    fit = pd.DataFrame(fit)
    hold = pd.DataFrame(hold)
    export(info, "factor_ic")
    export(ic, "ic_months")
    export(g, "gate_months")
    export(gateinfo, "gate_summary")
    export(pd.DataFrame(report), "funnel")
    export(pd.DataFrame(frictions), "factor_liquidity")
    export(pd.concat(reference), "reference_factors")
    export(fit, "position_match")
    export(hold.groupby("rule").sum(numeric_only=True).reset_index(), "rank_match")
    print("fit", fit.overlap.sum(), fit.target.sum(), fit.rebuilt.sum())
    print(
        info[(info["sample"] == "high_div") & (info.period == "main")][
            ["factor", "mean", "low", "high", "spread"]
        ]
        .round(4)
        .to_string(index=False)
    )
    print(
        pd.DataFrame(report)
        .groupby("period")[
            ["short", "changed_dual", "changed_ceiling", "changed_floor", "changed_growth"]
        ]
        .sum()
        .to_string()
    )


if __name__ == "__main__":
    factor_tests(Market())
