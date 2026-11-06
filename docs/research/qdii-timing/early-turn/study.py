"""Two-phase early-turn research using causal next-session accounts."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from loop import account_inputs, frame, metrics, portfolio, simulate
import signals

FINAL = "2020-01-01"
SYMBOLS = {"spx": "513500", "ndx": "513100"}
CONTROLS = ("hold", "hold50", "daily20", "monthly20")
OUTPUT = ROOT / "results"


def save(name, obj):
    (OUTPUT / name).write_text(json.dumps(obj, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def price_path(index):
    return ROOT.parent / "monthly-yahoo" / f"{index}-yahoo.csv"


def etf_path(code):
    return ROOT.parent / "data" / f"{code}.csv"


def signatures():
    paths = [Path(__file__), ROOT / "signals.py", ROOT / "VALIDATION_PROTOCOL.md",
             ROOT.parent / "loop.py", *(price_path(i) for i in SYMBOLS),
             *(etf_path(c) for c in SYMBOLS.values())]
    return {p.name: digest(p) for p in paths}


def prepare(prices, asset, rule, proxy=False):
    if rule == "monthly20":
        complete = prices.loc[:'2026-10-31']
        months = complete.groupby(complete.index.to_period("M")).tail(1)
        return account_inputs(months, asset, "bear:20", proxy)
    control = {"hold": "hold", "hold50": "hold50", "daily20": "bear:20"}
    if rule in control:
        return account_inputs(prices, asset, control[rule], proxy)
    base = account_inputs(prices, asset, "hold", proxy)
    desired = signals.target(prices.close, rule)
    base["target"] = base.source.map(desired).fillna(0)
    return base


def score(row, benchmark):
    return row["cagr"] - benchmark["cagr"] + .75 * (benchmark["max_drawdown"] - row["max_drawdown"])


def develop():
    if (OUTPUT / "seal.json").exists():
        raise ValueError("Development already sealed. Use a new study for changes.")
    index = {name: frame(price_path(name), before=FINAL) for name in SYMBOLS}
    cache = {}

    def annual(rule):
        if rule not in cache:
            cache[rule] = {}
            for name, prices in index.items():
                mapped = prepare(prices, prices, rule, proxy=True).loc["1990":]
                cache[rule][name] = {
                    year: metrics(simulate(rows, .001))
                    for year, rows in mapped.groupby(mapped.index.year) if len(rows) >= 200
                }
        return cache[rule]

    def choose(cutoff):
        previous = {}
        pending = signals.seeds()
        for round_number in (1, 2):
            for rule in pending:
                if rule in previous:
                    continue
                observations = {}
                for name, years in annual(rule).items():
                    observations[name] = [
                        min(score(m, annual(base)[name][y]) for base in ("hold", "hold50"))
                        for y, m in years.items() if y < cutoff
                    ]
                summary = {k: {"median": float(np.median(v)),
                               "positive_fraction": float(np.mean(np.array(v) > 0))}
                           for k, v in observations.items()}
                rank = min(x["median"] for x in summary.values())
                eligible = rank > 0 and all(x["positive_fraction"] >= .55 for x in summary.values())
                previous[rule] = dict(rule=rule, round=round_number, score=rank,
                                      indexes=summary, eligible=eligible,
                                      reason="eligible" if eligible else "nonpositive median or fewer than 55% wins")
            ranked = sorted(previous.values(), key=lambda a: (-a["score"], a["rule"]))
            pending = [child for x in ranked[:2] for child in signals.mutate(x["rule"])]
        chosen = next((x["rule"] for x in ranked if x["eligible"]), "hold")
        return dict(cutoff=cutoff, selected=chosen, diagnostic=ranked[0]["rule"], hypotheses=ranked)

    folds, rolling = [], []
    for year in range(2010, 2020):
        fold = choose(year)
        folds.append(fold)
        for rule in dict.fromkeys([fold["selected"], *CONTROLS]):
            for index_name, results in annual(rule).items():
                rolling.append(dict(year=year, asset=index_name, rule=rule, **results[year]))
    chosen = choose(2020)
    save("development.json", dict(full=chosen, expanding=folds))
    pd.DataFrame(rolling).to_csv(OUTPUT / "expanding.csv", index=False)
    save("seal.json", dict(selected=chosen["selected"], diagnostic=chosen["diagnostic"],
                           final_start=FINAL, inputs=signatures(),
                           development=digest(OUTPUT / "development.json")))


def validate():
    seal = json.loads((OUTPUT / "seal.json").read_text())
    dev = json.loads((OUTPUT / "development.json").read_text())["full"]
    if (seal["inputs"] != signatures() or seal["development"] != digest(OUTPUT / "development.json")
            or seal["final_start"] != FINAL or any(seal[k] != dev[k] for k in ("selected", "diagnostic"))):
        raise ValueError("Invalid seal")
    windows = {"final": (FINAL, None), "2020-21": (FINAL, "2021-12-31"),
               "2022": ("2022-01-01", "2022-12-31"), "2023+": ("2023-01-01", None)}
    rules = dict.fromkeys([*CONTROLS, seal["selected"], seal["diagnostic"]])
    rows, ledgers = [], []
    for name, code in SYMBOLS.items():
        prices = frame(price_path(name))
        etf = frame(etf_path(code))
        for asset_name, source in ((name, prices), (code, etf)):
            for rule in rules:
                aligned = prepare(prices, source, rule, proxy=asset_name == name)
                for window, (start, end) in windows.items():
                    for cost in (.001, .0025, .005):
                        ledger = simulate(aligned.loc[start:end], cost)
                        rows.append(dict(asset=asset_name, rule=rule, window=window, cost=cost, **metrics(ledger)))
                        if window == "final" and cost == .001:
                            ledgers.append(ledger.assign(asset=asset_name, rule=rule))
    results = pd.DataFrame(rows)
    results.to_csv(OUTPUT / "validation.csv", index=False)
    pd.concat(ledgers).to_csv(OUTPUT / "daily.csv.gz", compression={"method":"gzip","mtime":0})
    checks = {}
    for code in SYMBOLS.values():
        qualified = seal["selected"] != "hold"
        rule = seal["selected"] if qualified else seal["diagnostic"]
        subset = results[results.asset == code]
        wins = {}
        for cost in (.001, .0025, .005):
            tab = subset[subset.cost == cost].set_index(["window", "rule"])
            advantages = {w: min(score(tab.loc[(w, rule)], tab.loc[(w, baseline)])
                                 for baseline in ("hold", "hold50")) for w in windows}
            lower = bool(tab.loc[("final", rule)].max_drawdown < tab.loc[("final", "hold")].max_drawdown)
            wins[str(cost)] = dict(scores=advantages, lower_drawdown=lower)
            qualified &= lower and advantages["final"] > 0 and sum(
                v > 0 for k, v in advantages.items() if k != "final") >= 2
        checks[code] = dict(rule=rule, historical_pass=bool(qualified), live_qualified=False, diagnostics=wins)
    save("qualification.json", checks)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["develop", "validate"])
    args = parser.parse_args()
    OUTPUT.mkdir(exist_ok=True)
    (develop if args.phase == "develop" else validate)()
