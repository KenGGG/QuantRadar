"""Replay the append-only dynamic pool diagnostic on the two published fits."""
import hashlib
import json
import sys

import numpy as np
import pandas as pd

from v2_hmm_audit_timing import BASE

sys.path.insert(0, str(BASE.parents[3] / "backend"))
from quantradar2.hmm_timing import profitable_states, timing_book, timing_metrics, virtual_state_wealth


def main():
    output = BASE / "timing-append-only-v1"
    records = []
    for market, state_count, start in [
        ("CSI300", 9, "2014-01-01"),
        ("SP500", 4, "2007-01-01"),
    ]:
        model = f"{market}-published_six-{state_count}"
        state_file = BASE / "timing-models-v2" / model / "states.csv"
        price_file = BASE / "timing-inputs-v1" / f"{market}.csv"
        forecast = pd.read_csv(state_file, index_col="date").forecast
        bars = pd.read_csv(price_file, index_col="date").loc[forecast.index]
        wealth, low, high = virtual_state_wealth(bars.open, bars.close, forecast, state_count)
        boundary = forecast.index.searchsorted(start)
        for interpretation in ("all_path_floor", "literal_exists"):
            mask = profitable_states(wealth, low, high, interpretation=interpretation)
            mask[boundary - 1:] = np.logical_or.accumulate(mask[boundary - 1:], axis=0)
            signals = pd.Series(mask[np.arange(len(mask)), forecast].astype(int), index=forecast.index)
            ledger, trades = timing_book(bars, signals, start=start)
            directory = output / f"{model}-append-only-{interpretation}"
            directory.mkdir(parents=True, exist_ok=True)
            ledger.to_csv(directory / "daily.csv", index=False, float_format="%.17g")
            trades.to_csv(directory / "trades.csv", index=False, float_format="%.17g")
            pd.DataFrame({"forecast": forecast, "signal": signals, "pool_size": mask.sum(axis=1)}).to_csv(directory / "states.csv")
            records.append({
                "id": directory.name,
                "market": market,
                "initial_pool": np.flatnonzero(mask[boundary - 1]).tolist(),
                "terminal_pool": np.flatnonzero(mask[-1]).tolist(),
                "metrics": timing_metrics(ledger, trades),
                "sources": {str(p.relative_to(BASE)): hashlib.sha256(p.read_bytes()).hexdigest() for p in (state_file, price_file)},
                "files": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(directory.glob("*.csv"))},
            })
    (output / "result.json").write_text(json.dumps({
        "strict_reproduction_accepted": False, "records": records,
    }, indent=2, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
