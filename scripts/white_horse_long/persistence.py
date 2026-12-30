"""Incremental rank tests and paired hot-regime diagnostics beyond the main grid."""

from __future__ import annotations

from itertools import groupby

import numpy as np

from . import BASE, save
from .attribution import corr, cross_sections, demean, ranked
from .experiments import span, table
from .sim import Case, Panel, Research
from .stats import hac, holm

STYLES = ("combined", "roa", "value", "ep", "net", "growth", "risk", "dividend")
# Profitability and value are highly correlated with the composite. Include them
# in the second test to see if the quotient adds *independent* rank information.
CONTROLS = {
    "defensive": ("size", "mom", "risk", "dividend"),
    "expanded": ("size", "mom", "risk", "dividend", "value", "roa", "growth", "ep", "net"),
}


def partial(x, y, ctrl):
    z = np.column_stack((x, y))
    resid = z - ctrl @ np.linalg.lstsq(ctrl, z, rcond=None)[0]
    return corr(resid[:, 0], resid[:, 1])


def incremental(s, a, b):
    p = s.p
    sections, _ = cross_sections(s, a, b)
    data = []
    for row in sections:
        if not row["complete"]:
            continue
        styles = row["styles"]
        rets = demean(ranked(row["stock"][row["ids"]]), row["sector"])
        for key in STYLES:
            score = styles[key]
            item = dict(
                date=str(p.days[row["t"]]),
                end=str(p.days[row["end"]]),
                style=key,
                names=len(rets),
                sector_only=corr(score, rets),
            )
            for test, names in CONTROLS.items():
                control = np.column_stack([styles[v] for v in names if v != key])
                item[test] = partial(score, rets, control)
            data.append(item)
    return data


def stability(data):
    results = {}
    for segment, test in {
        "early": lambda v: v["end"] < "2016",
        "pre": lambda v: "2016" <= v["date"] and v["end"] < "2021-10-15",
        "known": lambda v: v["date"] > "2021-10-15",
        "main": lambda v: v["date"] >= "2016",
    }.items():
        out = {}
        for key in STYLES:
            rows = [v for v in data if v["style"] == key and test(v)]
            out[key] = {}
            for kind in ("sector_only", "defensive", "expanded"):
                series = np.array([v[kind] for v in rows])
                if not np.isfinite(series).all():
                    raise ValueError("Missing incremental observation")
                roll = np.convolve(series, np.ones(36) / 36, mode="valid")
                out[key][kind] = dict(
                    **hac(series),
                    rolling=len(roll),
                    positive36=int(sum(roll > 0)),
                    min36=float(min(roll)),
                    max36=float(max(roll)),
                )
        for kind in ("sector_only", "defensive", "expanded"):
            holm({key: v[kind] for key, v in out.items()})
        results[segment] = out
    return results


def heat_episodes(s, a, b):
    p = s.p
    original = s.run(Case(), a, b, detail=True)
    alternate = s.run(Case(rule="nohot"), a, b, detail=True)
    same = [d["state"] if d["state"] != "hot" else "warm" for d in original.decisions]
    if same != [d["state"] for d in alternate.decisions]:
        raise ValueError("Changing the screen must not change the market clock")
    trades = original.decisions
    delta = 100 * (np.log1p(original.monthly()) - np.log1p(alternate.monthly()))
    rows = []
    for is_hot, ids in groupby(range(len(trades)), lambda i: trades[i]["state"] == "hot"):
        group = list(ids)
        if not is_hot:
            continue
        first, last = group[0], group[-1]
        left = p.on(trades[first]["date"]) - a - 1
        right = int(original.ends()[last])

        def net(r):
            return float(100 * (r.nav[right] / r.nav[left] - 1))

        rows.append(
            dict(
                start=trades[first]["date"],
                end=str(p.days[right + a]),
                months=len(group),
                hot=net(original),
                warm=net(alternate),
                logpoint=float(delta[group].sum()),
                first_ranked=" ".join(trades[first]["selected"][:5]),
            )
        )
    contribution = sum(v["logpoint"] for v in rows)
    return dict(
        episodes=rows,
        positive=sum(v["logpoint"] > 0 for v in rows),
        months=sum(v["months"] for v in rows),
        hot_total=contribution,
        off_period=float(delta.sum() - contribution),
        total=float(delta.sum()),
        remove_best_two=float(delta.sum() - sum(sorted([v["logpoint"] for v in rows])[-2:])),
    )


def main():
    all_rows = []
    folder = BASE / "results"
    paired = {}
    for label, groups in (("early", ["early"]), ("recent", ["main", "old", "pre"])):
        s = Research(Panel(label))
        for group in groups:
            a, b = span(s.p, group)
            paired[group] = heat_episodes(s, a, b)
            table(folder / (group + "_heat.csv"), paired[group]["episodes"])
            if group in ("early", "main"):
                all_rows.extend(incremental(s, a, b))
    table(folder / "partial_rankIC.csv", all_rows)
    summary = stability(all_rows)
    save(folder / "persistence.json", dict(controls=CONTROLS, segments=summary, paired=paired))
    for key, v in summary.items():
        print(key, [(k, round(x["mean"], 4), round(x["t"], 2)) for k, x in v["combined"].items()])
    for key, v in paired.items():
        print(key, len(v["episodes"]), v["positive"], round(v["total"], 2), round(v["remove_best_two"], 2))


if __name__ == "__main__":
    main()
