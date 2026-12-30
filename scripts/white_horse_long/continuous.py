"""Uninterrupted runs from 2005 and 2008, with calendar, volume and source checks."""

from __future__ import annotations

from collections import Counter

import numpy as np

from . import BASE, MAIN_END, save
from .experiments import FREQ, benchmarks, brief, by_year, table
from .sensitivity import coverage
from .sim import Case, Panel, Research


def overlaps(p, q):
    # Exclude the first warmup observation where no prior-day financials exist.
    i = p.start
    a, b = q.on(p.days[i]), q.on(p.days[-1]) + 1
    columns = [q.idx[j] for j in p.codes]
    checks = []
    for key in (
        "days",
        "csi",
        "etf",
        "sh",
        "member",
        "st",
        "sector",
        "fin",
        "opening",
        "close",
        "volume",
        "money",
        "paused",
        "pool",
        "valid",
        "sell",
        "buy",
        "dividends",
        "split",
        "allot",
        "rights_paid",
    ):
        x = getattr(p, key)[i:]
        y = getattr(q, key)[a:b]
        if x.ndim > 1:
            y = y[:, columns]
        # Reinvested ETF index levels have different warmup start dates.
        if key == "etf":
            if not np.allclose(x / x[0], y / y[0], rtol=0, atol=1.0e-12):
                raise ValueError("ETF returns differ")
            checks.append("etf_rebased")
            continue
        if not np.array_equal(x, y, equal_nan=key != "days"):
            raise AssertionError(f"Inconsistent shared prices or signals in {p.label}/{q.label} {key}")
        checks.append(key)
    if q.member[a:b].sum() != p.member[i:].sum():
        raise ValueError("Additional universe member in extended series")
    return dict(
        left=p.label,
        right=q.label,
        start=str(p.days[i]),
        end=str(p.days[-1]),
        sessions=b - a,
        codes=len(columns),
        checked=checks,
    )


def participation(p, fills):
    """Indicative scale only. The daily consolidated volume is unknown at the open."""
    sizes = []
    for day, code, amount, *_ in fills:
        vol = p.volume[p.on(day), p.idx[code]]
        if vol <= 0:
            raise ValueError("No volume on filled order")
        sizes.append((float(100 * abs(amount) / vol), day, code, abs(amount)))
    return dict(
        max_pct=max(sizes)[0],
        worst=list(max(sizes)[1:]),
        over_1pct=sum(x[0] > 1 for x in sizes),
        over_10pct=sum(x[0] > 10 for x in sizes),
        max_shares=max(x[-1] for x in sizes),
        large_count=sum(x[-1] > 1_000_000 for x in sizes),
    )


def annual_data(p):
    rows = []
    missing = [
        p.idx[x["symbol"]]
        for x in p.meta["missing"]
        if x["kind"] in ["daily", "empty_daily"] and x["symbol"] in p.idx
    ]
    for y in range(int(p.year[p.start]), int(p.year[-1]) + 1):
        first = max(p.start + 1, int(np.searchsorted(p.year, y)))
        last = int(np.searchsorted(p.year, y + 1))
        period = slice(first, last)
        active = p.member[period]
        absent = active[:, missing]
        gap = int((active & (p.sector[period] == 0)).sum())
        n = int(p.pool[period].sum())
        covered = int(p.valid[period].sum())
        rows.append(
            dict(
                year=y,
                trading_days=last - first,
                member_days=int(active.sum()),
                sector_gap=gap,
                absent_names=int(absent.any(axis=0).sum()),
                absent_stockdays=int(absent.sum()),
                pool=n,
                with_financials=covered,
                coverage=100 * covered / n,
            )
        )
    return rows


def full_sample():
    out = BASE / "results"
    p = Panel("continuous")
    m = Panel("main")
    recent = Panel("recent")
    overlaps_out = [overlaps(m, recent), overlaps(m, p), overlaps(recent, p)]
    del recent
    baseline = Research(m).run(Case(size="legacy"), detail=True)
    s = Research(p)
    replay = s.run(Case(size="legacy"), p.on(str(m.days[m.start])), p.on(MAIN_END), detail=True)
    if replay.trades != baseline.trades or not np.array_equal(replay.nav, baseline.nav):
        raise ValueError("Longer warmup changed matched backtest")
    annual = annual_data(p)
    table(out / "annual_coverage.csv", annual)
    table(out / "continuous_coverage.csv", coverage(p, p.start, len(p.days) - 1))
    data = dict(
        overlaps=overlaps_out,
        coverage=annual,
        reference=participation(m, baseline.trades),
        key=p.meta["key"],
        missing=dict(Counter(x["kind"] for x in p.meta["missing"])),
        main_unchanged=True,
        main_sessions=len(replay.nav),
        cases={},
    )
    for label, start in (("2005", p.start), ("2008", p.through("2007-12-31"))):
        high = len(p.days) - 1
        group = dict(
            benchmarks=benchmarks(p, start, high),
            index_years=by_year(p, start, high, p.csi[start:]),
            grid={},
        )
        paths = {}
        for case in [Case(size="legacy")] + [Case(n=n, freq=f) for n in (5, 3, 2) for f in FREQ]:
            r = s.run(case, start, high, detail=True)
            pct = participation(p, r.trades)
            summary = dict(
                **brief(r),
                participation=pct,
                first_end=r.stats(end=p.on(MAIN_END)),
                cash_days=int((r.level[1:, 4] == 0).sum()),
                rights_events=r.rights,
                top=r.stocks[:10],
            )
            paths[case.key] = r.nav / 1e6
            group["grid"][case.key] = summary
            if case.size == "legacy":
                table(
                    out / (label + "_continuous_fills.csv"),
                    [
                        dict(zip(("date", "code", "signed_shares", "fill", "fees", "temp"), t))
                        for t in r.trades
                    ],
                )
                table(out / (label + "_continuous_decisions.csv"), r.decisions)
                table(out / (label + "_continuous_stocks.csv"), r.stocks)
            if case.freq == "M":
                print(
                    label,
                    case.key,
                    *(round(summary[k], 2) for k in ("cagr", "dd", "invested")),
                    len(r.trades),
                    round(pct["max_pct"], 2),
                    pct["large_count"],
                )
        table(
            out / (label + "_continuous_nav.csv"),
            [
                dict(
                    date=str(p.days[start + i]),
                    csi=p.csi[start + i] / p.csi[start],
                    **{k: round(float(v[i]), 9) for k, v in paths.items()},
                )
                for i in range(high - start + 1)
            ],
        )
        data["cases"][label] = group
    save(out / "continuous.json", data)


if __name__ == "__main__":
    full_sample()
