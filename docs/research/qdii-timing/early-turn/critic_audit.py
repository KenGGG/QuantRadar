"""Independent recomputation for the frozen early-turn study."""
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

root = Path(__file__).resolve().parent
out = root / "results"
load = lambda file: json.loads(file.read_text(encoding="utf-8"))
sha = lambda content: hashlib.sha256(content).hexdigest()
old = load(out / "seal-before-serialization-fix.json")
new = load(out / "seal.json")
old_code = old["inputs"].pop("study.py")
new_code = new["inputs"].pop("study.py")
assert old == new
current = (root / "study.py").read_bytes()
assert sha(current) == new_code
monthly = pd.read_csv(root / "monthly_features.csv", parse_dates=["date"])
monthly = monthly.set_index(["index", "date"]).sort_index()
prior = current.replace(b"historical_pass=bool(qualified)", b"historical_pass=qualified")
assert sha(prior) == old_code, "Original study hash was not reproduced"
assert sha((out / "development.json").read_bytes()) == new["development"]

labels = pd.read_csv(root / "bull_labels.csv", parse_dates=[
    "trough", "bull_confirm", "peak", "bear_confirm",
    "trough_label_maturity", "peak_label_maturity", "episode_label_maturity",
])
for maturity, confirmation in (("trough_label_maturity", "bull_confirm"),
                               ("peak_label_maturity", "bear_confirm"),
                               ("episode_label_maturity", "bear_confirm")):
    known = labels[maturity].notna()
    assert (labels.loc[known, maturity] == labels.loc[known, confirmation]).all()
assert labels.loc[labels.ongoing, "episode_label_maturity"].isna().all()
features = pd.read_csv(root / "phase_features.csv", parse_dates=["maturity", "date"])
dev = features.partition == "development"
assert (features.loc[dev, "maturity"] < new["final_start"]).all()
assert (features.loc[dev, "date"] < new["final_start"]).all()

for episode in labels.itertuples():
    closes = monthly.loc[episode.index, "close"]
    if pd.notna(episode.bull_confirm):
        assert closes.loc[episode.bull_confirm] / closes.loc[episode.trough] >= 1.2
    if pd.notna(episode.bear_confirm):
        assert closes.loc[episode.bear_confirm] / closes.loc[episode.peak] <= .8
feature_cols = list(features.columns[11:])
source_features = monthly.reindex(pd.MultiIndex.from_frame(features[["index", "date"]]))
assert np.allclose(features[feature_cols], source_features[feature_cols])
rows = pd.read_csv(out / "validation.csv")
days = pd.read_csv(out / "daily.csv.gz", float_precision="round_trip", dtype={"asset": str}, low_memory=False)
accounts = 0
for (asset, rule), ledger in days.groupby(["asset", "rule"]):
    nav = np.r_[1., ledger.nav]
    returns = nav[1:] / nav[:-1] - 1
    cagr = nav[-1] ** (250 / len(ledger)) - 1
    dd = np.max(1 - nav / np.maximum.accumulate(nav))
    expected = [cagr, dd, cagr / dd if dd else np.nan,
                np.mean(returns) / np.std(returns, ddof=1) * np.sqrt(250),
                ledger.trade.sum(), 250 * ledger.turnover.sum() / len(ledger)]
    row = rows[(rows.asset == asset) & (rows.rule == rule) &
               (rows.window == "final") & (rows.cost == .001)]
    assert len(row) == 1
    assert np.allclose(expected, row.iloc[0][["cagr", "max_drawdown", "calmar", "sharpe",
                                            "trades", "turnover_per_year"]].to_numpy(dtype=float),
                       equal_nan=True)
    active = ledger.source.notna()
    assert (ledger.loc[active, "source"] < ledger.loc[active, "date"]).all()
    assert np.allclose(ledger.cash + ledger.shares * ledger.adjusted_close, ledger.nav)
    accounts += 1

qualifications = load(out / "qualification.json")
for code, qual in qualifications.items():
    passed = new["selected"] != "hold"
    for cost, diag in qual["diagnostics"].items():
        t = rows[(rows.asset == code) & (rows.cost == float(cost))].set_index(["window", "rule"])
        wins = []
        for window, value in diag["scores"].items():
            candidate = t.loc[window, qual["rule"]]
            score = min(candidate.cagr - t.loc[window, base].cagr +
                        .75 * (t.loc[window, base].max_drawdown - candidate.max_drawdown)
                        for base in ("hold", "hold50"))
            assert np.isclose(value, score)
            if window != "final":
                wins.append(score > 0)
        lower = t.loc["final", qual["rule"]].max_drawdown < t.loc["final", "hold"].max_drawdown
        assert lower == diag["lower_drawdown"]
        passed = passed and lower and diag["scores"]["final"] > 0 and sum(wins) >= 2
    assert passed == qual["historical_pass"] and not qual["live_qualified"]
print(f"{len(labels)} labels, {len(features)} phase rows, {accounts} ledger accounts, "
      f"{len(rows)} summary rows, {len(qualifications)} ETF qualification decisions")
