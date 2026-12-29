"""Look-alike reductions and lagged threshold selection. Both are retrospective diagnostics."""

import sys
from collections import Counter, defaultdict

import numpy as np

from scripts.white_horse_long.experiments import by_year, span, table
from scripts.white_horse_long.sim import Panel, metrics

from . import RESULTS, save
from .audit import check, positions
from .engine import Engine
from .rules import INDEX
from .stress import row


def choices(baseline, reduced):
    """Use only the observed reduction calendar. All securities still held may be sampled."""
    date_counts = Counter(e["signal"] for e in reduced.stops)
    if any(e["t"] != e["signal"] + 1 for e in reduced.stops):
        raise ValueError("Placebo assumes no blocked sales in this book")
    if any(set(x) != set(y) for x, y in zip(baseline.positions, reduced.positions)):
        raise ValueError("Different underlying memberships")
    p = baseline.p
    by_day = defaultdict(list)
    for t, j, n, *_ in baseline.orders:
        by_day[t].append((j, n))
    current = {}
    pool = {}
    for t in range(baseline.start + 1, baseline.end):
        for j, n in by_day[t]:
            if n > 0:
                current[j] = t
            else:
                del current[j]
        if t in date_counts:
            pool[t] = [
                (j, entry)
                for j, entry in current.items()
                if not p.paused[t, j] and p.sell[t + 1, j] and j in positions(baseline, t + 1)
            ]
    return date_counts, pool


def sample(date_counts, pool, rng):
    # Reject a calendar that cannot be completed while respecting the one-cut limit.
    used = set()
    shifts = set()
    for t, eligible in pool.items():
        options = [x for x in eligible if x not in used]
        n = date_counts[t]
        if len(options) < n:
            return None
        for k in rng.choice(len(options), size=n, replace=False):
            pair = options[k]
            used.add(pair)
            shifts.add((t, pair[0]))
    return shifts


def placebo(s, group, draws=1000):
    a, b = span(s.p, group)
    rule = INDEX["half12"]
    baseline = s.run(a, b, detail=True)
    tested = s.run(a, b, rule, detail=True)
    agenda, pool = choices(baseline, tested)
    real = {(e["signal"], e["j"]) for e in tested.stops}
    replay = s.run(a, b, rule, prescribed=real)
    if not np.array_equal(tested.nav, replay.nav):
        raise AssertionError("Mismatch on actual dates")
    control = s.run(a, b, rule, prescribed=set())
    if not np.array_equal(control.nav, baseline.nav):
        raise AssertionError("Mismatch on null dates")
    rows = []
    rng = np.random.default_rng(20261229)
    tries = 0
    while len(rows) < draws:
        tries += 1
        if tries > draws * 10:
            raise RuntimeError("Too many infeasible draws")
        mask = sample(agenda, pool, rng)
        if mask is None:
            continue
        audit = len(rows) % 100 == 0
        r = s.run(a, b, rule, prescribed=mask, detail=audit)
        if {(e["signal"], e["j"]) for e in r.stops} != mask:
            raise AssertionError("Unmatched dates")
        if audit:
            check(r)
        rows.append(row(r, group=group, run=len(rows) + 1, matching=len(real & mask)))
    table(RESULTS / ("placebo_" + group + ".csv"), rows)
    m = row(tested)
    out = dict(n=len(rows), tries=tries, events=len(real), days=len(agenda), observed=m, seed=20261229)
    for stat in ["cagr", "dd", "calmar", "invested", "largest"]:
        x = np.array([q[stat] for q in rows])
        out[stat] = dict(
            p05=float(np.quantile(x, 0.05)),
            median=float(np.median(x)),
            p95=float(np.quantile(x, 0.95)),
            better=int(sum(x >= m[stat])),
        )
    out["joint"] = sum(x["cagr"] >= m["cagr"] and x["dd"] >= m["dd"] for x in rows)
    save(RESULTS / ("placebo_" + group + ".json"), out)
    print(group, "matched", out["cagr"], out["dd"], out["joint"], flush=True)


def lagged(s):
    """Freeze a decision for each new position during year Y using the four completed years before Y."""
    p = s.p
    a, b = span(p, "main")
    menu = [0, 5, 8, 10, 12, 15]
    models = {x: s.run(a, b, INDEX["half" + str(x)] if x else INDEX["hold"]) for x in menu}
    folds = []
    choices = {}
    for year in range(2020, 2027):
        start = p.through(f"{year - 5}-12-31")
        end = p.through(f"{year - 1}-12-31")
        if start < a or end >= b:
            raise ValueError("Calendar coverage")
        score = {q: metrics(r.nav[start - a : end - a + 1])["calmar"] for q, r in models.items()}
        choice = max(menu, key=score.get)
        choices[year] = choice
        folds.append(
            dict(
                test=year,
                train_start=str(p.days[start]),
                last_training_close=str(p.days[end]),
                choice=choice,
                calmar=score[choice],
            )
        )
    c = p.through("2019-12-31")
    data = {}
    for name, opt in (("hold", None), ("half12", None), ("adaptive", choices)):
        case = INDEX["half12" if opt else name]
        r = s.run(c, b, case, annual_limits=opt, detail=True)
        check(r)
        data[name] = row(r)
        y = by_year(p, c, b, r.nav)
        for x in folds:
            x[name] = y[str(x["test"])]
    save(RESULTS / "lagged.json", dict(start=str(p.days[c]), end=str(p.days[b]), summary=data, folds=folds))
    table(RESULTS / "lagged.csv", folds)
    print("lagged", choices, {k: round(v["cagr"], 2) for k, v in data.items()}, flush=True)


if __name__ == "__main__":
    s = Engine(Panel("recent"))
    for mode in sys.argv[1:] or ["lagged", "main", "old"]:
        if mode == "lagged":
            lagged(s)
        else:
            placebo(s, mode)
