"""Recent P&L, minute coverage and post-trade price stress checks."""

from __future__ import annotations

from collections import defaultdict
from copy import copy
from datetime import datetime

import numpy as np
from quantradar2.data_health import qmt_roots
from quantradar2.dynamic_prepared import sha
from quantradar2.qmt_files import CHINA, StreamReader

from . import BASE, read, save
from .experiments import brief, span, table
from .explore import sector_bridge
from .neighborhood import orders
from .sim import Case, Panel, Research


def minute_coverage(trades):
    home = qmt_roots()[0]
    dates = defaultdict(list)
    for day, code, *_ in trades:
        dates[code].append(day)
    items = []
    with StreamReader() as reader:
        for code, days in sorted(dates.items()):
            path = home / code[7:] / "60" / (code[:6] + ".DAT")
            times, checksum, error = [], "", ""
            if path.exists():
                checksum = sha(path)
                try:
                    bars = reader.read(path, "minute")
                    times = [
                        datetime.fromtimestamp(v["timestamp_ms"] / 1000, CHINA).strftime("%Y-%m-%d %H:%M")
                        for v in bars
                    ]
                except ValueError:
                    error = "unreadable"
                if checksum != sha(path):
                    raise ValueError("Minute source changed while reading")
            else:
                error = "missing"
            observed = set(t for t in times if t.endswith("09:31"))
            items.append(
                dict(
                    code=code,
                    required=len(days),
                    matched=sum(day + " 09:31" in observed for day in days),
                    first=min(times, default=""),
                    last=max(times, default=""),
                    sha256=checksum,
                    error=error,
                )
            )
    return items


def prices(p, group):
    a, b = span(p, group)
    # Ex-post cost scenarios only. Keep the original signal and tradability
    # filters; these daily values cannot be used to size actual open orders.
    days = np.arange(a + 1, b + 1)
    eligible = p.pool[days]
    volume = p.volume[days]
    money = p.money[days]
    close = p.close[days]
    with np.errstate(invalid="ignore", divide="ignore"):
        vwap = money / volume
        ratio = vwap / close
    # A sale may be of a former index member. Test the actual quote independently.
    ok = np.isfinite(ratio) & (ratio > 0.7) & (ratio < 1.3)
    pct = 100 * (ok & eligible).sum() / eligible.sum()
    out = {"plausible_pct": float(pct), "days": len(days), "outliers": int((eligible & ~ok).sum())}
    for name, price in (("open", p.opening[days]), ("vwap", vwap), ("close", close)):
        trial = copy(p)
        trial.opening = p.opening.copy()
        trial.opening[a + 1 : b + 1] = np.where(ok, price, trial.opening[a + 1 : b + 1])
        sim = Research(trial)
        out[name] = {}
        for size in ("legacy", "strict"):
            r = sim.run(Case(size=size), a, b, detail=True)
            missing = sum(int(not ok[p.on(day) - a - 1, p.idx[code]]) for day, code, *_ in r.trades)
            if missing:
                raise ValueError(f"{missing} fills missing a plausible comparison price")
            out[name][size] = dict(**r.stats(), missing=missing)
    return out


def threshold_example(s):
    p = s.p
    a, b = span(p, "main")
    out = {}
    for cutoff in (89, 90, 91):
        reviews = orders(s, a, b, hot=cutoff)
        r = s.run(Case(), a, b, overrides=reviews, detail=True)
        logs = np.diff(np.log(r.nav))
        mask = p.year[a + 1 : b + 1] != 2020
        first, last = p.through("2019-12-31"), p.through("2020-07-31")
        out[str(cutoff)] = dict(
            **brief(r),
            without_2020=float(100 * np.expm1(250 * logs[mask].mean())),
            window=float(100 * (r.nav[last - a] / r.nav[first - a] - 1)),
            labels=[v["state"] for v in r.decisions if v["date"][:4] == "2020"],
        )
    return out


def run():
    out = BASE / "results"
    p = Panel("recent")
    s = Research(p)
    data = {"example": threshold_example(s), "intervals": {}}
    for group in ("main", "old", "current", "tail"):
        a, b = span(p, group)
        if group in ("main", "old"):
            data[group] = prices(p, group)
        group_data = {}
        attr = read(out / (group + "_factor.json"))
        for size in ("legacy", "strict"):
            case = Case(size=size)
            r = s.run(case, a, b, detail=True)
            sector = sector_bridge(r)
            expected = attr[size]["components"]["industry"]["yuan"]
            if (
                abs(sum(v["effect"] for v in sector) - expected) > 0.01
                or abs(attr[size]["total"] - (r.nav[-1] - r.nav[0])) > 0.01
            ):
                raise ValueError("Industry or P&L is inconsistent")
            if group in ("current", "tail"):
                table(out / (group + "_" + size + "_stocks.csv"), r.stocks)
                table(
                    out / (group + "_" + size + "_fills.csv"),
                    [
                        dict(zip(("date", "symbol", "signed_shares", "price", "fees", "state"), v))
                        for v in r.trades
                    ],
                )
                table(out / (group + "_" + size + "_decisions.csv"), r.decisions)
            if group in ("main", "current") and size == "legacy":
                items = minute_coverage(r.trades)
                table(out / (group + "_minutes.csv"), items)
                data[group + "_minutes"] = dict(
                    names=len(items),
                    n=sum(v["required"] for v in items),
                    covered=sum(v["matched"] for v in items),
                )
            top = r.stocks[0]["code"]
            other = s.run(Case(size=size, omit=(top,)), a, b)
            group_data[size] = dict(
                **brief(r),
                sector=sector,
                stocks=r.stocks,
                without_top=other.stats(),
                six_days=int(sum(r.level[:, 4] > 5)),
                empty_days=int(sum(r.level[1:, 4] == 0)),
            )
        data["intervals"][group] = group_data
    save(out / "implementation.json", data)
    for group in ("main", "old"):
        v = data[group]
        print(
            group,
            v["plausible_pct"],
            [
                (name, round(v[name]["strict"]["cagr"], 2), v[name]["strict"]["missing"])
                for name in ("open", "vwap", "close")
            ],
        )
    print(data["main_minutes"], data["current_minutes"])


if __name__ == "__main__":
    run()
