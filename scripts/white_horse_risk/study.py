"""Run all frozen-window comparisons. File input only, no trading API or QMT process."""

from __future__ import annotations

import csv
import sys
from dataclasses import asdict

import numpy as np

from scripts.white_horse_long.experiments import by_year, span, table
from scripts.white_horse_long.sim import Panel
from scripts.white_horse_long.stats import compare

from . import BOOKS, PREVIOUS, RESULTS, read, save
from .audit import (
    check,
    check_parent,
    events,
    extra_stats,
    loss_path,
    summarize_events,
    worst,
)
from .engine import Engine
from .rules import RULES


def lookup(group, dates):
    prior = read(PREVIOUS / (group + ".json"))
    with (PREVIOUS / (group + "_nav.csv")).open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if [x["date"] for x in rows] != dates:
        raise AssertionError("Date mismatch")
    return prior, {
        k: np.array([float(x[c]) for x in rows])
        for k, c in (("strict", "base-5-M-strict"), ("legacy", "legacy"))
    }


def window(s, label, group):
    p = s.p
    a, b = span(p, group)
    dates = [str(z) for z in p.days[a : b + 1]]
    old, series = lookup(group, dates)
    out = {"group": group, "panel": label, "start": dates[0], "end": dates[-1], "days": len(dates)}
    nav = {"date": dates}
    trades = []
    events_all = []
    switches = []
    for book in BOOKS:
        case = {}
        monthly = {}
        parent_checks = 0
        for rule in RULES:
            if (book == "legacy" and rule.reweight) or (
                label == "continuous" and rule.variant == "cfo_pos"
            ):
                continue
            r = s.run(a, b, rule, book=book, detail=True)
            err = check(r)
            val = r.stats()
            key = rule.key
            if key in ("hold", "sector1", "sector2", "cashflow"):
                parent_checks += check_parent(s, r)
            if key == "hold":
                if np.max(abs(series[book] - r.nav / r.nav[0])) > 5.01e-10:
                    raise AssertionError("Stored baseline does not match")
                if any(abs(val[k] - old[book][k]) > 1.0e-7 for k in ("cagr", "dd", "tickets", "final")):
                    raise AssertionError("Baseline summary mismatch")
                fixed = worst(r)
            info = dict(book=book, key=key)
            records = list(events(r))
            events_all.extend([{**info, **e} for e in records])
            for t, j, n, x, fee, why in r.orders:
                trades.append(
                    dict(
                        **info,
                        date=str(p.days[t]),
                        code=str(p.codes[j]),
                        qty=n,
                        fill=x,
                        fee=fee,
                        reason=why,
                    )
                )
            for e in r.flips:
                switches.append(
                    dict(
                        **info,
                        signal=str(p.days[e["signal"]]),
                        trade=str(p.days[e["at"]]),
                        reduce=e["reduce"],
                        dd=e["dd"],
                    )
                )
            high, low = worst(r)
            proof = loss_path(r, high, low)
            if abs(proof["change"] - val["dd"]) > 1e-7:
                raise AssertionError("Mismatched maximum drawdown")
            yearly = by_year(p, a, b, r.nav)
            k = book + "_" + key
            nav[k] = [f"{x:.12f}" for x in r.nav / r.nav[0]]
            monthly[key] = r.monthly().tolist()
            case[key] = dict(
                rule=asdict(rule),
                stats={**val, **extra_stats(r)},
                years=yearly,
                monthly=monthly[key],
                stops=summarize_events(records),
                max_gap=err,
                drawdown=proof,
                baseline_window=loss_path(r, *fixed),
                reference=rule.reference,
                stop_pending=[
                    dict(code=str(p.codes[e["j"]]), signal=str(p.days[e["signal"]])) for e in r.pending
                ],
            )
        relative = compare(monthly, "hold")
        alt = compare(monthly, "hold", length=12)
        for key, item in case.items():
            item["paired"] = relative[key]
            item["paired12"] = alt[key]
        out[book] = case
        out[book + "_checked"] = parent_checks
        print(group, book, len(case), len(dates), parent_checks, flush=True)
    save(RESULTS / (group + ".json"), out)
    table(RESULTS / (group + "_nav.csv"), [dict(zip(nav, x)) for x in zip(*nav.values())])
    table(RESULTS / (group + "_orders.csv"), trades)
    table(RESULTS / (group + "_events.csv"), events_all)
    if switches:
        table(RESULTS / (group + "_switch.csv"), switches)


def main():
    label, *groups = sys.argv[1:]
    s = Engine(Panel(label))
    for group in groups:
        window(s, label, group)


if __name__ == "__main__":
    main()
