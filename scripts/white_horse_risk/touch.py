"""Cross-check low-price signals on the same closing ledger, with no intraday execution."""

from dataclasses import replace

import numpy as np

from scripts.white_horse_long.experiments import by_year, span, table
from scripts.white_horse_long.sim import Panel

from . import RESULTS, save
from .audit import check, events, extra_stats
from .engine import Engine
from .intraday import lows
from .rules import INDEX, Execution
from .stress import influence, row
from .uncertainty import rolling, sample_paths


def archive(group, r):
    check(r)
    p = r.p
    yearly = by_year(p, r.start, r.end, r.nav)
    dd = 100 * (r.nav / np.maximum.accumulate(r.nav) - 1)
    troughs = np.minimum.reduceat(dd, np.r_[1, r.ends()[:-1] + 1])
    logs = list(events(r))
    forward = [x["after5"] for x in logs if x["after5"] is not None]
    stats = {**r.stats(), **extra_stats(r)}
    if abs(stats["dd"] - min(troughs)) > 1.0e-8:
        raise AssertionError("Lost daily drawdown")
    save(
        RESULTS / (group + "_touch_summary.json"),
        dict(
            stats=stats,
            years=yearly,
            lows=troughs.tolist(),
            forward=[sum(x > 1.0e-8 for x in forward), len(forward), float(np.mean(forward))],
        ),
    )
    table(
        RESULTS / (group + "_touch_nav.csv"),
        [
            dict(date=str(p.days[t]), nav=float(r.nav[i] / r.nav[0]), drawdown=float(dd[i]))
            for i, t in enumerate(range(r.start, r.end + 1))
        ],
    )
    table(
        RESULTS / (group + "_touch_orders.csv"),
        [
            dict(date=str(p.days[t]), code=str(p.codes[j]), qty=q, fill=f, fee=fee, reason=why)
            for t, j, q, f, fee, why in r.orders
        ],
    )
    for record, e in zip(logs, r.stops):
        record["trigger_low"] = record.pop("signal_price")
        record["signal_close"] = float(p.close[e["signal"], e["j"]])
        record["threshold_basis"] = "low"
        for k in ("streak_loss", "streak", "peak_day", "peak_ret", "trail_loss"):
            record.pop(k)
    table(RESULTS / (group + "_touch.csv"), logs)
    return stats


def main():
    p = Panel("recent")
    s = Engine(p)
    low = lows(p)
    influence(s, trigger_lows=low)
    out = {}
    near = []
    allocation = []
    for g in ("main", "pre", "old", "current", "tail"):
        a, b = span(p, g)
        rule = INDEX["half12"]
        act = s.run(a, b, rule, trigger_lows=low, detail=True)
        result = dict(stats=archive(g, act))
        for k in ("eq100", "eq80", "eq70", "target12", "target15", "target18"):
            alt = replace(INDEX[k], key=k + "_lowhalf12", half=True, loss=12)
            portfolio = s.run(a, b, alt, detail=True, trigger_lows=low)
            check(portfolio)
            allocation.append(row(portfolio, group=g, variant="base", baseline=k))
        for x in range(8, 17):
            alt = replace(rule, key="lowhalf" + str(x), loss=x)
            r = s.run(a, b, alt, trigger_lows=low)
            near.append(row(r, group=g, loss=x))
        if g in ("main", "old"):
            series = dict(hold=s.run(a, b).nav, half12=s.run(a, b, rule).nav, lowhalf12=act.nav)
            for n in (63, 126):
                result["b" + str(n)] = sample_paths(series, n)["lowhalf12"]
            if g == "main":
                result["rolling"] = rolling([str(x) for x in p.days[a : b + 1]], series)[0]["lowhalf12"]
            for key, ex in {
                "reserve": Execution(reserve=True),
                "double": Execution(cost=2.0),
                "lag": Execution(stop_lag=1),
                "date_shift": Execution(shift=1),
            }.items():
                result[key] = [row(s.run(a, b, ex=ex)), row(s.run(a, b, rule, ex=ex, trigger_lows=low))]
        out[g] = result
        print(g, result["stats"]["cagr"], result["stats"]["dd"], flush=True)
    save(RESULTS / "touch.json", out)
    table(RESULTS / "low_thresholds.csv", near)
    table(RESULTS / "low_combined.csv", allocation)
    diagnostic = {}
    for panel, groups in (("early", ("early",)), ("continuous", ("long08", "long05"))):
        px = Panel(panel)
        raw = lows(px)
        engine = Engine(px)
        for group in groups:
            left, right = span(px, group)
            result = engine.run(left, right, INDEX["half12"], trigger_lows=raw, detail=True)
            diagnostic[group] = archive(group, result)
            print(group, diagnostic[group]["cagr"], diagnostic[group]["dd"], flush=True)
    save(RESULTS / "touch_extended.json", diagnostic)


if __name__ == "__main__":
    main()
