"""Calendar, disclosure-timing, and concentration tests."""

from __future__ import annotations

from collections import Counter
from copy import copy
from datetime import date, timedelta

import numpy as np
from quantradar2.dynamic_prepared import qmt

from scripts.v2_white_horse_audit import rows

from . import BASE, REF_END, SPLIT, job, read, save
from .experiments import brief, span, table
from .sim import Case, Panel, Research, schedule, temperature


def as_of(p, lag):
    """Release cutoff the day before trading or k prior trading sessions.

    Carry forward the market price to the decision close when testing delayed
    accounting information. Recalculate PB at that price using the lagged book.
    """
    src = job(p.label) / "prepared"
    ds = read(src / "dataset.json")
    raw = np.load(src / "financial.npy", mmap_mode="r")
    cols = [ds["symbols"].index(str(s).replace(".SH", ".XSHG").replace(".SZ", ".XSHE")) for s in p.codes]
    if lag == "calendar":
        cutoff = np.array([(date.fromisoformat(t) - timedelta(days=1)).isoformat() for t in p.days])
        ix = np.searchsorted(ds["financial_calendar"], cutoff)
        fin = np.asarray(raw[np.ix_(cols, ix)]).transpose(1, 0, 2)
        fin[0] = np.nan
        if np.any(fin[1:, :, 7] > np.array([int(t.replace("-", "")) for t in cutoff[1:]])[:, None]):
            raise ValueError("Incorrect disclosure cutoff")
    else:
        k = int(lag)
        fin = np.roll(p.fin, k, axis=0)
        fin[:k] = np.nan
        # A simple stale-book test, omitting the small lagged corporate-action
        # interval by using original PB where the fiscal period is identical.
        old = np.arange(len(p.days)) - 1 - k
        with np.errstate(invalid="ignore", divide="ignore"):
            ratio = np.roll(p.close, 1, axis=0) / p.close[old]
            fin[:, :, 0] *= ratio
        same = (fin[:, :, 6] == p.fin[:, :, 6]) & (fin[:, :, 7] == p.fin[:, :, 7])
        fin[same] = p.fin[same]
    alt = copy(p)
    alt.fin = fin
    alt.valid = alt.pool & np.isfinite(fin).all(axis=2)
    return alt


def coverage(p, a, b):
    out = []
    for t in schedule(p, a, b, "M"):
        periods = p.fin[t, p.valid[t], 6].astype(int)
        release = p.fin[t, p.valid[t], 7]
        if (release > int(p.days[t - 1].replace("-", ""))).any():
            raise ValueError("Review with late report")
        absent = int(
            sum(
                p.member[t, p.idx[v["symbol"]]]
                for v in p.meta["missing"]
                if v["kind"] in ("daily", "empty_daily") and v["symbol"] in p.idx
            )
        )
        out.append(
            dict(
                date=str(p.days[t]),
                asof=str(p.days[t - 1]),
                member=int(p.member[t].sum()),
                absent=absent,
                st=int((p.member[t] & p.st[t]).sum()),
                pool=int(p.pool[t].sum()),
                eligible=len(periods),
                missing=int(p.pool[t].sum() - len(periods)),
                periods=" / ".join(str(int(k)) + "×" + str(v) for k, v in sorted(Counter(periods).items())),
                pct=round(100 * len(periods) / max(1, p.pool[t].sum()), 3),
            )
        )
    return out


def alternate_reviews(s, a, b, case, months):
    p = s.p
    prev = "warm"
    out = {}
    for t in schedule(p, a, b, "M"):
        if t == a + 1 or p.month[t] % 12 + 1 in months:
            prev = temperature(p.csi[:t], prev, case.rule)
            seq = s.sorted_pool(t, prev, "base")
            out[t] = (t, prev, seq[: case.n + 1], len(seq), case)
    return out


def cohort(r):
    nav = r.nav
    returns = nav[1:] / nav[:-1] - 1
    states = np.array(r.states)
    return {
        name: dict(
            sessions=int(sum(states == name)),
            log_share=float(100 * np.log1p(returns[states == name]).sum()),
            net=float(np.diff(nav)[states == name].sum()),
        )
        for name in ("cold", "warm", "hot")
    }


def expansion(s, group, out):
    p = s.p
    a, b = span(p, group)
    anchor = Case()
    diagnostic = {}
    baseline = s.run(anchor, a, b, detail=True)
    diagnostic["groups"] = {}
    for rule in (
        "base",
        "rare",
        "wide",
        "broad",
        "short",
        "year",
        "percentile",
        "fresh",
        "trend",
        "cold",
        "warm",
        "hot",
        "nohot",
    ):
        trial = s.run(Case(rule=rule), a, b, detail=True)
        diagnostic["groups"][rule] = dict(
            stats=trial.stats(),
            states=cohort(trial),
            reviews=dict(Counter(t["state"] for t in trial.decisions)),
            switches=int(
                sum(x["state"] != y["state"] for x, y in zip(trial.decisions, trial.decisions[1:]))
            ),
        )
    diagnostic["announcements"] = {}
    for n in (2, 3, 5):
        case = Case(n=n)
        for key, months in (
            ("report", (5, 9, 11)),
            ("report_plus", (1, 5, 9, 11)),
            ("postquarter", (2, 5, 8, 11)),
            ("later", (3, 6, 9, 12)),
        ):
            overrides = alternate_reviews(s, a, b, case, months)
            diagnostic["announcements"][f"{key}-{n}"] = s.run(case, a, b, overrides=overrides).stats()
    diagnostic["fragility"] = {}
    for n in (2, 3, 5):
        for freq in ("W", "B", "M", "Q"):
            case = Case(n=n, freq=freq)
            full = s.run(case, a, b, detail=True)
            top = full.stocks[0]
            no = s.run(Case(n=n, freq=freq, omit=(top["code"],)), a, b)
            diagnostic["fragility"][case.key] = dict(
                code=top["code"],
                pnl=top["pnl"],
                top_share=100 * top["pnl"] / (full.nav[-1] - full.nav[0])
                if full.nav[-1] > full.nav[0]
                else None,
                baseline=full.stats()["cagr"],
                without=no.stats()["cagr"],
                dd=no.stats()["dd"],
            )
    diagnostic["isolation"] = {}
    for size in ("strict", "legacy"):
        trial = s.run(Case(size=size), a, b, detail=True)
        diagnostic["isolation"][size] = [
            dict(
                code=x["code"],
                pnl=x["pnl"],
                cagr=s.run(Case(size=size, omit=(x["code"],)), a, b).stats()["cagr"],
            )
            for x in trial.stocks[:12]
        ]
    diagnostic["monthly"] = []
    for row in baseline.decisions:
        t = p.on(row["date"])
        x = p.csi[t - 220 : t]
        h = (np.mean(x[-5:]) - np.min(x)) / (np.max(x) - np.min(x))
        diagnostic["monthly"].append(
            dict(**row, height_pct=100 * h, max_rebound_pct=100 * (x[-60:].max() / x.min() - 1))
        )
    table(out / (group + "_regime_reviews.csv"), diagnostic["monthly"])
    table(out / (group + "_coverage.csv"), coverage(p, a, b))
    save(out / (group + "_robustness.json"), diagnostic)
    return diagnostic


def edge_cases(p, folder):
    s = Research(p)
    data = {}
    for group in ("main", "old", "pre"):
        expansion(s, group, folder)
    for period in ("main", "old"):
        a, b = span(p, period)
        data[period] = {}
        for lag in (0, "calendar", 1, 5):
            other = s if lag == 0 else Research(as_of(p, lag))
            data[period][str(lag)] = {
                size: other.run(Case(size=size), a, b).stats() for size in ("legacy", "strict")
            }
    m = job("ref_checked")
    a, b = p.on(SPLIT), p.on("2026-12-28")
    aligned = s.run(Case(size="legacy"), a, b, detail=True)
    saved = rows(m / "daily_records.csv")
    native = rows(m / "trades.csv")
    err = abs(aligned.nav - np.array([float(x["total_value"]) for x in saved])).max()
    if err >= 0.01 or any(
        (t[0], t[1], t[2]) != (v["时间"][:10], qmt(v["标的"]), int(v["数量"]))
        for t, v in zip(aligned.trades, native, strict=True)
    ):
        raise ValueError("Later constituent update affects the source calibration")
    data["recheck"] = dict(n=len(native), error=float(err), source=m.name)
    data["extended"] = {}
    for name, q in (("trade", p), ("calendar", as_of(p, "calendar"))):
        trial = Research(q)
        res = trial.run(Case(size="legacy"), a, b, detail=True)
        data["extended"][name] = dict(
            full=res.stats(),
            original=res.stats(end=q.on(REF_END)),
            screenshot=res.stats(end=q.on("2026-12-25")),
            last=res.decisions[-2:],
            new=res.trades[214:],
        )
        data["extended"][name]["q3"] = [
            int(((q.fin[q.on(x), :, 6] == 20260930) & q.valid[q.on(x)]).sum())
            for x in ("2026-11-02", "2026-12-01")
        ]
    data["latest"] = {}
    for size in ("legacy", "strict"):
        for n in (5,) if size == "legacy" else (5, 3, 2):
            key = size + str(n)
            data["latest"][key] = s.run(Case(size=size, n=n), p.start, b).stats()
    table(folder / "latest_monthly.csv", coverage(p, p.start, b))
    table(
        folder / "new_trades.csv",
        [
            dict(zip(("date", "code", "signed_shares", "fill", "fees", "regime"), t))
            for t in aligned.trades
            if t[0] > REF_END
        ],
    )
    table(folder / "original_and_extension.csv", native)
    data["oldest"] = {}
    early = Panel("early")
    sx = Research(early)
    for group in ("early", "full_early"):
        lo, hi = span(early, group)
        table(folder / (group + "_coverage.csv"), coverage(early, lo, hi))
        data["oldest"][group] = {}
        for size in ("legacy", "strict"):
            trial = sx.run(Case(size=size), lo, hi, detail=True)
            data["oldest"][group][size] = dict(**brief(trial), state=cohort(trial))
    save(folder / "extensions.json", data)
    print("sensitivity", data["recheck"], data["extended"]["calendar"]["screenshot"]["cagr"])


if __name__ == "__main__":
    edge_cases(Panel("recent"), BASE / "results")
