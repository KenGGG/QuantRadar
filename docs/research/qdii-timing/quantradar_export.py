"""Export QDII daily NAV in QuantRadar's research metrics format."""
import argparse
import json
from pathlib import Path
import sys

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "backend"))
from quantradar2.research import metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    parser.add_argument("asset")
    parser.add_argument("spec")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    daily = pd.read_csv(args.ledger, usecols=["asset", "spec", "date", "nav"], dtype={"asset": str})
    subset = daily.loc[(daily.asset == args.asset) & (daily.spec == args.spec), ["date", "nav"]]
    if subset.empty or not subset.date.is_unique:
        parser.error("select exactly one nonempty daily account")
    subset = subset.sort_values("date").assign(returns_pct=lambda x: (x.nav - 1) * 100)
    subset[["date", "returns_pct"]].to_csv(args.output, index=False)
    print(json.dumps(metrics(args.output), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
