"""Post-hoc execution, competition and frequency diagnostics, no broker access."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace

import numpy as np

from . import BASE, save
from .continuous import participation
from .experiments import by_year, span, table
from .sim import Case, Panel, Research, metrics
from .stats import hac


def capacity(s, a, b):
    rows = []
    for size in ("strict", "legacy"):
        for cap in (0.0, 0.005, 0.01, 0.02):
            case = Case(size=size, adv_cap=cap)
            r = s.run(case, a, b, detail=True)
            rows.append(
                dict(
                    size=size,
                    limit=100 * cap,
                    orders_limited=r.limited,
                    **r.stats(),
                    realized_peak=participation(s.p, r.trades)["max_pct"],
                )
            )
    return rows


def combined(s, a, b, cohorts):
    # Simultaneous entry, then spread reviews over the first k days each month.
    pieces = [s.run(Case(shift=k), a, b, capital=1e6 / cohorts, detail=True) for k in range(cohorts)]
    total = np.sum([r.nav for r in pieces], axis=0)
    distinct = [len(set().union(*day)) for day in zip(*(r.hold for r in pieces), strict=True)]
    if abs(total[0] - 1.0e6) > 0.001:
        raise ValueError("Different invested capital")
    report = metrics(total)
    for k in ("peak", "trough"):
        report[k] = str(s.p.days[a + report[k]])
    return dict(
        **report,
        tickets=sum(len(r.trades) for r in pieces),
        final=float(total[-1]),
        mean_n=float(np.mean(distinct)),
        max_n=max(distinct),
        years=by_year(s.p, a, b, total),
    )


def frequency(s, a, b):
    p = s.p
    out = {}
    monthly = s.states(a, b, "M", "base", 0, False)
    for freq in ("M", "W", "B", "Q"):
        case = Case(freq=freq)
        standard = s.run(case, a, b, detail=True)
        zero = s.run(replace(case, cost=0.0), a, b)
        memory = s.states(a, b, freq, "base", 0, False)
        anchored = {}
        # Only act on the frequency's scheduled dates, with the last observed
        # first-of-month state. Monthly prices and financials are not frozen here.
        by_month = {p.month[t]: tag for t, tag in monthly.items()}
        changed = 0
        for t, state in memory.items():
            tag = by_month[p.month[t]]
            changed += int(tag != state)
            seq = s.sorted_pool(t, tag, case.variant)
            anchored[t] = (t, tag, seq[:6], len(seq), case)
        same = s.run(case, a, b, overrides=anchored)
        # Also try keeping only first-of-month reviews but updating the state at
        # every session. This checks whether the persistence rule itself matters.
        daily = s.run(replace(case, daily_state=True), a, b)
        out[freq] = dict(
            standard=standard.stats(),
            zero=zero.stats(),
            monthly_state=same.stats(),
            daily_state=daily.stats(),
            reviews=len(memory),
            different=changed,
            switches=sum(
                d["state"] != u["state"] for d, u in zip(standard.decisions, standard.decisions[1:])
            ),
        )
    return out


def monthly_advantage(s, a, b):
    p = s.p
    regimes = s.states(a, b, "M", "base", 0, False)
    standard = s.run(Case(), a, b)
    rows = []
    for alt in (Case(freq="W"), Case(freq="B"), Case(n=2), Case(n=3), Case(rule="nohot")):
        other = s.run(alt, a, b)
        changes = np.diff(np.log(standard.nav)) - np.diff(np.log(other.nav))
        # Assign each day to the monthly strategy's actual market state and
        # own review date. All months, including partial references, retained.
        review_dates = list(regimes)
        edges = np.array([*review_dates, b + 1]) - a - 1
        by_month = np.add.reduceat(changes, edges[:-1]) * 100.0
        same_day = changes[edges[:-1]] * 100.0
        if abs(by_month.sum() - 100 * np.log(standard.nav[-1] / other.nav[-1])) > 1.0e-7:
            raise ValueError("Non-additive paired return")
        tags = np.array(list(regimes.values()))
        years = np.array([str(p.days[t])[:4] for t in review_dates])
        total = by_month.sum()
        rows.append(
            dict(
                other=alt.key,
                months=len(by_month),
                wins=int(sum(by_month > 0)),
                max_date=str(p.days[review_dates[int(by_month.argmax())]]),
                max_logpoint=float(by_month.max()),
                logpoint=float(total),
                review_day=float(same_day.sum()),
                other_days=float(total - same_day.sum()),
                stats=hac(by_month),
                without_top3=float(np.sort(by_month)[:-3].sum()),
                by_state={k: float(by_month[tags == k].sum()) for k in np.unique(tags)},
                by_year={k: float(by_month[years == k].sum()) for k in np.unique(years)},
            )
        )
    return rows


def first_day(s, a, b):
    # Separate later information from delayed fills of a fixed signal.
    entries = []
    for day in range(5):
        r = s.run(Case(shift=day), a, b, detail=True)
        delayed = s.run(Case(lag=day), a, b)
        decisions = Counter(t["state"] for t in r.decisions)
        entries.append(
            dict(day=day + 1, revised=r.stats(), delayed=delayed.stats(), reviews=dict(decisions))
        )
    return entries


def run(p, ranges, *, diagnostic=False):
    s = Research(p)
    out = BASE / "results"
    for group, (a, b) in ranges.items():
        rows = capacity(s, a, b)
        table(out / (group + "_liquidity.csv"), rows)
        if diagnostic:
            continue
        data = dict(
            capacity=rows,
            frequencies=frequency(s, a, b),
            calendar=first_day(s, a, b),
            blended={str(n): combined(s, a, b, n) for n in (1, 3, 5)},
            comparison=monthly_advantage(s, a, b),
        )
        if abs(data["blended"]["1"]["cagr"] - data["frequencies"]["M"]["standard"]["cagr"]) > 1.0e-8:
            raise ValueError("Single account differs")
        save(out / (group + "_implementation.json"), data)
        print(
            group,
            "0/0.5/1/2",
            [(round(x["cagr"], 2), x["orders_limited"]) for x in rows[:4]],
            "cohorts",
            [round(x["cagr"], 2) for x in data["blended"].values()],
        )


if __name__ == "__main__":
    p = Panel("recent")
    run(p, {g: span(p, g) for g in ("main", "old", "pre")})
    p = Panel("early")
    run(p, {"early": span(p, "early")})
    p = Panel("continuous")
    run(
        p,
        {"2005": (p.start, len(p.days) - 1), "2008": (p.through("2007-12-31"), len(p.days) - 1)},
        diagnostic=True,
    )
