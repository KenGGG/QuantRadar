"""Matched comparisons of the additional parent-profit gate. All tests are retrospective."""

import numpy as np
import pandas as pd
from audit_stats import account, daily_returns, trial
from common import CASH, END, OUT, PRE, START, export
from ledger import fast_data, scenario
from market import Market
from quantradar2.dynamic_prepared import qmt
from rules import select_stocks
from sectors import add_groups
from verify import read_orders


def attribution(m):
    """Daily by-name mark to market. Includes open positions and cash distributions."""

    def money(case):
        root = OUT / "native" / case
        t = read_orders(root)
        x = pd.read_csv(root / "daily_positions.csv")
        e = pd.read_csv(root / "dividend_split_events.csv")
        a = pd.read_csv(root / "daily_records.csv")
        account = a.set_index(a.date.str[:10]).total_value.rename_axis("d")

        def wide(data, field):
            return (
                data.pivot_table(index="d", columns="sym", values=field, aggfunc="sum")
                .reindex(account.index)
                .fillna(0.0)
            )

        v = wide(x.assign(d=x.date.str[:10], sym=x.code.map(qmt)), "value")
        cost = wide(
            t.assign(
                money=t.qty * t.px * np.where(t.side == "BUY", -1, 1) - t.commission - t.stamp
            ),
            "money",
        )
        bonus = wide(e.assign(d=e.strategy_time.str[:10], sym=e.code.map(qmt)), "cash_in")
        y = (
            v
            - v.shift().fillna(0.0)
            + cost.reindex(columns=v.columns, fill_value=0.0)
            + bonus.reindex(columns=v.columns, fill_value=0.0)
        )
        np.testing.assert_allclose(
            y.sum(axis=1), account - account.shift().fillna(CASH), atol=1.0e-3, rtol=0
        )
        w = v.div(account, axis=0)
        by_sector = w.T.groupby({s: m.sectors[m.ids[s]] for s in w}).sum().T
        export(by_sector.reset_index(), case + "_sector")
        # Geometrically linked contribution, allocated over individual calendar months.
        begin = account.shift(1).fillna(CASH).groupby(account.index.str[:7]).first()
        contributions = y.groupby(y.index.str[:7]).sum().div(begin, axis=0)
        return y.sum(), contributions

    b, c1 = money("base")
    p, c2 = money("parent_dual")
    full = pd.concat([b.rename("base"), p.rename("dual")], axis=1).fillna(0.0)
    full["difference"] = full.dual - full.base
    full["industry"] = [m.sectors[m.ids[s]] for s in full.index]
    signed = c2.subtract(c1, fill_value=0.0)
    full["july2024_pp"] = signed.loc["2024-07"] * 100
    full = full.sort_values("difference", ascending=False).rename_axis("sym").reset_index()
    export(full, "dual_attribution")
    export(signed.reset_index(), "dual_monthly_contributions")
    assert (
        abs(
            full.difference.sum()
            - (account("main_parent_dual").iloc[-1] - account("main_base").iloc[-1])
        )
        < 0.01
    )
    print("best", full.nlargest(3, "difference").round(3).to_string(index=False))
    print("July 2024", full.nlargest(4, "july2024_pp").round(3).to_string(index=False))
    return full


def leave_month(period):
    prices = pd.concat(
        [account(period + "_" + c).rename(c) for c in ["base", "parent_dual"]], axis=1
    )
    g = prices / prices.shift().fillna(CASH)
    a = []
    for mo, chunk in g.groupby(g.index.str[:7]):
        less = g.drop(chunk.index)
        ann = less.prod() ** (250 / len(less)) - 1
        months = chunk.prod() - 1
        a.append(
            {
                "period": period,
                "excluded": mo,
                "base_month": months.base,
                "dual_month": months.parent_dual,
                "difference": months.parent_dual - months.base,
                "base_ex": ann.base,
                "dual_ex": ann.parent_dual,
                "delta": ann.parent_dual - ann.base,
            }
        )
    return a


def alternative(m, panels, full):
    # The unmodified list is the control. Cutoffs are checks, not an optimizer.
    ranks = {}
    thresholds = [None, 0, 5, 8, 10, 11, 12, 15, 20]
    for spec in [
        "base",
        "literal",
        "strict_exit",
        "whole_pool",
        "platform",
        "no_exit",
        "yield12",
        "raw_dps",
        "lagged_growth",
        "strict10_fill",
    ]:
        for limit in thresholds if spec == "base" else [None, 11]:
            ranks[(spec, limit)] = {}
        for d, h in panels.items():
            selected = select_stocks(h, spec)
            for limit in thresholds if spec == "base" else [None, 11]:
                f = selected if limit is None else selected[selected.q_parent > limit]
                ranks[(spec, limit)][d] = f.idx.astype(int).tolist()[:25]
    variants = []
    names = []
    months = []
    watched = list(
        dict.fromkeys(
            full.nlargest(3, "difference").sym.tolist()
            + full.nsmallest(3, "difference").sym.tolist()
            + full.nlargest(2, "july2024_pp").sym.tolist()
        )
    )
    control = 0
    for period, start, end in [("main", START, END), ("earlier", PRE, "2021-10-14")]:
        months.extend(leave_month(period))
        for (spec, limit), g in ranks.items():
            result = scenario(m, g, spec, start, end)
            z = result["stats"]
            if limit is None:
                control = z["annual"]
                assert abs(control - trial(period + "_" + spec)["stats"]["annual"]) < 1e-10
            if spec == "base" and limit == 11:
                assert abs(z["annual"] - trial(period + "_parent_dual")["stats"]["annual"]) < 1e-10
            variants.append(
                dict(
                    added_parent=limit if limit is not None else "off",
                    delta=z["annual"] - control,
                    **z,
                )
            )
        for sym in watched:
            b, p = [
                scenario(m, ranks[("base", limit)], "base", start, end, symbol_exclude=m.ids[sym])[
                    "stats"
                ]
                for limit in [None, 11]
            ]
            names.append(
                {
                    "period": period,
                    "excluded": sym,
                    "base": b["annual"],
                    "dual": p["annual"],
                    "delta": p["annual"] - b["annual"],
                    "base_dd": b["dd"],
                    "dual_dd": p["dd"],
                }
            )
    export(pd.DataFrame(variants), "dual_variants")
    export(pd.DataFrame(names), "dual_leave_stock")
    export(pd.DataFrame(months), "dual_leave_month")


def cash_match(m):
    # Exposure-normalized diagnostic using the stock weight known at the prior close.
    # Matching scales both portfolios down to the smaller prior-close weight each day.
    all_rows = []
    for period in ["main", "earlier"]:
        for case in ["parent_dual", "n20", "cap2", "no_mom_parent", "n15", "yield15", "dual_wide"]:

            def pieces(c, period=period):
                t = trial(period + "_" + c)["account"].set_index("d")
                return daily_returns(t["eq"]), (1 - t.cash / t["eq"]).shift().fillna(1.0)

            r1, w1 = pieces("base")
            r2, w2 = pieces(case)
            w = np.minimum(w1, w2)

            def risk(r, weight, w=w):
                index = (1 + r * w / weight.replace(0, np.nan)).fillna(1.0).cumprod()
                return index.iloc[-1] ** (250 / len(index)) - 1, (
                    index / index.cummax().clip(lower=1) - 1
                ).min()

            y0, d0 = risk(r1, w1)
            y1, d1 = risk(r2, w2)
            all_rows.append(
                {
                    "period": period,
                    "case": case,
                    "avg_weight": w.mean(),
                    "base": y0,
                    "test": y1,
                    "delta": y1 - y0,
                    "base_dd": d0,
                    "test_dd": d1,
                }
            )
    export(pd.DataFrame(all_rows), "diagnostic_exposure")


if __name__ == "__main__":
    m = fast_data(Market())
    panels = add_groups(pd.read_pickle(OUT / "panel.pkl"))
    full = attribution(m)
    alternative(m, panels, full)
    cash_match(m)
