"""Replay the literal prior-state subscript printed in paper 2 equation 7."""

import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from quantradar2.hmm_timing import (
    PUBLISHED_FEATURES,
    state_pool_signals,
    timing_book,
    timing_metrics,
    virtual_state_wealth,
)

EVIDENCE = ROOT / "var/quantradar2/research/hmm-papers"
MARKETS = (("CSI300", 9, "2014-01-01"), ("SP500", 4, "2007-01-01"))


def literal_states(observations, model):
    scaled = (observations - model["scale_mean"]) / model["scale_std"]
    variances = model["covars"]
    residuals = scaled[:, None, :] - model["means"]
    emissions = -0.5 * np.sum(np.log(2 * np.pi * variances) + residuals**2 / variances, axis=2)
    # In the printed recurrence, the preceding Viterbi score is independent
    # of the maximized predecessor s, so it cancels when comparing end states.
    with np.errstate(divide="ignore"):
        scores = emissions + np.log(model["transmat"].max(axis=0))
        scores[0] = emissions[0] + np.log(model["startprob"])
    return scores.argmax(axis=1)


def compare_market(market, state_count, validation_start):
    directory = EVIDENCE / "timing-models-v3" / f"{market}-published_six-{state_count}"
    baseline = pd.read_csv(directory / "states.csv", index_col="date").forecast
    prices = pd.read_csv(EVIDENCE / "timing-inputs-v1" / f"{market}.csv", index_col="date")
    bars = prices.loc[baseline.index]
    with np.load(directory / "model.npz") as model:
        forecasts = literal_states(bars[list(PUBLISHED_FEATURES)].to_numpy(), model)
    cutoff = int((bars.index < validation_start).sum())
    wealth = virtual_state_wealth(bars.open, bars.close, forecasts, state_count)
    signals, pool = state_pool_signals(forecasts, *wealth, cutoff - 1)
    ledger, trades = timing_book(
        bars, pd.Series(signals, index=bars.index), start=bars.index[cutoff]
    )
    return dict(
        timing_metrics(ledger, trades),
        changed_validation_states=int((forecasts[cutoff:] != baseline.to_numpy()[cutoff:]).sum()),
        pool_start=int(pool[cutoff - 1].sum()),
        pool_end=int(pool[-1].sum()),
    )


def main():
    result = {market: compare_market(market, count, start) for market, count, start in MARKETS}
    output = EVIDENCE / "TIMING_BR_PRINTED_VITERBI_SUBSCRIPT.json"
    output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
