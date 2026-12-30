"""Post-hoc checks: compounded negative runs, exposure budgets, and actual stop crossings."""

from dataclasses import replace

import numpy as np

from scripts.white_horse_long.experiments import span, table
from scripts.white_horse_long.sim import Panel

from . import RESULTS, save
from .audit import check, events, future, summarize_events
from .engine import Engine
from .rules import INDEX, Rule
from .stress import benchmark, row


def extensions():
    for n in (2, 3, 5):
        for loss in (0, 5, 8, 10, 12, 15):
            for half in (False, True):
                yield Rule(
                    f"run{n}_{loss}" + ("_half" if half else ""),
                    f"连跌至少{n}天"
                    + (f"且这一串跌幅达{loss}%" if loss else "")
                    + ("减半" if half else "清仓"),
                    "连跌累计",
                    streak=n,
                    run_loss=loss,
                    half=half,
                )


def runs(s):
    rows = []
    signals = []
    for g in ("main", "pre", "old", "current"):
        a, b = span(s.p, g)
        menu = [INDEX["hold"], *extensions()]
        data = []
        for rule in menu:
            r = s.run(a, b, rule, detail=True)
            check(r)
            logs = list(events(r))
            if g == "main":
                signals.extend([dict(key=rule.key, **e) for e in logs])
            values = summarize_events(logs)
            after = values.get("after5", {})
            data.append(
                row(
                    r,
                    group=g,
                    name=rule.name,
                    minimum=rule.streak,
                    cum_loss=rule.run_loss,
                    half=rule.half,
                    positive_at_exit=sum(x["exit_ret"] > 0 for x in logs),
                    after5_n=after.get("n", 0),
                    after5_gain=after.get("positive", 0),
                    after5_mean=after.get("mean"),
                )
            )
        rows.extend(benchmark(data))
    table(RESULTS / "streaks.csv", rows)
    table(RESULTS / "streak_events.csv", signals)


def combined(s):
    out = []
    for g in ("main", "pre", "old", "current", "tail"):
        a, b = span(s.p, g)
        for variant in ("base", "cfo_pos"):
            for k in ("eq100", "eq90", "eq80", "eq75", "eq70", "target12", "target15", "target18"):
                x = INDEX.get(k, Rule("eq75", "月初等权75%", "固定仓位", equal=75))
                ref = replace(x, variant=variant)
                rule = replace(ref, key=k + "_half12", loss=12, half=True)
                cases = []
                for test in (ref, rule):
                    r = s.run(a, b, test, detail=True)
                    check(r)
                    purchases = {(t, j) for t, j, n, *_ in r.orders if n > 0}
                    for e in r.stops:
                        j, t = e["j"], e["t"]
                        for z in range(t, r.end + 1):
                            if (z, j) in purchases:
                                raise AssertionError("Bought back a reduced position early")
                            if j not in r.positions[z - r.start - 1]:
                                break
                    cases.append(row(r, group=g, variant=variant, baseline=k, half=test.half))
                out.extend(benchmark(cases))
    table(RESULTS / "combined.csv", out)


def implementation(s):
    """Individual example histories. Derive basis after actual simulated fees and corporate events."""
    p = s.p
    focus = []
    a, end = span(p, "current")
    for k in ("hold", "loss5", "half12", "loss12", "down3", "down5", "trail10", "both3_8"):
        r = s.run(a, end, INDEX[k], detail=True)
        for t, j, n, px, f, reason in r.orders:
            code = str(p.codes[j])
            if code != "000975.SZ" or p.days[t] < "2026-01-01":
                continue
            z = next((e for e in events(r) if e["code"] == code and e["date"] == p.days[t]), {})
            focus.append(
                dict(
                    key=k,
                    date=str(p.days[t]),
                    code=code,
                    qty=n,
                    px=px,
                    raw=float(p.opening[t, j]),
                    cost=f,
                    reason=reason,
                    signal=z.get("signal"),
                    close_ret=z.get("trigger_ret"),
                    exit_ret=z.get("exit_ret"),
                    five=z.get("after5"),
                    regular=z.get("until_rank"),
                )
            )
    table(RESULTS / "example.csv", focus)

    # Stock-exposure outcomes immediately following the first K consecutive down days per no-stop holding.
    main = {}
    for g in ("main", "old"):
        a, end = span(p, g)
        r = s.run(a, end, detail=True)
        kept = {}
        thresholds = (2, 3, 4, 5, 6, 7)
        by_day = {}
        for t, j, n, price, fees, _ in r.orders:
            by_day.setdefault(t, []).append((j, n, price, fees))
        cross = []
        for t in range(a + 1, end + 1):
            for j, z in kept.items():
                z["div"] += z["shares"] * p.dividends[t, j]
                z["shares"] = round(z["shares"] * p.split[t, j])
            for j, n, px, f in by_day.get(t, []):
                if n < 0:
                    del kept[j]
                else:
                    kept[j] = dict(
                        entry=t, basis=n * px + f, shares=n, div=0.0, count=0, last=None, hit=set()
                    )
            for j, z in kept.items():
                if p.paused[t, j]:
                    continue
                mark = (z["div"] + z["shares"] * p.close[t, j]) / z["basis"]
                if z["last"] is not None and mark < z["last"] - 1.0e-12:
                    z["count"] += 1
                else:
                    z["count"] = 0
                    z["prior"] = mark
                z["last"] = mark
                count = z["count"]
                if count not in thresholds or count in z["hit"]:
                    continue
                z["hit"].add(count)
                sale = t + 1
                while sale <= end and not p.sell[sale, j]:
                    sale += 1
                if sale > end:
                    continue
                if sale in r.reviews and j not in r.reviews[sale][2]:
                    continue
                nxt = next((h for h in r.reviews if h > sale), None)
                cross.append(
                    dict(
                        group=g,
                        count=count,
                        code=str(p.codes[j]),
                        entry=str(p.days[z["entry"]]),
                        signal=str(p.days[t]),
                        possible_sale=str(p.days[sale]),
                        cost_ret=float(100 * (mark - 1)),
                        streak_loss=float(100 * (1 - mark / z["prior"])),
                        next_ret=future(r, j, sale, nxt),
                        after5=future(r, j, sale, sale + 5),
                        after20=future(r, j, sale, sale + 20),
                    )
                )
        d = {}
        for c in thresholds:
            rows = [x for x in cross if x["count"] == c]
            d[c] = {
                "n": len(rows),
                "profitable": sum(x["cost_ret"] > 0 for x in rows),
                "median_loss": float(np.median([q["streak_loss"] for q in rows])),
            }
            for col in ("after5", "after20", "next_ret"):
                x = np.array([q[col] for q in rows if q[col] is not None])
                d[c][col] = dict(
                    n=len(x), mean=float(x.mean()), median=float(np.median(x)), up=int((x > 1.0e-8).sum())
                )
        main[g] = d
        table(RESULTS / ("first_streak_" + g + ".csv"), cross)
    save(RESULTS / "first_streak.json", main)


if __name__ == "__main__":
    s = Engine(Panel("recent"))
    implementation(s)
    print("examples ready", flush=True)
    runs(s)
    print("negative runs ready", flush=True)
    combined(s)
    print("combinations ready", flush=True)
