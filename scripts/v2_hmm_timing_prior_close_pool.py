"""Compare close-t forecasts against the prior close's profitability pool."""

import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from quantradar2.hmm_timing import (
    state_pool_signals,
    timing_book,
    timing_metrics,
    virtual_state_wealth,
)

EVIDENCE = ROOT / "var/quantradar2/research/hmm-papers"
MARKETS = (("CSI300", 9, "2014-01-02"), ("SP500", 4, "2007-01-03"))


def compare_market(market, state_count, start):
    directory = EVIDENCE / "timing-models-v3" / f"{market}-published_six-{state_count}"
    forecasts = pd.read_csv(directory / "states.csv", index_col="date").forecast
    prices = pd.read_csv(EVIDENCE / "timing-inputs-v1" / f"{market}.csv", index_col="date")
    bars = prices.loc[forecasts.index]
    wealth = virtual_state_wealth(bars.open, bars.close, forecasts, state_count)
    cutoff = bars.index.get_loc(start)
    baseline, pool = state_pool_signals(forecasts, *wealth, cutoff - 1)
    prior_pool = np.vstack([np.zeros((1, state_count), dtype=bool), pool[:-1]])
    targets = prior_pool[np.arange(len(forecasts)), forecasts.to_numpy()].astype(int)
    ledger, trades = timing_book(bars, pd.Series(targets, index=bars.index), start=start)
    executed_signals = slice(cutoff - 1, -1)
    return dict(
        timing_metrics(ledger, trades),
        changed_targets=int((baseline[executed_signals] != targets[executed_signals]).sum()),
    )


def main():
    results = {market: compare_market(market, count, start) for market, count, start in MARKETS}
    output = EVIDENCE / "TIMING_BR_PRIOR_CLOSE_POOL_ORDERING.json"
    output.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
