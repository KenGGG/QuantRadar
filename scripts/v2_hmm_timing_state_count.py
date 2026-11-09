"""Rank frozen BR fits by the sum of their qualifying states' returns."""

import hashlib
import json
from pathlib import Path
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from quantradar2.hmm_timing import profitable_states, virtual_state_wealth


BASE = ROOT / "var/quantradar2/research/hmm-papers"
MARKETS = (("CSI300", "2013-12-31"), ("SP500", "2006-12-31"))


def state_count_diagnostic(base):
    identities = {}
    rows = []

    def read_input(relative_path):
        path = base / relative_path
        identities[relative_path.as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
        return pd.read_csv(path, index_col="date")

    for market, split in MARKETS:
        bars = read_input(Path("timing-inputs-v1") / f"{market}.csv")
        for states in range(2, 14):
            directory = Path("timing-models-v3") / f"{market}-published_six-{states}"
            forecasts = read_input(directory / "states.csv")["forecast"]
            prices = bars.loc[forecasts.index]
            wealth, low, high = virtual_state_wealth(prices.open, prices.close, forecasts, states)
            train_end = int((forecasts.index <= split).sum()) - 1
            for rule in ("all_path_floor", "literal_exists"):
                for scope, t in (("train_end", train_end), ("whole_end", -1)):
                    qualified = profitable_states(wealth[t], low[t], high[t], interpretation=rule)
                    rows.append({
                        "market": market,
                        "states": states,
                        "scope": scope,
                        "rule": rule,
                        "qualified": int(qualified.sum()),
                        "sum_cumulative_return_pct": float(100 * (wealth[t, qualified] - 1).sum()),
                    })
    return {
        "scope": "Fixed causal BR state forecasts; state-return sum is not portfolio return; whole_end uses validation data",
        "inputs_sha256": identities,
        "rows": rows,
    }


if __name__ == "__main__":
    print(json.dumps(state_count_diagnostic(BASE), indent=2, allow_nan=False))
