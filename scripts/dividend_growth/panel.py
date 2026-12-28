"""Build independent monthly point-in-time factors. Never imports the order reference."""

import sys
from bisect import bisect_right
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import date
from functools import lru_cache
from math import nan

import numpy as np
import pandas as pd
from common import INDICES, OUT, PRE, START, export, load, read_json
from market import FROZEN, Market
from quantradar2.qmt_quarterly import _same, previous_quarter


@lru_cache(None)
def dates(p):
    last = previous_quarter(p)
    y = str(int(p[:4]) - 1)
    yo = y + p[4:]
    return (
        last,
        yo,
        previous_quarter(yo),
        y + "-12-31",
        str(int(p[:4]) - 2) + p[4:],
        str(int(p[:4]) - 2) + "-12-31",
    )


def ratio(a, b, k=1):
    return k * a / b if b > 0 else nan


def growth(a, b):
    return 100 * (a - b) / abs(b) if b != 0 else nan


def report(v):
    a, b, c, _cap, f = (v[k] for k in (7001, 7002, 7003, 7004, 7008))
    p = max(max(a, default=""), max(b, default=""))
    if not p or p[4:] not in ["-03-31", "-06-30", "-09-30", "-12-31"]:
        return {}
    prev, old, oldprev, year, old2, year2 = dates(p)
    try:
        release = max(z[p][0] for z in (a, b, c, f))
        assets, equity, liab = a[p][1]
        assets0, equity0, _ = a[prev][1]

        def coherent(q):
            return _same(c[q][1][1], f[q][1][2]) and _same(b[q][1][3], f[q][1][0])

        if not coherent(p) or (not p.endswith("-03-31") and not coherent(prev)):
            return {}

        def qt(z, q, k):
            return (
                z[q][1][k]
                if p.endswith("-03-31")
                else z[q][1][k] - z[prev if q == p else oldprev][1][k]
            )

        def ttm(z, k):
            return z[p][1][k] if p.endswith("-12-31") else z[p][1][k] + z[year][1][k] - z[old][1][k]

        def lastttm(z, k):
            return (
                z[old][1][k]
                if p.endswith("-12-31")
                else z[old][1][k] + z[year2][1][k] - z[old2][1][k]
            )

        qinc = qt(f, p, 1)
        qnet = qt(b, p, 2)
        qparent = qt(b, p, 3)
        rev, total, net, par = b[p][1][:4]
        tpar = ttm(b, 3)
        tnet = ttm(b, 2)
        tcf = ttm(c, 1) if old in c and year in c else nan
        tadj = ttm(f, 1) if old in f and year in f and coherent(old) and coherent(year) else nan
        rec = {
            "report": int(p.replace("-", "")),
            "publication": int(release.replace("-", "")),
            "q_roe": ratio(qinc, equity + equity0, 200),
            "roe": ratio(qparent, equity + equity0, 200),
            "roa": ratio(qnet, assets + assets0, 200),
            "adj": qinc,
            "q_revenue": growth(qt(b, p, 0), qt(b, old, 0)),
            "q_total": growth(qt(b, p, 1), qt(b, old, 1)),
            "q_growth": growth(qnet, qt(b, old, 2)),
            "q_parent": growth(qparent, qt(b, old, 3)),
            "net_old": qt(b, old, 2),
            "y_roe": ratio(f[p][1][1], par, f[p][1][3]),
            "y_revenue": growth(rev, b[old][1][0]),
            "y_total": growth(total, b[old][1][1]),
            "y_growth": growth(net, b[old][1][2]),
            "y_parent": growth(par, b[old][1][3]),
            "ttm_parent": tpar,
            "ttm_net": tnet,
            "ttm_adj": tadj,
            "ttm_cfo": tcf,
            "annual_parent": b.get(year, ("", (nan,) * 4))[1][3],
            "debt": ratio(liab, assets),
            "cf_profit": ratio(tcf, tnet),
            "quality": ratio(tadj, tpar),
            "q_n": net,
            "assets": assets,
            "book": equity,
            "parent": par,
            "revenue": rev,
            "cfo": c[p][1][1],
            "ttm_roe": ratio(tadj, equity + a.get(old, ("", (nan, nan)))[1][1], 200),
            "old_positive": qt(b, old, 2) > 0,
            "adj_profit": f[p][1][1],
        }
        try:
            rec["ttm_growth"] = growth(tnet, lastttm(b, 2))
            rec["ttm_revenue"] = growth(ttm(b, 0), lastttm(b, 0))
            rec["two_growth"] = 100 * ((tpar / lastttm(b, 3)) - 1) if lastttm(b, 3) > 0 else nan
            rec["adjusted_growth"] = growth(tadj, lastttm(f, 1))
        except KeyError:
            pass
        return rec
    except KeyError:
        return {}


def setup():
    global m, formation, groups
    m = Market()
    formation = sorted(set(m.months(PRE) + [m.dmap[START]]))
    groups = read_json(FROZEN / "source.json")["chunks"]


def build(idx):
    p = OUT / "panels" / f"p{idx:03d}.pkl"
    _sy, data, _, _, _ = load(FROZEN / groups[idx][0])
    records = []
    for s, (daily, ff) in data.items():
        if s in INDICES:
            continue
        i = m.ids[s]
        v = {t: {} for t in (7001, 7002, 7003, 7004, 7008)}
        count = 0
        fields = {}
        actions = []
        caps = {}
        for ann, typ, period, val in ff:
            if typ == 7004 and val[0] > 0:
                caps.setdefault(period, []).append((ann, val[0]))
        capdates = sorted(caps)

        def shares_for_day(d, asof, capdates=capdates, caps=caps):
            k = bisect_right(capdates, d)
            for pday in reversed(capdates[:k]):
                for announced, shares in reversed(caps[pday]):
                    if announced <= asof:
                        return shares
            return nan

        for j in np.nonzero((m.ex[i] != 0) | (m.split[i] != 0))[0]:
            actions.append((int(j), int(m.dates[j]), float(m.ex[i, j]), float(m.split[i, j])))
        for j in formation:
            d = m.days[j]
            day = m.days[j - 1]
            stamp = int(m.dates[j - 1])
            if (
                m.dates[j] - m.first[i] < 300
                or m.halt[i, j]
                or m.st[i, j]
                or not m.cl[i, j - 1] > 0
            ):
                continue
            close = m.cl[i, j - 1]
            changed = False
            while count < len(ff) and ff[count][0] <= day:
                pub, typ, period, val = ff[count]
                count += 1
                v[typ][period] = (pub, val)
                if typ != 7004:
                    changed = True
            if changed:
                fields = report(v)
            if (
                fields
                and (date.fromisoformat(day) - date.fromisoformat(str(fields["report"]))).days > 240
            ):
                fields = {}
            cap = shares_for_day(day, day)
            mv = cap * close
            gross = raw = adjusted = 0.0
            mult = 1.0
            annual = [0.0, 0.0, 0.0]
            last = 0
            count_div = 0
            for k, ts, cash, bonus in reversed(actions):
                if k >= j:
                    continue
                if ts < stamp - 1095:
                    break
                mult *= 1 + bonus
                if cash > 0:
                    count_div += 1
                    n = shares_for_day(m.days[k - 1], day)
                    raw += cash
                    adjusted += cash / mult
                    gross += n * cash
                    annual[min(2, (stamp - ts) // 365)] += n * cash
                    if not last:
                        last = stamp - ts
            f = dict(
                d=d,
                sym=s,
                idx=i,
                asof=day,
                close=close,
                age=int(m.dates[j] - m.first[i]),
                cap=cap,
                mv=mv / 1e8,
                div3=gross,
                dy=ratio(gross, mv, 100),
                dy_raw=raw / close * 100,
                dy_adj=adjusted / close * 100,
                dy_1=ratio(annual[0], mv, 100),
                payers=sum(q > 0 for q in annual),
                dy_min=ratio(min(annual), mv, 100),
                count_div=count_div,
                last_div=last or nan,
                pe=ratio(mv, fields.get("ttm_parent", nan)),
                pe_tot=ratio(mv, fields.get("ttm_net", nan)),
                pe_lyr=ratio(mv, fields.get("annual_parent", nan)),
                pe_adj=ratio(mv, fields.get("ttm_adj", nan)),
                cf_div=ratio(fields.get("ttm_cfo", nan), gross, 3),
                payout=ratio(gross, fields.get("ttm_parent", nan), 1 / 3),
                mom=ratio(m.tr[i, j - 21], m.tr[i, j - 127]) - 1,
                liquidity=np.mean(m.turn[i, j - 21 : j - 1]) / 1e6,
                **fields,
            )
            records.append(f)
    df = pd.DataFrame(records)
    df.to_pickle(p)
    return len(df)


def merge():
    files = sorted((OUT / "panels").glob("p*.pkl"))
    assert len(files) == len(read_json(FROZEN / "source.json")["chunks"])
    df = pd.concat([pd.read_pickle(p) for p in files], ignore_index=True)
    df = df.sort_values(["d", "sym"], kind="stable").reset_index(drop=True)
    assert (
        df.publication.dropna()
        <= df.loc[df.publication.notna(), "asof"].str.replace("-", "").astype(int)
    ).all()
    assert not (df["asof"] >= df.d).any()
    df["peg"] = df.pe / df.q_growth
    df["peg_y"] = df.pe / df.y_growth
    df["peg_par"] = df.pe / df.q_parent
    df["peg_t"] = df.pe / df.ttm_growth
    df["ann_yield"] = df.dy / 3
    df["cfp"] = df.ttm_cfo / df.mv / 1e8
    df["cf_assets"] = df.ttm_cfo / df.assets
    df["payout_1"] = df.dy_1 * df.pe / 100
    df = df.replace([np.inf, -np.inf], np.nan)
    print(
        df.shape,
        df.d.nunique(),
        df.groupby("d")[["sym", "report", "dy", "q_growth", "q_revenue", "pe", "q_roe"]]
        .count()
        .iloc[[0, 12, 24, 36, 48, 60, 69, 70, -4, -3, -2, -1]],
    )
    print(df[df.d == "2026-12-01"].report.value_counts().head())
    df.to_pickle(OUT / "panel.pkl")
    export(
        df.assign(
            complete=df[["dy", "q_growth", "q_revenue", "q_roe"]].notna().all(axis=1),
            dividends=df.dy > 0,
        )
        .groupby("d")
        .agg(
            eligible=("sym", "size"),
            has_report=("report", "count"),
            positive_pe=("pe", "count"),
            positive_dividend=("dividends", "sum"),
            complete=("complete", "sum"),
            latest_report=("report", "max"),
            last_publication=("publication", "max"),
        )
        .reset_index(),
        "coverage",
    )


if __name__ == "__main__":
    (OUT / "panels").mkdir(exist_ok=True)
    if "merge" not in sys.argv:
        n = len(read_json(FROZEN / "source.json")["chunks"])
        with ProcessPoolExecutor(max_workers=7, initializer=setup) as pool:
            jobs = [pool.submit(build, idx) for idx in range(n)]
            for j, f in enumerate(as_completed(jobs)):
                x = f.result()
                if j % 10 == 0:
                    print(j + 1, n, x, flush=True)
    merge()
