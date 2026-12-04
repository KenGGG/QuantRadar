"""Independent QDII audit of target causality and emitted base-cost metrics."""
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

import loop

root = Path(__file__).parent
series = pd.Series(np.exp(np.sin(np.arange(2000) / 11) / 10
                         + np.arange(2000) / 2000),
                   index=pd.bdate_range("2012-01-01", periods=2000))
specs = set(loop.SEEDS) | {"hold"} | set(loop.mutations(loop.SEEDS))
for spec in sorted(specs):
    target = loop.target(series, spec)
    for cut in (251, 500, 1000, 1499):
        pd.testing.assert_series_equal(target.iloc[:cut], loop.target(series.iloc[:cut], spec))

case = series.to_frame("close").assign(open=series * 1.005)
mapped = loop.account_inputs(case, case, "ma:200")
assert mapped.source.iloc[1:].tolist() == list(series.index[:-1])
ledger = loop.simulate(mapped, 0.001)
assert (ledger.cash >= -1e-10).all()
assert np.allclose(ledger.fee, 0.001 * ledger.notional)
assert np.allclose(ledger.nav, ledger.cash + ledger.shares * ledger.adjusted_close)

results = Path(sys.argv[1]) if len(sys.argv) > 1 else root / "results"
seal = json.loads((results / "selection.json").read_text())
dev = json.loads((results / "development.json").read_text())
assert seal["selected"] == {index: report["selected"] for index, report in dev["full"].items()}
assert hashlib.sha256((results / "development.json").read_bytes()).hexdigest() == seal["development_sha256"]
prior_file = results / "rejected-mapping" / "selection.json"
if prior_file.exists():
    prior = json.loads(prior_file.read_text())
    for field in ("selected", "development_sha256", "code_sha256", "final_start", "inputs"):
        assert seal[field] == prior[field], field
index_for_fund = {
    "513500": "spx", "159612": "spx", "159655": "spx", "513650": "spx",
    "513100": "ndx", "159941": "ndx", "513300": "ndx", "159501": "ndx",
    "159696": "ndx",
}
assert {fund: metadata["index"] for fund, metadata in seal["etfs"].items()} == index_for_fund
validation = pd.read_csv(results / "validation.csv")
for fund, expected_index in index_for_fund.items():
    assert set(validation.loc[validation.asset == fund, "index"]) == {expected_index}
daily = pd.read_csv(results / "daily.csv.gz", low_memory=False, float_precision="round_trip")
source_dates = {idx: pd.to_datetime(pd.read_csv(root / "data" / f"{idx}.csv").date).to_numpy()
                for idx in ("spx", "ndx")}
count = 0
for (asset, spec), group in daily.groupby(["asset", "spec"], sort=False):
    row = validation.loc[(validation.asset == asset) & (validation.spec == spec)
                         & (validation.cost == 0.001) & (validation.period == "sealed")]
    assert len(row) == 1, (asset, spec)
    nav = np.r_[1, group.nav.to_numpy()]
    returns = np.diff(nav) / nav[:-1]
    expected = [
        nav[-1] ** (250 / len(group)) - 1,
        np.max(1 - nav / np.maximum.accumulate(nav)),
        np.sqrt(250) * np.mean(returns) / np.std(returns, ddof=1) if np.std(returns) else np.nan,
        group.trade.astype(str).replace({"True": "1", "False": "0"}).astype(int).sum(),
        250 * group.turnover.sum() / len(group),
    ]
    assert np.allclose(row[["cagr", "max_drawdown", "sharpe", "trades", "turnover_per_year"]],
                       expected, equal_nan=True), (asset, spec, expected, row.to_dict("records"))
    if "+" not in asset:
        present = group.source.notna()
        assert (group.loc[present, "source"] < group.loc[present, "date"]).all()
        dates = source_dates[index_for_fund.get(asset, asset)]
        expected_dates = dates[np.searchsorted(dates, pd.to_datetime(group.loc[present, "date"]), side="left") - 1]
        assert np.array_equal(expected_dates, pd.to_datetime(group.loc[present, "source"]).to_numpy())
        assert np.allclose(group.nav, group.cash + group.shares * group.adjusted_close)
    count += 1
print(json.dumps({"causal_prefix_cases": 4 * len(specs),
                  "base_cost_accounts_recomputed": count}))
