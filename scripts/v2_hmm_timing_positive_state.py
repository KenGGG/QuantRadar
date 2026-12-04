"""Replay the sign-only long/flat control described before paper equation 10."""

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
MARKETS = (("CSI300", 9, "2014-01-01"), ("SP500", 4, "2007-01-01"))


def compare_market(market, state_count, boundary):
    model = EVIDENCE / "timing-models-v3" / f"{market}-published_six-{state_count}"
    forecasts = pd.read_csv(model / "states.csv", index_col="date").forecast
    prices = pd.read_csv(EVIDENCE / "timing-inputs-v1" / f"{market}.csv", index_col="date")
    bars = prices.loc[forecasts.index]
    cutoff = int((bars.index < boundary).sum())
    wealth = virtual_state_wealth(bars.open, bars.close, forecasts, state_count)
    positive = wealth[0] > 1 + 1e-12
    pools = {
        "static": np.broadcast_to(positive[cutoff - 1], positive.shape),
        "dynamic": positive,
        "oracle": np.broadcast_to(positive[-1], positive.shape),
    }
    results = {}
    for mode, pool in pools.items():
        baseline, _ = state_pool_signals(forecasts, *wealth, cutoff - 1, mode=mode)
        signal = pool[np.arange(len(forecasts)), forecasts.to_numpy()].astype(int)
        ledger, trades = timing_book(
            bars, pd.Series(signal, index=bars.index), start=bars.index[cutoff]
        )
        results[mode] = dict(
            timing_metrics(ledger, trades),
            pool_start=int(pool[cutoff - 1].sum()),
            pool_end=int(pool[-1].sum()),
            changed_test_signals=int((baseline[cutoff - 1:-1] != signal[cutoff - 1:-1]).sum()),
        )
    return results


def main():
    results = {market: compare_market(market, count, start) for market, count, start in MARKETS}
    output = EVIDENCE / "TIMING_BR_POSITIVE_STATE_CONTROL.json"
    output.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
