"""Refit frozen BR timing models with actual turnover as MFI flow magnitude."""

import json
from pathlib import Path
import sys

from hmmlearn.hmm import GaussianHMM
import pandas as pd
from threadpoolctl import threadpool_limits

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from hashlib import sha256
from quantradar2.hmm_timing import (
    PUBLISHED_FEATURES,
    causal_viterbi_states,
    state_pool_signals,
    timing_book,
    timing_metrics,
    virtual_state_wealth,
)

EVIDENCE = ROOT / "var/quantradar2/research/hmm-papers"
MARKETS = (("CSI300", 9, "2014-01-01"),)


def mfi_turnover(bars):
    typical = (bars.high + bars.low + bars.close) / 3
    series = EVIDENCE / "CSI300_QMT_TURNOVER.csv"
    manifest = json.loads((EVIDENCE / "CSI300_QMT_TURNOVER_MANIFEST.json").read_text(encoding="utf-8"))
    if sha256(series.read_bytes()).hexdigest() != manifest["series_sha256"]:
        raise ValueError("Frozen CSI300 turnover does not match its manifest")
    flow = pd.read_csv(series, index_col="date", float_precision="round_trip").amount
    if not flow.index.equals(bars.index):
        raise ValueError("Frozen CSI300 turnover dates do not match prices")
    change = typical.diff()
    positive = flow.where(change > 0, 0).rolling(14).sum()
    negative = flow.where(change < 0, 0).rolling(14).sum()
    mfi = 100 - 100 / (1 + positive / negative.replace(0, float("nan")))
    mfi = mfi.mask((negative == 0) & (positive > 0), 100)
    return mfi.mask((negative == 0) & (positive == 0) & (bars.volume.rolling(14).sum() > 0), 50)


def compare_market(market, count, start):
    directory = EVIDENCE / "timing-models-v3" / f"{market}-published_six-{count}"
    reference = pd.read_csv(directory / "states.csv", index_col="date")
    prices = pd.read_csv(EVIDENCE / "timing-inputs-v1" / f"{market}.csv", index_col="date")
    bars = prices.loc[reference.index]
    features = bars[list(PUBLISHED_FEATURES)].copy()
    features["MFI"] = mfi_turnover(prices).loc[bars.index]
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
    result = {market: compare_market(market, count, start) for market, count, start in MARKETS}
    output = EVIDENCE / "TIMING_BR_MFI_TURNOVER_SENSITIVITY.json"
    output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()



