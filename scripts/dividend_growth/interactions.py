"""Factor interactions, stable ticker-priority controls, and trade participation."""

from math import factorial

import numpy as np
import pandas as pd
from audit_stats import trial
from common import END, OUT, PRE, START, export
from ledger import fast_data, scenario
from market import Market
from rules import select_stocks

FACTORS = ["pe_cap", "roe", "revenue", "growth", "peg"]
PERIODS = [("main", START, END), ("earlier", PRE, "2021-10-14")]
# Mask 0 still requires positive PE, so there is no named control for it.
OVERLAP = {
    1: "yield_pe",
    3: "no_growth_set",
    7: "no_both",
    15: "no_peg",
    23: "no_growth",
    27: "no_revenue",
    29: "no_roe",
    30: "no_pe",
    31: "base",
}


def decompose(values):
    """Shapley values for every permutation of the five gates."""
    n = len(FACTORS)
    result = {}
    for i, name in enumerate(FACTORS):
        bit = 1 << i
        contribution = 0.0
        for mask, v in values.items():
            if mask & bit:
                continue
            k = mask.bit_count()
            w = factorial(k) * factorial(n - k - 1) / factorial(n)
            contribution += w * (values[mask | bit] - v)
        result[name] = contribution
    np.testing.assert_allclose(sum(result.values()), values[(1 << n) - 1] - values[0], atol=1e-11)
    return result


def gates(m, panels):
    g = {mask: {} for mask in range(32)}
    for d, h in panels.items():
        x = h[h.dy > 0].sort_values(["dy", "sym"], ascending=[False, True])
        x = x.iloc[: int(len(x) * 0.1)]
        x = x[x.pe > 0]
        flags = [
            x.pe < 25,
            x.q_roe > 3,
            x.q_revenue > 5,
            x.q_growth > 11,
            (x.peg > 0.08) & (x.peg < 1.9),
        ]
        flags = sum((1 << i) * f.to_numpy().astype("int32") for i, f in enumerate(flags))
        ids = x.idx.to_numpy(dtype=int)
        for mask, ranked in g.items():
            ranked[d] = ids[(flags & mask) == mask][:25].tolist()
    rows = []
    summary = []
    for period, lo, hi in PERIODS:
        out = {}
        for mask, q in g.items():
            t = scenario(m, q, "base", lo, hi)["stats"]
            if mask in OVERLAP:
                match = trial(period + "_" + OVERLAP[mask])["stats"]
                assert abs(match["annual"] - t["annual"]) < 1.0e-10
            out[mask] = t
            rows.append(
                dict(
                    mask=mask,
                    active="+".join(f for i, f in enumerate(FACTORS) if mask & (1 << i)) or "none",
                    control=OVERLAP.get(mask),
                    **t,
                )
            )
        for metric in ["annual", "avg_cash", "dd", "turnover"]:
            values = {mask: t[metric] for mask, t in out.items()}
            summary.append(
                dict(
                    period=period,
                    metric=metric,
                    initial=values[0],
                    final=values[31],
                    **decompose(values),
                )
            )
    export(pd.DataFrame(rows), "gate_combinations")
    export(pd.DataFrame(summary), "shapley")
    print(
        pd.DataFrame(summary).query("metric=='annual'").round(4).to_string(index=False), flush=True
    )


def priorities(m, panels, replicates=400):
    # A fixed random key per security reduces churn vs resampling on every date.
    # Each run still uses the same time-varying qualified list and all trading rules.
    available = {d: select_stocks(h, "base").idx.to_numpy(dtype=int) for d, h in panels.items()}
    rows = []
    for run in range(replicates):
        priority = np.random.default_rng(17003 + run).random(len(m.syms))
        ranking = {d: ix[np.argsort(priority[ix])[:25]].tolist() for d, ix in available.items()}
        for period, lo, hi in PERIODS:
            t = scenario(m, ranking, "base", lo, hi)["stats"]
            rows.append(dict(rep=run, seed=17003 + run, **t))
    a = pd.DataFrame(rows)
    export(a, "priority_controls")
    result = []
    for period, g in a.groupby("period"):
        base = trial(period + "_base")["stats"]
        for name in ["annual", "dd", "turnover", "avg_cash", "ntrades"]:
            v = g[name]
            result.append(
                {
                    "period": period,
                    "metric": name,
                    "n": len(v),
                    "baseline": base[name],
                    "percentile": (v < base[name]).mean(),
                    "low": v.quantile(0.05),
                    "median": v.median(),
                    "high": v.quantile(0.95),
                }
            )
    info = pd.DataFrame(result)
    print(info.query("metric=='annual'").round(4).to_string(index=False), flush=True)
    export(info, "priority_summary")


def flow(m):
    rows = []
    for label in ["roster_reference", "main_base", "main_parent_dual"]:
        t = trial(label)["orders"]
        for item in t.itertuples():
            j = m.dmap[item.d]
            i = m.ids[item.sym]
            v = m.turn[i, j - 20 : j]
            rows.append(
                {
                    "case": label,
                    "d": item.d,
                    "sym": item.sym,
                    "side": item.side,
                    "notional": item.amt,
                    "fraction_of_20d_average": item.amt / v.mean() if v.mean() > 0 else None,
                    "fraction_of_day_qty": item.qty / m.vol[i, j],
                }
            )
    export(pd.DataFrame(rows), "participation")


if __name__ == "__main__":
    m = fast_data(Market())
    panels = {d: h.assign(code=h.sym) for d, h in pd.read_pickle(OUT / "panel.pkl").groupby("d")}
    flow(m)
    gates(m, panels)
    priorities(m, panels)
