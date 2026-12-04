"""Budgeted per-index discovery and frozen chronological validation."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

import data
import strategy

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[1]))
from loop import metrics, simulate

INDEXES = ("spx", "ndx")
CONTROLS = ("hold", "hold50", "ma200")
STAGES = {"forward": ("2015-01-01", "2019-12-31"), "retrospective": ("2020-01-01", None)}
BASE = .001
COSTS = (BASE, .0025, .005)
MAX_TRIALS = 24
MAX_ROUNDS = 3


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def store(path, payload):
    path.write_text(json.dumps(payload, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def hashes():
    paths = [Path(__file__), ROOT / "data.py", ROOT / "strategy.py", ROOT / "PROTOCOL.md",
             ROOT.parents[1] / "loop.py"]
    paths += [ROOT.parents[1] / "monthly-yahoo" / f"{index}-yahoo.csv" for index in INDEXES]
    return {p.name: digest(p) for p in paths}


def weights(frame, rule, fit_date):
    if rule == "hold":
        return pd.Series(1., index=frame.index), {}
    if rule == "hold50":
        return pd.Series(.5, index=frame.index), {}
    if rule == "ma200":
        return frame.close.gt(frame.close.rolling(200).mean()).astype(float), {}
    previous = frame.index[frame.index < fit_date][-1]
    target, meta = strategy.fit_predict(frame, rule, previous, predict_start=previous)
    if target.empty or not target.index.is_monotonic_increasing or not target.index.is_unique:
        raise ValueError(f"Empty or unordered signal output: {rule}/{fit_date}")
    if not (target.between(0, 1)).all():
        raise ValueError(f"Invalid target: {rule}/{fit_date}")
    return target, meta


def align(frame, target):
    inputs = frame[["close"]].copy()
    # Daily closes are executable proxies. Signal close is always strictly earlier.
    right = target.rename("target").to_frame().assign(source=target.index)
    inputs = pd.merge_asof(inputs, right, left_index=True, right_index=True,
                           direction="backward", allow_exact_matches=False)
    inputs["target"] = inputs.target.fillna(0.)
    inputs["raw_open"] = inputs["close"]
    inputs["price"] = inputs["close"]
    inputs["can_trade"] = True
    used = inputs.source.notna()
    if not (inputs.loc[used, "source"] < inputs.index[used]).all():
        raise ValueError("A signal is contemporaneous with execution")
    return inputs


def account(frame, rule, start, end, cost):
    visible = frame.loc[:end] if end else frame
    fit_date = pd.Timestamp(start)
    target, meta = weights(visible, rule, fit_date)
    prepared = align(visible, target).loc[start:end]
    return simulate(prepared, cost), target.loc[target.index >= frame.index[frame.index < fit_date][-1]], meta


def relative(row, control):
    return row["cagr"] - control["cagr"] + .75 * (control["max_drawdown"] - row["max_drawdown"])


def annual_accounts(frame, rule):
    rows = []
    for year in range(2000, 2015):
        start, end = f"{year}-01-01", f"{year}-12-31"
        ledger, _, meta = account(frame, rule, start, end, BASE)
        rows.append(dict(year=year, fit=meta, **metrics(ledger)))
    return rows


def develop_index(index, frame):
    baselines = {rule: annual_accounts(frame, rule) for rule in CONTROLS}
    proposals = [dict(rule=rule, parent=None, rationale="Initial Feature/Strategy hypothesis")
                 for rule in strategy.seed_rules()]
    results, rounds = {}, []
    best_score = -np.inf
    stop = "round_budget"
    for number in range(1, MAX_ROUNDS + 1):
        tested = []
        for proposal in proposals:
            rule = proposal["rule"]
            if rule in results:
                continue
            if len(results) == MAX_TRIALS:
                stop = "trial_budget"
                break
            annual = annual_accounts(frame, rule)
            advantages = {k: [relative(a, b) for a, b in zip(annual, v, strict=True)]
                          for k, v in baselines.items()}
            worst = [min(x) for x in zip(*advantages.values(), strict=True)]
            score = float(np.median(worst))
            win_rate = float(np.mean(np.array(worst) > 0))
            eligible = score > 0 and win_rate >= .55
            toughest = min(advantages, key=lambda k: np.median(advantages[k]))
            hold_dd = np.median([r["max_drawdown"] for r in baselines["hold"]])
            candidate_dd = np.median([r["max_drawdown"] for r in annual])
            hold_cagr = np.median([r["cagr"] for r in baselines["hold"]])
            candidate_cagr = np.median([r["cagr"] for r in annual])
            if eligible:
                failure = "eligible"
            elif candidate_dd >= hold_dd:
                failure = "drawdown did not improve"
            elif candidate_cagr < hold_cagr:
                failure = "participation or return drag"
            else:
                failure = "inconsistent yearly excess or stronger simple control"
            results[rule] = dict(proposal, round=number, score=score, win_rate=win_rate,
                                 eligible=eligible, failure=failure, strongest_control=toughest,
                                 median_cagr=float(candidate_cagr), median_drawdown=float(candidate_dd),
                                 years=annual, yearly_worst_advantage=worst)
            tested.append(rule)
        rounds.append(dict(number=number, tested=tested))
        if not tested:
            stop = "no_untried_hypothesis"
            break
        ranked = sorted(results.values(), key=lambda r: (-r["score"], r["rule"]))
        current_score = ranked[0]["score"]
        if number >= 2 and current_score - best_score < .002:
            stop = "improvement_under_20bp"
            break
        if len(results) >= MAX_TRIALS:
            stop = "trial_budget"
            break
        best_score = current_score
        proposals = strategy.propose_round(ranked[:2], number + 1)
        rounds[-1]["next_proposals"] = proposals
    ranked = sorted(results.values(), key=lambda r: (-r["score"], r["rule"]))
    selected = next((r for r in ranked if r["eligible"]), ranked[0])
    return dict(index=index, selected=selected["rule"], development_pass=selected["eligible"],
                stop=stop, rounds=rounds, baselines=baselines, trials=ranked)


def paired_pvalue(candidate, control, seed=20261106):
    relative_log = np.diff(np.log(np.r_[1., candidate])) - np.diff(np.log(np.r_[1., control]))
    n = len(relative_log)
    block = 63
    rng = np.random.default_rng(seed)
    origins = rng.integers(0, n, size=(1999, (n + block - 1) // block))
    sampled = (origins[..., None] + np.arange(block)) % n
    draws = (relative_log - relative_log.mean())[sampled.reshape(1999, -1)[:, :n]].mean(axis=1)
    return float((1 + (draws >= relative_log.mean()).sum()) / 2000)


def stage_accounts(index, frame, rule, stage, start, end):
    all_metrics, ledgers, targets, yearly = [], [], [], []
    base_ledgers = {}
    checks = {}
    for cost in COSTS:
        accounts = {}
        for method in (*CONTROLS, rule):
            ledger, target, fit = account(frame, method, start, end, cost)
            accounts[method] = metrics(ledger)
            all_metrics.append(dict(index=index, stage=stage, rule=method, cost=cost, **accounts[method]))
            if cost == BASE:
                ledgers.append(ledger.assign(index=index, stage=stage, rule=method))
                targets.append(target.rename("target").to_frame().assign(index=index, stage=stage, rule=method))
                base_ledgers[method] = ledger.nav.to_numpy()
        # Keep the same fitted stage rule, isolate calendar-year NAV accounts from that path.
        visible = frame.loc[:end] if end else frame
        inputs = {method: align(visible, weights(visible, method, pd.Timestamp(start))[0]).loc[start:end]
                  for method in (*CONTROLS, rule)}
        wins = []
        for year, part in inputs[rule].groupby(inputs[rule].index.year):
            if len(part) < 100:
                continue
            candidate = metrics(simulate(part, cost))
            controls = {m: metrics(simulate(inputs[m].loc[part.index], cost)) for m in CONTROLS}
            value = min(relative(candidate, b) for b in controls.values())
            wins.append(value > 0)
            yearly.append(dict(index=index, stage=stage, year=int(year), cost=cost, score=value))
        advantages = {m: relative(accounts[rule], accounts[m]) for m in CONTROLS}
        checks[str(cost)] = dict(score_vs_control=advantages, year_wins=int(sum(wins)), years=len(wins),
                                 lower_drawdown=accounts[rule]["max_drawdown"] < accounts["hold"]["max_drawdown"])
    p = {m: paired_pvalue(base_ledgers[rule], base_ledgers[m]) for m in CONTROLS}
    passed = all(min(check["score_vs_control"].values()) > 0 and check["lower_drawdown"]
                 and 2 * check["year_wins"] >= check["years"] for check in checks.values()
                 ) and all(value <= .05 / 12 for value in p.values())
    return all_metrics, ledgers, targets, yearly, dict(passed=passed, checks=checks, pvalues=p)


def load(index):
    frame = data.load_index(index)
    if not isinstance(frame.index, pd.DatetimeIndex):
        frame = frame.set_index(pd.to_datetime(frame.pop("date")))
    return frame.sort_index()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["develop", "validate"])
    parser.add_argument("--output", type=Path, default=ROOT / "results")
    args = parser.parse_args()
    out = args.output
    out.mkdir(parents=True, exist_ok=True)
    path = out / "seal.json"
    if args.phase == "develop":
        if path.exists():
            parser.error("Development already sealed; use a new output directory")
        results = {name: develop_index(name, load(name).loc[:"2014-12-31"]) for name in INDEXES}
        development = out / "development.json"
        store(development, results)
        store(path, dict(selected={k: v["selected"] for k, v in results.items()},
                         development_sha256=digest(development), inputs=hashes(), stages=STAGES))
        return
    seal = json.loads(path.read_text(encoding="utf-8"))
    dev = json.loads((out / "development.json").read_text(encoding="utf-8"))
    if seal["development_sha256"] != digest(out / "development.json") or seal["inputs"] != hashes():
        raise ValueError("Frozen inputs differ from seal")
    if (seal["selected"] != {k: v["selected"] for k, v in dev.items()}
            or seal["stages"] != {k: list(v) for k, v in STAGES.items()}):
        raise ValueError("Frozen selections or windows changed")
    summaries, ledgers, targets, years, gate = [], [], [], [], {}
    for index in INDEXES:
        frame = load(index)
        rule = seal["selected"][index]
        gate[index] = dict(rule=rule, development_pass=dev[index]["development_pass"], stages={})
        for stage, (start, end) in STAGES.items():
            s, l, t, y, q = stage_accounts(index, frame, rule, stage, start, end)
            summaries.extend(s)
            ledgers.extend(l)
            targets.extend(t)
            years.extend(y)
            gate[index]["stages"][stage] = q
        gate[index]["etf_gate_pass"] = bool(gate[index]["development_pass"] and
                                           all(s["passed"] for s in gate[index]["stages"].values()))
    pd.DataFrame(summaries).to_csv(out / "validation.csv", index=False)
    pd.DataFrame(years).to_csv(out / "validation_years.csv", index=False)
    for name, values in [("daily", ledgers), ("targets", targets)]:
        pd.concat(values).to_csv(out / f"{name}.csv.gz", index_label="date",
                                 compression={"method": "gzip", "mtime": 0})
    store(out / "qualification.json", gate)


if __name__ == "__main__":
    main()
