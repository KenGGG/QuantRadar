"""Replay frozen paper-one hedge targets at a round-trip two-per-mille fee."""
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from v2_hmm_audit_accounts import BASE, ROOT

sys.path.insert(0, str(ROOT / "backend"))
from quantradar2.hmm_accounts import account_metrics, fractional_book


def main():
    panel = BASE / "stock-panel-v2"
    dates = json.loads((panel / "dates.json").read_text())
    symbols = json.loads((panel / "symbols.json").read_text())
    prices = pd.DataFrame(np.load(panel / "economic_close.npy"), index=dates, columns=symbols)
    prices = prices.loc["2007-02-01":"2018-08-15"].copy()
    benchmark = pd.read_csv(BASE / "intake/000905.SH.csv").set_index("date").close
    prices["CSI500_INDEX"] = benchmark / benchmark.iloc[0]

    output = BASE / "hedge-round-trip-fee-v1"
    accounts = []
    for folder, name in [
        ("industry-accounts-june2007-v1", "industry_float_june2007_proxy_hedge"),
        ("industry-accounts-june2007-v1", "industry_total_june2007_proxy_hedge"),
        ("stock-accounts-v2", "buffered_index_hedge"),
    ]:
        source = BASE / folder / name / "targets.csv"
        targets = pd.read_csv(source)
        schedule = {day: group.set_index("symbol").weight for day, group in targets.groupby("date")}
        baseline, _ = fractional_book(prices, schedule, cost=.002)
        np.testing.assert_allclose(baseline.nav, pd.read_csv(source.with_name("daily.csv")).nav, rtol=1e-11)
        ledger, trades = fractional_book(prices, schedule, cost=.001)
        directory = output / (name + "_round_trip_fee")
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "targets.csv").write_bytes(source.read_bytes())
        for filename, data in [("daily.csv", ledger), ("trades.csv", trades)]:
            data.to_csv(directory / filename, index=False, float_format="%.17g", lineterminator="\n")
        accounts.append({
            "id": directory.name,
            "cost_each_side": .001,
            "source_targets": str(source.relative_to(BASE)),
            "metrics": account_metrics(ledger),
            "files": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(directory.glob("*.csv"))},
        })
    (output / "result.json").write_text(json.dumps({
        "strict_reproduction_accepted": False, "accounts": accounts,
    }, indent=2, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
