"""Explicitly exploratory tests, kept outside the original 108-configuration grid."""

from collections import defaultdict
from dataclasses import replace
from functools import lru_cache

import numpy as np
from scipy.stats import rankdata

from . import BASE, save
from .attribution import corr, features, forward, ranked, total_returns
from .experiments import brief, by_year, span, table
from .panel import SECTORS, Panel
from .sim import Case, Research, schedule
from .stats import compare, hac

TESTS = {
    "base": "原排序",
    "cfo_pos": "近四季经营净现金流为正",
    "exbank_cfo": "金融地产保留原规则，其余加现金流门槛",
    "lowvol": "冷温排名加入低波动",
    "div": "冷温排名加入现金股息率",
    "both": "冷温同时加入低波动和股息率",
    "screen": "冷温先剔除波动最高两成",
    "quality": "冷温加入盈利收益率与现金流市值比",
    "sector1": "名单每行业最多一只",
    "sector2": "名单每行业最多两只",
    "no_hot_growth": "只取消热市的净利增速门槛",
    "no_cold_growth": "只取消冷温的净利增速门槛",
    "net_cash": "以单季经营净现金流为正代替流入倍数",
    "buffer0": "取消第六名缓冲位",
}


class Exploratory(Research):
    def __init__(self, p):
        super().__init__(p)
        self.stock_returns = total_returns(p)

    @lru_cache(maxsize=900)
    def scores(self, t):
        return features(self.p, self.extras(), t, self.stock_returns)

    @lru_cache(maxsize=4000)
    def sorted_pool(self, t, state, variant):
        if variant == "no_hot_growth":
            return super().sorted_pool(t, state, "no_growth" if state == "hot" else "base")
        if variant == "no_cold_growth":
            return super().sorted_pool(t, state, "base" if state == "hot" else "no_growth")
        if variant == "exbank_cfo":
            order = super().sorted_pool(t, state, "base")
            return tuple(j for j in order if self.p.sector[t, j] == 7 or self.extras()["ttm_cfo"][t, j] > 0)
        if variant not in ("lowvol", "div", "both", "screen", "quality"):
            return super().sorted_pool(t, state, variant)
        order = super().sorted_pool(t, state, "base")
        if not order or state == "hot":
            return order
        fields = self.scores(t)
        ids = list(order)

        # Ranks on candidates only. Missing secondary features receive mid-rank.
        def score(key):
            x = fields[key][ids]
            ok = np.isfinite(x)
            r = np.zeros(len(ids))
            if ok.sum() > 1:
                r[ok] = (rankdata(x[ok]) - 0.5) / ok.sum() - 0.5
            return r

        initial = (0.5 + np.arange(len(ids))[::-1]) / len(ids) - 0.5
        if variant == "screen":
            return tuple(i for i, rank in zip(order, score("risk")) if rank >= -0.3)
        if variant == "quality":
            mix = 0.6 * initial + 0.2 * score("net") + 0.2 * score("ep")
        elif variant == "both":
            mix = 0.6 * initial + 0.2 * score("risk") + 0.2 * score("dividend")
        else:
            mix = 0.75 * initial + 0.25 * score("risk" if variant == "lowvol" else "dividend")
        return tuple(ids[j] for j in np.argsort(-mix, kind="stable"))


def sector_bridge(r):
    p = r.p
    a, b = r.start, r.end
    ts = schedule(p, a, b, "M")
    effects = defaultdict(float)
    active = defaultdict(float)
    invested = defaultdict(float)
    for t, u in zip(ts, np.r_[ts[1:], b + 1]):
        ret = forward(p, t, u - 1)
        pool = p.valid[t] & np.isfinite(ret)
        avg = ret[pool].mean()
        weights = np.zeros(len(p.codes))
        for name, qty in r.hold[t - a - 1].items():
            j = p.idx[name]
            weights[j] = qty * p.opening[t, j] / r.nav[t - a - 1]
        for k in range(1, 11):
            ix = pool & (p.sector[t] == k)
            if ix.any():
                w = weights[ix].sum()
                spread = ret[ix].mean() - avg
                # Active sector allocation relative to the same amount allocated
                # in proportion to each sector's number of eligible stocks.
                tilting = w - ix.sum() / pool.sum() * weights[pool].sum()
                active[k] += tilting
                invested[k] += w
                effects[k] += tilting * spread * r.nav[t - a - 1]
    return sorted(
        [
            dict(
                name=SECTORS[k],
                weight=100 * invested[k] / len(ts),
                tilt=100 * active[k] / len(ts),
                effect=effects[k],
            )
            for k in effects
        ],
        key=lambda x: -x["effect"],
    )


def screen_ic(s, r):
    p = r.p
    ts = schedule(p, r.start, r.end, "M")
    sample = []
    for j, (t, u) in enumerate(zip(ts, np.r_[ts[1:], r.end + 1])):
        if p.month[t] == p.month[t - 1] or p.day[u - 1] < 20:
            continue
        state = r.decisions[j]["state"]
        pool = s.sorted_pool(t, state, "base")
        ids = list(pool)
        y = forward(p, t, u - 1)[ids]
        if len(ids) >= 6:
            score = -np.arange(len(ids), dtype=float)
            sample.append(
                dict(
                    day=str(p.days[t]),
                    n=len(ids),
                    state=state,
                    ic=corr(score, ranked(y)),
                    advantage=float(100 * (y[:5].mean() - y.mean())),
                )
            )
    return {
        k: dict(
            ic=hac([q["ic"] for q in sample if q["state"] in states]),
            advantage=hac([q["advantage"] for q in sample if q["state"] in states]),
        )
        for k, states in (("value", ("cold", "warm")), ("hot", ("hot",)), ("all", ("cold", "warm", "hot")))
    }


def exclusions(r):
    p = r.p
    dates = p.year[r.start + 1 : r.end + 1]
    log = np.diff(np.log(r.nav))
    top = np.argsort(log)
    years = by_year(p, r.start, r.end, r.nav)
    best = sorted(years, key=years.get, reverse=True)
    return dict(
        best_years=best[:2],
        without_best_years=float(
            100 * np.expm1(log[~np.isin(dates, list(map(int, best[:2])))].mean() * 250)
        ),
        without_5_best_days=float(100 * np.expm1(log[top[:-5]].mean() * 250)),
        drop_best_and_worst=float(100 * np.expm1(log[top[5:-5]].mean() * 250)),
        pos_years=int(sum(x > 0 for x in years.values())),
        years=len(years),
    )


def offsets(s, a, b):
    tests = []
    full = s.run(Case(), a, b)
    for k in range(0, 15):
        trial = s.run(Case(shift=k), a, b)
        v = trial.stats()
        tests.append(dict(offset=k, cagr=v["cagr"], dd=v["dd"], annual_turnover=v["turnover"]))
    if abs(full.stats()["cagr"] - tests[0]["cagr"]) > 0.0001:
        raise ValueError("Calendar simulation mismatch")
    return tests


def run(label, groups):
    folder = BASE / "results"
    s = Exploratory(Panel(label))
    p = s.p
    for group in groups:
        a, b = span(p, group)
        rows, monthly = {}, {}
        out = dict(offsets=offsets(s, a, b), sector={}, stress={}, selection={}, exclude={})
        for size in ("strict", "legacy"):
            trial = s.run(Case(size=size), a, b, detail=True)
            out["sector"][size] = sector_bridge(trial)
            out["selection"][size] = screen_ic(s, trial)
            out["exclude"][size] = exclusions(trial)
        for key in TESTS:
            case = Case(buffer=0) if key == "buffer0" else Case(variant=key)
            r = s.run(case, a, b, detail=True)
            shifts = [s.run(replace(case, shift=i), a, b).stats()["cagr"] for i in range(1, 5)]
            no = s.run(replace(case, omit=(r.stocks[0]["code"],)), a, b)
            high = s.run(replace(case, cost=2), a, b)
            delay = s.run(replace(case, lag=1), a, b)
            rows[key] = dict(
                **brief(r),
                offsets=shifts,
                median=float(np.median([r.stats()["cagr"]] + shifts)),
                omit=no.stats()["cagr"],
                omitted=r.stocks[0]["code"],
                cost2=high.stats()["cagr"],
                lag=delay.stats()["cagr"],
            )
            monthly[key] = r.monthly()
        tests = compare(monthly, "base")
        for k in TESTS:
            rows[k].update(tests[k])
        out["stress"] = rows
        table(
            folder / (group + "_additional.csv"),
            [
                dict(key=k, title=TESTS[k], **{v: y for v, y in row.items() if not isinstance(y, dict)})
                for k, row in rows.items()
            ],
        )
        save(folder / (group + "_additional.json"), out)
        print("exploratory", group, len(rows), rows["base"]["cagr"], rows["cfo_pos"]["cagr"])


if __name__ == "__main__":
    import sys

    run(sys.argv[1], sys.argv[2:])
