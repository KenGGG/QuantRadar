"""Test CSI300 training exclusion and feature rebuild after incomplete QMT warmup."""

import json
from pathlib import Path
import sys

from hmmlearn.hmm import GaussianHMM
import pandas as pd
from threadpoolctl import threadpool_limits

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from quantradar2.hmm_timing import (
    PUBLISHED_FEATURES,
    causal_viterbi_states,
    state_pool_signals,
    timing_features,
    timing_book,
    timing_metrics,
    virtual_state_wealth,
)

EVIDENCE = ROOT / "var/quantradar2/research/hmm-papers"
FIRST_COMPLETE_SOURCE_DAY = "2005-01-04"


def compare_market(market, count, start, recompute):
    directory = EVIDENCE / "timing-models-v3" / f"{market}-published_six-{count}"
    reference = pd.read_csv(directory / "states.csv", index_col="date")
    prices = pd.read_csv(EVIDENCE / "timing-inputs-v1" / f"{market}.csv", index_col="date")
    bars = prices.loc[reference.index]
    rebuilt = timing_features(prices.loc[FIRST_COMPLETE_SOURCE_DAY:])[list(PUBLISHED_FEATURES)].dropna()
    bars = bars.loc[rebuilt.index]
    features = rebuilt if recompute else bars[list(PUBLISHED_FEATURES)]
    train = bars.index < start
    training = features.loc[train]
    observations = ((features - training.mean()) / training.std(ddof=0)).to_numpy()
    with threadpool_limits(limits=1):
        model = GaussianHMM(
            n_components=count, covariance_type="diag", n_iter=2000, tol=0.001,
            random_state=20261108,
        ).fit(observations[train])
    forecasts = causal_viterbi_states(model, observations)
    wealth = virtual_state_wealth(bars.open, bars.close, forecasts, count)
    cutoff = int(train.sum())
    signal, pool = state_pool_signals(forecasts, *wealth, cutoff - 1)
    ledger, trades = timing_book(
        bars, pd.Series(signal, index=bars.index), start=bars.index[cutoff]
    )
    history = model.monitor_.history
    return dict(
        timing_metrics(ledger, trades),
        training_start=bars.index[0],
        iterations=model.monitor_.iter,
        last_improvement=history[-1] - history[-2],
        pool_start=int(pool[cutoff - 1].sum()),
        pool_end=int(pool[-1].sum()),
    )


def main():
    result = {
        str(recompute): compare_market("CSI300", 9, "2014-01-01", recompute)
        for recompute in (False, True)
    }
    output = EVIDENCE / "TIMING_BR_CSI300_WARMUP_EXCLUSION.json"
    output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()



