"""Final reconciliation of the exported paths, attribution and reference ledger."""

from __future__ import annotations

from math import isclose

import numpy as np

from scripts.v2_white_horse_audit import rows

from . import BASE, job, read, save
from .experiments import GRID, span
from .sim import Case, Panel, Research

OUT = BASE / "results"


def close(x, y, atol=0.00001):
    if not isclose(float(x), float(y), abs_tol=atol, rel_tol=0.0):
        raise AssertionError(f"Mismatch {x!r} vs {y!r}")


def reconcile_book(group, case, r):
    name = group + "_" + case.size
    attribution = read(OUT / (group + "_factor.json"))[case.size]
    sector_data = (
        read(OUT / (group + "_additional.json"))["sector"][case.size]
        if group in ("early", "pre")
        else read(OUT / "implementation.json")["intervals"][group][case.size]["sector"]
    )
    positions = rows(OUT / (name + "_stocks.csv"))
    contributions = rows(OUT / (name + "_attribution.csv"))
    expected = r.nav[-1] - r.nav[0]
    close(sum(float(v["pnl"]) for v in positions), expected)
    close(sum(v["net_yuan"] for v in attribution["states"].values()), expected)
    close(sum(v["effect"] for v in sector_data), attribution["components"]["industry"]["yuan"])
    close(attribution["total"], expected)
    for model in ("components", "small", "augmented", "buyable"):
        close(sum(x["yuan"] for x in attribution[model].values()), expected)
    for m, month in zip(contributions, r.monthly(), strict=True):
        close(sum(float(v) for k, v in m.items() if k.startswith("components_")), month, 1e-10)
    for raw, t in zip(rows(OUT / (name + "_fills.csv")), r.trades, strict=True):
        if (raw["date"], raw["symbol"], int(raw["signed_shares"]), raw["state"]) != (*t[:3], t[-1]):
            raise AssertionError("Fill mismatch " + str(t))
        close(raw["price"], t[3])
        close(raw["fees"], t[4])
    ds = rows(OUT / (name + "_decisions.csv"))
    for decision, prior in zip(r.decisions, ds, strict=True):
        if not all(str(value) == prior[key] for key, value in decision.items()):
            raise AssertionError("Decision mismatch")
    return dict(
        profit=float(expected),
        positions=len(positions),
        reviews=len(contributions),
        trades=len(r.trades),
        days=len(r.nav),
        max_daily_names=r.stats()["max_n"],
    )


def verify_group(s, group):
    p = s.p
    a, b = span(p, group)
    data = read(OUT / (group + ".json"))
    dates = rows(OUT / (group + "_nav.csv"))
    if [d["date"] for d in dates] != list(p.days[a : b + 1]):
        raise AssertionError("Daily path calendar mismatch")
    worst = 0.0
    for case in GRID:
        r = s.run(case, a, b)
        ref = data["grid"][case.key]
        stats = r.stats()
        for k in ("cagr", "dd", "final", "vol", "sharpe", "turnover", "tickets", "mean_n", "fees", "div"):
            close(stats[k], ref[k])
        if stats["max_n"] > case.n:
            raise AssertionError("Too many names")
        series = np.array([float(v[case.key]) for v in dates])
        worst = max(worst, float(abs(series * 1e6 - r.nav).max()))
        if worst > 0.000501:
            raise ValueError("Stored path outside nine-decimal rounding tolerance")
        if np.max(abs(r.monthly() * 100 - np.array(data["monthlies"][case.key]))) > 1.0e-9:
            raise ValueError("Stored monthly returns mismatch")
    return dict(
        cases=len(GRID),
        days=len(dates),
        points=len(dates) * len(GRID),
        max_yuan=worst,
        first=str(p.days[a]),
        last=str(p.days[b]),
    )


def main():
    books, tests = {}, {}
    for label, groups in (
        ("early", ["early"]),
        ("recent", ["main", "old", "pre", "current", "tail"]),
        ("continuous", ["long05", "long08"]),
    ):
        s = Research(Panel(label))
        for group in groups:
            a, b = span(s.p, group)
            tests[group] = verify_group(s, group)
            print("verified", group, tests[group])
            if group in ("long05", "long08"):
                start = "2005" if group == "long05" else "2008"
                long_data = read(OUT / "continuous.json")["cases"][start]["grid"]
                other = read(OUT / (group + ".json"))
                for name, stats in long_data.items():
                    size = "legacy" if name.endswith("legacy") else "strict"
                    expected = other["legacy"] if size == "legacy" else other["grid"][name]
                    for field in ("final", "dd", "cagr", "tickets"):
                        close(expected[field], stats[field])
                continue
            for size in ("legacy", "strict"):
                case = Case(size=size)
                r = s.run(case, a, b, detail=True)
                books[group + "_" + size] = reconcile_book(group, case, r)
                if size == "legacy" and group in ("main", "current", "tail"):
                    run = job({"main": "main", "current": "through_ref", "tail": "through_dec"}[group])
                    native = np.array([float(d["total_value"]) for d in rows(run / "daily_records.csv")])
                    if np.max(abs(r.nav - native)) >= 0.01:
                        raise ValueError("Native reference mismatch")
    # The new, smaller start-date snapshot has different panel columns. Compare
    # the new 223 fills all the way back to the previous 214-fill validation.
    now = rows(job("through_ref") / "trades.csv")
    if now != rows(OUT / "original_and_extension.csv") or len(now) != 223:
        raise ValueError("Refresh changed native execution")
    out = dict(
        tests=tests,
        books=books,
        samples=sum(v["points"] for v in tests.values()),
        comparison_count=sum(v["cases"] for v in tests.values()),
        observations=len(books),
    )
    if out["comparison_count"] != 864 or out["observations"] != 12:
        raise ValueError("Incomplete study")
    save(OUT / "crosscheck.json", out)
    print("independent ledger reconciliation", out["samples"], "points", len(books), "bridges")


if __name__ == "__main__":
    main()
