"""Check the paper's Figure 7 state descriptions against frozen BR forecasts."""

import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from quantradar2.hmm_timing import profitable_states, virtual_state_wealth

EVIDENCE = ROOT / "var/quantradar2/research/hmm-papers"
STATE_COUNT = 4
VALIDATION_START = "2007-01-01"


def state_signatures(bars):
    forecasts = bars.forecast.to_numpy()
    wealth, low, high = virtual_state_wealth(bars.open, bars.close, forecasts, STATE_COUNT)
    eligible = profitable_states(wealth, low, high)
    daily_returns = bars.close.pct_change().to_numpy()
    validation = bars.index >= VALIDATION_START
    training_end = np.flatnonzero(validation)[0] - 1
    crisis = (bars.index >= "2008-01-01") & (bars.index < "2009-01-01")
    report = {}
    for state in range(STATE_COUNT):
        exposed = np.r_[False, forecasts[:-1] == state]
        entry_days = np.flatnonzero(eligible[:, state] & validation)
        exposed_returns = daily_returns[exposed & validation]
        report[state] = {
            "start_nav": wealth[training_end, state],
            "end_nav": wealth[-1, state],
            "first_test_candidate": bars.index[entry_days[0]] if len(entry_days) else None,
            "candidate_test_days": len(entry_days),
            "test_exposed_days": len(exposed_returns),
            "crisis_2008_exposed_days": int((exposed & crisis).sum()),
            "next_session_mean_pct": float(np.nanmean(exposed_returns) * 100),
            "worst_next_session_pct": float(np.nanmin(exposed_returns) * 100),
        }
    return report


def main():
    prices = pd.read_csv(EVIDENCE / "timing-inputs-v1/SP500.csv", index_col="date")
    forecasts = pd.read_csv(
        EVIDENCE / "timing-models-v3/SP500-published_six-4/states.csv", index_col="date"
    )
    bars = prices.join(forecasts, how="inner", validate="one_to_one")
    if not bars.index.equals(forecasts.index):
        raise ValueError("Frozen SP500 forecasts and prices have different date coverage")
    output = EVIDENCE / "TIMING_BR_SP500_FIGURE7_SIGNATURES.json"
    output.write_text(json.dumps(state_signatures(bars), indent=2), encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
