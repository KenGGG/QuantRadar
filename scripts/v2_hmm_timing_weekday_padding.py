"""Pad validation weekdays for decoding only, then trade actual sessions."""

import json
from pathlib import Path
import sys

from hmmlearn.hmm import GaussianHMM
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from quantradar2.hmm_timing import (
    PUBLISHED_FEATURES,
    causal_viterbi_states,
    state_pool_signals,
    timing_book,
    timing_metrics,
    virtual_state_wealth,
)

EVIDENCE = ROOT / "var/quantradar2/research/hmm-papers"
MARKETS = (("CSI300", 9, "2014-01-02"), ("SP500", 4, "2007-01-03"))


def load_frozen_model(path, count):
    model = GaussianHMM(n_components=count, covariance_type="diag")
    with np.load(path) as frozen:
        model.startprob_ = frozen["startprob"]
        model.transmat_ = frozen["transmat"]
        model.means_ = frozen["means"]
        model.covars_ = frozen["covars"]
        model.n_features = len(PUBLISHED_FEATURES)
        return model, frozen["scale_mean"], frozen["scale_std"]


def dynamic_targets(bars, forecasts, count, cutoff):
    wealth = virtual_state_wealth(bars.open, bars.close, forecasts, count)
    targets, _ = state_pool_signals(forecasts, *wealth, cutoff - 1)
    return targets


def compare_market(market, count, start):
    directory = EVIDENCE / "timing-models-v3" / f"{market}-published_six-{count}"
    reference = pd.read_csv(directory / "states.csv", index_col="date").forecast
    prices = pd.read_csv(EVIDENCE / "timing-inputs-v1" / f"{market}.csv", index_col="date")
    bars = prices.loc[reference.index]
    model, mean, scale = load_frozen_model(directory / "model.npz", count)
    observations = (bars[list(PUBLISHED_FEATURES)] - mean) / scale
    if not np.array_equal(causal_viterbi_states(model, observations), reference):
        raise ValueError(f"Frozen baseline forecasts changed for {market}")

    weekdays = pd.bdate_range(start, bars.index[-1]).strftime("%Y-%m-%d")
    padded_dates = observations.index.union(weekdays)
    padded = observations.reindex(padded_dates).ffill()
    decoded = pd.Series(causal_viterbi_states(model, padded), index=padded_dates)
    forecasts = decoded.loc[bars.index].to_numpy()
    cutoff = bars.index.get_loc(start)
    targets = dynamic_targets(bars, forecasts, count, cutoff)
    baseline = dynamic_targets(bars, reference, count, cutoff)
    ledger, trades = timing_book(bars, pd.Series(targets, index=bars.index), start=start)
    executed = slice(cutoff - 1, -1)
    return dict(
        timing_metrics(ledger, trades),
        padded_rows=len(padded_dates) - len(observations),
        changed_states=int((forecasts[cutoff:] != reference.iloc[cutoff:]).sum()),
        changed_executed_targets=int((targets[executed] != baseline[executed]).sum()),
        real_ledger_rows=len(ledger),
    )


def main():
    result = {market: compare_market(market, count, start) for market, count, start in MARKETS}
    output = EVIDENCE / "TIMING_BR_WEEKDAY_PADDING_DIAGNOSTIC.json"
    output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
