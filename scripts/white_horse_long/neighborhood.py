"""Post-hoc one-input sensitivity around the reference market thermometer."""

from __future__ import annotations

from collections import Counter
from itertools import product

import numpy as np

from . import BASE, save
from .experiments import span, table
from .sim import Case, Panel, Research, schedule
from .stats import compare

COLD = (10, 15, 18, 19, 20, 21, 22, 25, 30)
HOT = (75, 80, 85, 88, 89, 90, 91, 92, 95)
CENTRE = "20/90"


def orders(s, a, b, cold=20, hot=90, length=220, smooth=5, rebound=20):
    state = "warm"
    candidate = Case()
    result = {}
    for t in schedule(s.p, a, b, "M"):
        x = s.p.csi[t - length : t]
        if len(x) != length or not np.all(x > 0):
            raise ValueError("Insufficient index prices")
        low, high = float(x.min()), float(x.max())
        height = (sum(x[-smooth:]) / smooth - low) / (high - low) if high > low else 0.5
        if height < cold / 100.0:
            state = "cold"
        elif height > hot / 100.0:
            state = "hot"
        elif x[-60:].max() / low > 1 + rebound / 100.0:
            state = "warm"
        seq = s.sorted_pool(t, state, "base")
        result[t] = (t, state, seq[:6], len(seq), candidate)
    return result


def explore(s, group):
    a, b = span(s.p, group)
    configs = {f"{x}/{y}": dict(cold=x, hot=y) for x, y in product(COLD, HOT)}
    for variable, levels in [
        ("length", (180, 200, 210, 215, 219, 221, 225, 230, 240, 250)),
        ("smooth", (1, 3, 4, 6, 7, 10, 20)),
        ("rebound", (10, 15, 18, 19, 21, 22, 25, 30)),
    ]:
        for value in levels:
            configs[variable + str(value)] = {variable: value}
    anchor = s.reviews(a, b, Case())
    if orders(s, a, b) != anchor:
        raise AssertionError("Different reference schedule")
    rows, monthly = {}, {}
    for name, config in configs.items():
        reviews = orders(s, a, b, **config)
        r = s.run(Case(), a, b, overrides=reviews)
        monthly[name] = r.monthly()
        tags = Counter(x[1] for x in reviews.values())
        changed = sum(x[1] != anchor[t][1] for t, x in reviews.items())
        stats = r.stats()
        rows[name] = dict(
            config=name,
            **config,
            cagr=stats["cagr"],
            dd=stats["dd"],
            sharpe=stats["sharpe"],
            tickets=stats["tickets"],
            cold_months=tags["cold"],
            warm_months=tags["warm"],
            hot_months=tags["hot"],
            changed=changed,
        )
    tests = compare(monthly, CENTRE)
    for name, row in rows.items():
        row.update(tests[name])
    local = {}
    for radius in (1, 2):
        sub = [
            rows[f"{i}/{j}"] for i in COLD for j in HOT if abs(i - 20) <= radius and abs(j - 90) <= radius
        ]
        x = [v["cagr"] for v in sub]
        local[str(radius)] = dict(
            count=len(x),
            median=float(np.median(x)),
            low=min(x),
            high=max(x),
            switch_max=max(v["changed"] for v in sub),
            unchanged=sum(v["changed"] == 0 for v in sub),
        )
    print(group, "neighbourhood", local)
    table(BASE / "results" / (group + "_thresholds.csv"), list(rows.values()))
    return dict(rows=rows, local=local)


if __name__ == "__main__":
    study = {}
    for label, groups in (
        ("recent", ["main", "old", "pre", "tail", "current"]),
        ("early", ["early"]),
        ("continuous", ["long05", "long08"]),
    ):
        engine = Research(Panel(label))
        for group in groups:
            study[group] = explore(engine, group)
    save(BASE / "results" / "thresholds.json", dict(rows=COLD, cols=HOT, results=study))
