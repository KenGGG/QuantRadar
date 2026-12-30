"""Prespecified main grid and robustness checks on identical frozen panels."""

from __future__ import annotations

import csv
import itertools
from dataclasses import replace

import numpy as np

from . import BASE, MAIN_END, REF_END, SPLIT, save
from .panel import Panel
from .sim import CONTROL, FREQ, REGIMES, Case, Research, metrics
from .stats import compare

GRID = [Case(n=n, freq=freq, rule=state) for state, n, freq in itertools.product(REGIMES, (5, 3, 2), FREQ)]
ANCHOR = Case().key
EARLY_SERIES = {"early", "full_early", "long05", "long08"}
SIZES = {"strict": "严格上限", "legacy": "原规则", "equal": "每次等权"}
VARIANTS = {
    "nohot": "热时改温",
    "cold": "始终按冷市",
    "warm": "始终按温市",
    "hot": "始终按热市",
    "no_value": "去掉 PB 门槛和分母",
    "no_pb_gate": "去掉 PB 门槛",
    "roa": "冷温只排 ROA",
    "cheap": "冷温按低 PB，热按增长",
    "no_roa": "以 ROE 替代 ROA",
    "no_profit": "去掉 ROE 门槛",
    "no_growth": "去掉净利增速门槛",
    "no_ratio": "去掉现金流入倍数",
    "no_cash": "去掉现金和扣非门槛",
    "no_fin": "排除金融地产",
    "raw": "PB 全用原值",
    "relative": "冷温选行业较低 PB",
    "net_cash": "换为单季经营净现金流为正",
    "cash_yield": "单季经营净现金流／扣非利润 > 0.8",
    "cfo_pos": "另加近四季经营净现金流为正",
    "earnings": "冷温按近四季盈利收益率排序",
    "sector2": "入围名单每行业最多两只",
    "sector1": "入围名单每行业最多一只",
}
STRESSES = {
    "buffer0": ("不留缓冲位", dict(buffer=0)),
    "buffer2": ("多留两个排名", dict(buffer=2)),
    "daily_state": ("每天更新冷热记忆", dict(daily_state=True)),
    "lag": ("信号后多等一日成交", dict(lag=1)),
    "twice": ("佣金、税费和滑点翻倍", dict(cost=2.0)),
    "thrice": ("佣金、税费和滑点三倍", dict(cost=3.0)),
    "realtax": ("2023年8月28日起卖出税减半", dict(actual_tax=True)),
    "divmax": ("全部分红按20%折减", dict(div_tax=0.2, actual_tax=True)),
    "zero": ("零交易摩擦", dict(cost=0.0)),
}


def table(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        fields = list(dict.fromkeys(k for row in records for k in row))
        if not fields:
            raise ValueError("Empty table " + str(path))
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(records)


def span(p, group):
    if group in ("long05", "long08"):
        first = "2005-04-08" if group == "long05" else "2007-12-28"
        return p.on(first), p.on("2026-12-28")
    if group == "current":
        return p.on(SPLIT), p.on("2026-12-28")
    if group == "main":
        return p.on("2015-12-31"), p.on(MAIN_END)
    if group == "pre":
        return p.on("2015-12-31"), p.through("2021-10-14")
    if group == "old":
        return p.on(SPLIT), p.on(REF_END)
    if group == "early":
        return p.through("2007-12-31"), p.on("2015-12-31")
    if group == "tail":
        return p.on("2015-12-31"), p.through("2026-12-28")
    if group == "full_early":
        return p.start, p.on("2015-12-31")
    raise KeyError(group)


def benchmarks(p, start, end):
    out = {}
    for name, y in [("sh", p.sh), ("csi", p.csi), ("etf", p.etf)]:
        if name == "etf" and p.days[start] < "2012-06-01":
            continue
        m = metrics(y[start : end + 1])
        m["peak"] = str(p.days[start + m["peak"]])
        m["trough"] = str(p.days[start + m["trough"]])
        out[name] = m
    return out


def by_year(p, start, end, nav):
    dates = p.year[start + 1 : end + 1]
    ans = {}
    for y in np.unique(dates):
        cut = np.flatnonzero(dates == y)
        ans[str(y)] = float(100 * (nav[1 + cut[-1]] / nav[cut[0]] - 1))
    return ans


def rolling(series, bench):
    n = len(series)
    if n < 36:
        return {}

    def calc(x):
        c = np.r_[0, np.cumsum(np.log1p(x))]
        return (np.exp((c[36:] - c[:-36]) / 3) - 1) * 100

    a, b = calc(series), calc(bench)
    return dict(
        count=len(a),
        low=float(a.min()),
        high=float(a.max()),
        median=float(np.median(a)),
        beat=int(sum(a > b)),
        positive=int(sum(a > 0)),
    )


def walk_forward(s, start, end, grid, monthly):
    """Select using only prices through the end of the prior year. Carry holdings through switches."""
    p = s.p
    periods = next(iter(grid.values())).ends() + start
    year = p.year[periods]
    first_y = int(year[0]) + 4
    first_day = int(periods[year < first_y][-1])
    log, planned = [], {}
    for y in range(first_y, int(year[-1]) + 1):
        train = (year >= y - 4) & (year < y)
        live = year == y
        if int(train.sum()) != 48 or not live.any():
            raise ValueError("Policy selection needs four years of preceding full months")
        score = {}
        for k, v in monthly.items():
            a = v[train]
            score[k] = (
                float((12 * a.mean() - 0.02) / (np.std(a, ddof=1) * np.sqrt(12.0)))
                if np.std(a) > 0
                else -1.0e9
            )
        best = max(score, key=score.get)
        case = next(c for c in GRID if c.key == best)
        orders = s.reviews(start, end, case)
        for t, order in orders.items():
            if p.year[t] == y:
                planned[t] = order
        log.append(
            dict(
                test=y,
                training=f"{y - 4}–{y - 1}",
                choice=best,
                score=score[best],
                train_end=str(p.days[periods[train][-1]]),
                last=str(p.days[periods[live][-1]]),
            )
        )
    adaptive = s.run(Case(), first_day, end, overrides=planned)
    # Give the fixed policy its pre-existing temperature memory, also start in cash.
    same = {t: r for t, r in s.reviews(start, end, Case()).items() if t > first_day}
    fixed = s.run(Case(), first_day, end, overrides=same)
    ya = by_year(p, first_day, end, adaptive.nav)
    yf = by_year(p, first_day, end, fixed.nav)
    for row in log:
        row.update(adaptive=ya[str(row["test"])], fixed=yf[str(row["test"])])
    return dict(
        folds=log, adaptive=adaptive.stats(), fixed=fixed.stats(), etf=benchmarks(p, first_day, end)["etf"]
    )


def brief(r):
    stat = r.stats()
    stat.update(years=by_year(r.p, r.start, r.end, r.nav))
    return stat


def conditional_checks(s, start, end, case, r, draws):
    """Ranking placebo within each gate, without using a different universe."""
    best = r.stocks[0]["code"]
    redraw = []
    for seed in range(1, draws + 1):
        trial = s.run(replace(case, seed=seed), start, end)
        redraw.append(float(trial.stats()["cagr"]))
    # A circular shift preserves regime counts and most run lengths. These
    # placebos are retrospective diagnostics, not implementable timing models.
    original = s.reviews(start, end, case)
    tags = [x[1] for x in original.values()]
    rotations = []
    for shift in range(1, len(tags)):
        new = {}
        for k, t in enumerate(original):
            state = tags[k - shift]
            seq = s.sorted_pool(t, state, case.variant)
            new[t] = (t, state, seq[: case.n + case.buffer], len(seq), case)
        rotations.append(float(s.run(case, start, end, overrides=new).stats()["cagr"]))

    def percentiles(x):
        y = np.array(x)
        return dict(
            n=len(x),
            p05=float(np.quantile(y, 0.05)),
            median=float(np.median(y)),
            p95=float(np.quantile(y, 0.95)),
            beat=int((r.stats()["cagr"] > y).sum()),
            tail=float((1 + sum(y >= r.stats()["cagr"])) / (1 + len(y))),
        )

    return (
        dict(best=best, randomized=percentiles(redraw), rotations=percentiles(rotations)),
        redraw,
        rotations,
    )


def trials(s, group, folder, draws=500):
    p = s.p
    a, b = span(p, group)
    panel, sec, monthly, results, periods, diagnostics = {}, {}, {}, {}, {}, {}
    is_early = group in EARLY_SERIES
    summ = dict(group=group, start=str(p.days[a]), end=str(p.days[b]), benchmarks=benchmarks(p, a, b))
    for case in GRID:
        r = s.run(case, a, b)
        panel[case.key] = r
        monthly[case.key] = r.monthly()
    print("grid", group, len(panel), len(next(iter(monthly.values()))))
    tests = compare(monthly, ANCHOR)
    tests12 = compare(monthly, ANCHOR, length=12)
    ends = panel[ANCHOR].ends()
    idx = np.r_[0, ends] + a
    benchmark = p.csi if is_early else p.etf
    passive = benchmark[idx[1:]] / benchmark[idx[:-1]] - 1
    for case in GRID:
        k = case.key
        r = panel[k]
        results[k] = dict(
            **brief(r),
            roll=rolling(monthly[k], passive),
            **tests[k],
            p12=tests12[k]["adjusted_p"],
            n_hold=case.n,
            frequency=case.freq,
            rule=case.rule,
        )
        if group == "main":
            periods[k] = []
            for low, high in [(2016, 2020), (2021, 2023), (2024, 2026)]:
                st = p.through(f"{low - 1}-12-31")
                en = min(p.through(f"{high}-12-31"), b)
                v = r.stats(st, en)
                periods[k].append([v["cagr"], v["dd"]])
            results[k]["phase"] = periods[k]
    summ.update(grid=results, bench_years=by_year(p, a, b, benchmark[a : b + 1]))
    if group == "main":
        summ["walk"] = walk_forward(s, a, b, panel, monthly)
    core = {}
    checks = {}
    for size in ("legacy", "strict"):
        case = Case(size=size)
        r = s.run(case, a, b, detail=True)
        core[size] = r
        if size == "legacy":
            monthly["legacy"] = r.monthly()
        tests_list = {}
        for mode in VARIANTS:
            if mode in ("net_cash", "cash_yield", "cfo_pos", "earnings") and is_early:
                continue
            tweak = dict(rule=mode) if mode in CONTROL else dict(variant=mode)
            vcase = replace(case, **tweak)
            trial = s.run(vcase, a, b)
            tests_list[mode] = brief(trial)
            monthly[size + "_" + mode] = trial.monthly()
        for key, (_, params) in STRESSES.items():
            res = s.run(replace(case, **params), a, b)
            tests_list[key] = brief(res)
            monthly[size + "_" + key] = res.monthly()
        for n in (1, 3):
            omission = tuple(t["code"] for t in r.stocks[:n])
            res = s.run(replace(case, omit=omission), a, b)
            tests_list["omit" + str(n)] = dict(**brief(res), stocks=list(omission))
        if not is_early:
            for code in ("603986.SH", "601857.SH", "601919.SH"):
                tests_list["drop" + code] = brief(s.run(replace(case, omit=(code,)), a, b))
        cut = {k: v for k, v in monthly.items() if k.startswith(size + "_")}
        baseline = dict(ref=r.monthly(), **cut)
        tests = compare(baseline, "ref")
        for key in cut:
            tests_list[key[len(size) + 1 :]].update(tests[key])
        if draws:
            placebo, ranked, timed = conditional_checks(s, a, b, case, r, draws)
            table(
                folder / (group + "_" + size + "_placebos.csv"),
                [
                    dict(type=kind, trial=j + 1, cagr=value)
                    for kind, lst in [("random_rank", ranked), ("time_shift", timed)]
                    for j, value in enumerate(lst)
                ],
            )
            diagnostics[size] = placebo
        detail = dict(
            **brief(r),
            stocks=r.stocks,
            rights_events=r.rights,
            counts={v: r.states.count(v) for v in ("cold", "warm", "hot")},
            tests=tests_list,
        )
        summ[size] = detail
        cols = ("date", "symbol", "signed_shares", "price", "fees", "state")
        table(folder / (group + "_" + size + "_fills.csv"), [dict(zip(cols, v)) for v in r.trades])
        table(folder / (group + "_" + size + "_stocks.csv"), r.stocks)
        table(folder / (group + "_" + size + "_decisions.csv"), r.decisions)
    summ["placebo"] = diagnostics
    for n in (2, 3, 5, 8, 10):
        for freq in FREQ:
            for size in ("equal", "strict", "legacy"):
                if size == "legacy" and n != 5:
                    continue
                case = Case(n=n, freq=freq, size=size)
                r = s.run(case, a, b)
                sec[case.key] = brief(r)
    summ["size"] = sec
    for n in (2, 3, 5):
        for freq in ("W", "B", "M", "Q", "D", "H", "2M"):
            case = Case(n=n, freq=freq)
            basecase = panel.get(case.key) or s.run(case, a, b)
            # Distinguish the two biweekly phases. Keep the initial entry fixed.
            changes = [0] if freq not in FREQ else ([0, 1, 2, 3, 4, 7] if freq == "B" else [0, 1, 2, 3, 4])
            variants = []
            for j in changes:
                if j == 7:
                    reviews = s.reviews(a, b, replace(case, freq="W"))
                    weeks = p.week
                    subset = [i for i in reviews if i == a + 1 or (weeks[i] - weeks[a + 1]) % 2 == 1]
                    alt, prev = {}, "warm"
                    from .sim import temperature

                    for i in subset:
                        prev = temperature(p.csi[:i], prev, case.rule)
                        order = s.sorted_pool(i, prev, "base")
                        alt[i] = (i, prev, order[: case.n + 1], len(order), case)
                    altcase = s.run(case, a, b, overrides=alt)
                elif j:
                    altcase = s.run(replace(case, shift=j), a, b)
                else:
                    altcase = basecase
                variants.append([j, altcase.stats()["cagr"], altcase.stats()["dd"]])
            tests = {}
            for mode in (
                "twice",
                "thrice",
                "lag",
                "daily_state",
                "realtax",
                "divmax",
                "buffer0",
                "buffer2",
            ):
                st = s.run(replace(case, **STRESSES[mode][1]), a, b).stats()
                tests[mode] = [st["cagr"], st["dd"]]
            checks[case.key] = dict(**basecase.stats(), offset=variants, stress=tests)
    summ["shifts"] = checks
    summ["schedules"] = [str(p.days[t]) for t in idx[1:]]
    summ["monthlies"] = {k: (v * 100).tolist() for k, v in monthly.items() if k in panel or k == "legacy"}
    summ["monthlies"]["benchmark"] = (passive * 100).tolist()
    summ["monthlies"]["csi"] = ((p.csi[idx[1:]] / p.csi[idx[:-1]] - 1) * 100).tolist()
    summ["years"] = {k: v["years"] for k, v in results.items()}
    table(
        folder / (group + "_monthly_returns.csv"),
        [
            dict(date=str(p.days[t]), benchmark=passive[i], **{k: v[i] for k, v in monthly.items()})
            for i, t in enumerate(idx[1:])
        ],
    )
    blocklist = []
    for k, r in results.items():
        row = {v: w for v, w in r.items() if not isinstance(w, (list, dict))}
        blocklist.append(dict(case=k, **row, **r["years"]))
    table(folder / (group + "_grid.csv"), blocklist)
    # Daily paths as a single compressed CSV in the final local download.
    curve = {k: v.nav / v.nav[0] for k, v in panel.items()}
    curve.update(
        legacy=core["legacy"].nav / core["legacy"].nav[0],
        benchmark=benchmark[a : b + 1] / benchmark[a],
        csi=p.csi[a : b + 1] / p.csi[a],
    )
    with (folder / (group + "_nav.csv")).open("w", encoding="utf-8-sig", newline="") as stream:
        w = csv.writer(stream)
        w.writerow(["date", *curve])
        for i, day in enumerate(p.days[a : b + 1]):
            w.writerow([day] + [f"{nav[i]:.9f}" for nav in curve.values()])
    save(folder / (group + ".json"), summ)
    print("completed", group, summ["legacy"]["cagr"], summ["strict"]["cagr"], "grid", len(panel))
    return summ


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("label")
    parser.add_argument("groups", nargs="+")
    parser.add_argument("--draws", type=int, default=500)
    parser.add_argument("--folder", default="results")
    config = parser.parse_args()
    folder = BASE / config.folder
    folder.mkdir(exist_ok=True)
    s = Research(Panel(config.label))
    for group in config.groups:
        trials(s, group, folder, config.draws)
