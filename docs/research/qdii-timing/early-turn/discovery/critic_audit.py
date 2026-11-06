"""Independent numeric audit of the frozen discovery outputs."""
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

root = Path(__file__).resolve().parent
out = root / "results"
read = lambda name: json.loads((out / name).read_text())
seal, dev, gate = (read(name) for name in ("seal.json", "development.json", "qualification.json"))
assert hashlib.sha256((out / "development.json").read_bytes()).hexdigest() == seal["development_sha256"]
assert seal["selected"] == {index: value["selected"] for index, value in dev.items()}
fits = 0
for value in dev.values():
    assert len(value["rounds"]) <= 3 and len(value["trials"]) <= 24
    assert sum(len(r["tested"]) for r in value["rounds"]) == len(value["trials"])
    for trial in value["trials"]:
        assert [y["year"] for y in trial["years"]] == list(range(2000, 2015))
        for year in trial["years"]:
            fit = year["fit"]
            if "max_maturity" in fit:
                assert pd.Timestamp(fit["max_maturity"]) < pd.Timestamp(fit["fit_end"]) < pd.Timestamp(year["start"])
                fits += 1
summary = pd.read_csv(out / "validation.csv")
daily = pd.read_csv(out / "daily.csv.gz", float_precision="round_trip")
yearly = pd.read_csv(out / "validation_years.csv")
controls = ("hold", "hold50", "ma200")
accounts = 0
for (index, stage, rule), account in daily.groupby(["index", "stage", "rule"]):
    nav = np.r_[1., account.nav]
    returns = nav[1:] / nav[:-1] - 1
    cagr = nav[-1] ** (250 / len(account)) - 1
    dd = np.max(1 - nav / np.maximum.accumulate(nav))
    row = summary.query("index == @index and stage == @stage and rule == @rule and cost == 0.001")
    assert len(row) == 1
    expected = (cagr, dd, account.trade.sum(), 250 * account.turnover.sum() / len(account))
    assert np.allclose(expected, row[["cagr", "max_drawdown", "trades", "turnover_per_year"]])
    assert (account.source < account.date).all()
    assert np.allclose(account.cash + account.shares * account.adjusted_close, account.nav)
    accounts += 1

tests = 0
for index, result in gate.items():
    rule = result["rule"]
    assert result["development_pass"] == dev[index]["development_pass"]
    for stage, detail in result["stages"].items():
        navs = daily.query("index == @index and stage == @stage").pivot(index="date", columns="rule", values="nav")
        logs = np.diff(np.log(np.vstack((np.ones(len(navs.columns)), navs))), axis=0)
        loc = {column: i for i, column in enumerate(navs.columns)}
        for control in controls:
            excess = logs[:, loc[rule]] - logs[:, loc[control]]
            mean = excess.mean()
            n = len(excess)
            centered = excess - mean
            rng = np.random.default_rng(20261106)
            greater = 0
            for origins in rng.integers(n, size=(1999, (n + 62) // 63)):
                path = np.concatenate([np.take(centered, np.arange(start, start + 63), mode="wrap")
                                       for start in origins])[:n]
                greater += path.mean() >= mean
            assert (greater + 1) / 2000 == detail["pvalues"][control]
            tests += 1
        for cost, check in detail["checks"].items():
            cost = float(cost)
            table = summary.query("index == @index and stage == @stage and cost == @cost").set_index("rule")
            candidate = table.loc[rule]
            for control in controls:
                base = table.loc[control]
                score = candidate.cagr - base.cagr + .75 * (base.max_drawdown - candidate.max_drawdown)
                assert np.isclose(score, check["score_vs_control"][control])
            assert check["lower_drawdown"] == (candidate.max_drawdown < table.loc["hold"].max_drawdown)
            scores = yearly.query("index == @index and stage == @stage and cost == @cost").score
            assert len(scores) == check["years"]
            assert (scores > 0).sum() == check["year_wins"]
        assert detail["passed"] == (
            all(min(c["score_vs_control"].values()) > 0 and c["lower_drawdown"] and 2 * c["year_wins"] >= c["years"]
                for c in detail["checks"].values()) and
            all(p <= .05 / 12 for p in detail["pvalues"].values())
        )
    assert result["etf_gate_pass"] == (result["development_pass"] and all(s["passed"] for s in result["stages"].values()))
print(json.dumps(dict(fit_maturity_rows=fits, base_ledgers=accounts, block_bootstrap_tests=tests,
                      summary_rows=len(summary), yearly_rows=len(yearly))))

import data
import strategy

prefix_checks = 0
for index, rule in seal["selected"].items():
    frame = data.load_index(index)
    for cutoff in ("2014-12-31", "2019-12-31"):
        boundary = frame.loc[:cutoff].index[-1]
        live_day = frame.index[frame.index.get_loc(boundary) + 100]
        prices = frame.close.copy()
        prices.loc[prices.index > live_day] *= 0.60
        disturbed = data.causal_features(prices).join(data.horizon_labels(prices))
        original, original_fit = strategy.fit_predict(frame, rule, boundary)
        changed, changed_fit = strategy.fit_predict(disturbed, rule, boundary)
        pd.testing.assert_series_equal(original.loc[:live_day], changed.loc[:live_day])
        for field in ("coefficients", "max_maturity", "train_rows"):
            assert original_fit[field] == changed_fit[field]
        prefix_checks += 1
print(f"{prefix_checks} actual-price future-tail perturbation checks")
