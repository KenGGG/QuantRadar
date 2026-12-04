"""Run the fixed 2-by-2 ATR smoothing and MACD component interaction control."""

import json
from pathlib import Path
import sys

from hmmlearn.hmm import GaussianHMM
import pandas as pd
from threadpoolctl import threadpool_limits
from v2_hmm_timing_macd_line import macd_line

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
MARKETS = (("CSI300", 9, "2014-01-01"), ("SP500", 4, "2007-01-01"))


def simple_atr14(bars):
    prior = bars.close.shift()
    ranges = pd.concat(
        [bars.high - bars.low, (bars.high - prior).abs(), (bars.low - prior).abs()],
        axis=1,
    )
    return ranges.max(axis=1).rolling(14).mean()


def compare_market(market, count, start, simple_atr, line_macd):
    directory = EVIDENCE / "timing-models-v3" / f"{market}-published_six-{count}"
    reference = pd.read_csv(directory / "states.csv", index_col="date")
    prices = pd.read_csv(EVIDENCE / "timing-inputs-v1" / f"{market}.csv", index_col="date")
    bars = prices.loc[reference.index]
    features = bars[list(PUBLISHED_FEATURES)].copy()
    if simple_atr:
        features["ATR14"] = simple_atr14(prices).loc[bars.index]
    if line_macd:
        features["MACD"] = macd_line(prices.close).loc[bars.index]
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
        iterations=model.monitor_.iter,
        last_improvement=history[-1] - history[-2],
        pool_start=int(pool[cutoff - 1].sum()),
        pool_end=int(pool[-1].sum()),
    )


def main():
    variants = {
        "wilder_histogram": (False, False),
        "simple_histogram": (True, False),
        "wilder_line": (False, True),
        "simple_line": (True, True),
    }
    result = {}
    for market, count, start in MARKETS:
        rows = {
            name: compare_market(market, count, start, *options)
            for name, options in variants.items()
        }
        result[market] = {
            "variants": rows,
            "return_interaction_pp": (
                rows["simple_line"]["return_pct"] - rows["simple_histogram"]["return_pct"]
                - rows["wilder_line"]["return_pct"] + rows["wilder_histogram"]["return_pct"]
            ),
        }
    output = EVIDENCE / "TIMING_BR_ATR_MACD_INTERACTION.json"
    output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()

