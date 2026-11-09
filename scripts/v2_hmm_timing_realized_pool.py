"""Compare daily marked and closed-trade state balances with frozen BR forecasts."""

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
COST = 0.0015
MARKETS = (("CSI300", 9, "2013-12-31"), ("SP500", 4, "2006-12-31"))


def closed_trade_wealth(opens, forecasts, states):
    """Keep each state's last realized balance until its next exit."""
    realized = np.ones((len(forecasts), states))
    balances = np.ones(states)
    units = np.zeros(states)
    previous = None
    for t, state in enumerate(forecasts[:-1], start=1):
        if previous != state:
            if previous is not None:
                balances[previous] = units[previous] * opens[t] * (1 - COST)
            units[state] = balances[state] / (opens[t] * (1 + COST))
            previous = state
        realized[t] = balances
    returns = realized - 1
    return realized, np.minimum.accumulate(returns, axis=0), np.maximum.accumulate(returns, axis=0)


def compare_market(market, states, split):
    model_dir = EVIDENCE / "timing-models-v3" / f"{market}-published_six-{states}"
    prices = pd.read_csv(EVIDENCE / "timing-inputs-v1" / f"{market}.csv", index_col="date")
    state_path = pd.read_csv(model_dir / "states.csv", index_col="date")["forecast"]
    bars = prices.loc[state_path.index]
    forecasts = state_path.to_numpy()
    opens = bars.open.to_numpy()
    cutoff = int((bars.index <= split).sum())
    start = bars.index[cutoff]
    variants = {
        "marked": virtual_state_wealth(opens, bars.close.to_numpy(), forecasts, states, cost=COST),
        "closed_trades": closed_trade_wealth(opens, forecasts, states),
    }
    rows = {}
    for variant, wealth in variants.items():
        for mode in ("dynamic", "static", "oracle"):
            signal, pool = state_pool_signals(forecasts, *wealth, cutoff - 1, mode=mode)
            ledger, trades = timing_book(bars, pd.Series(signal, index=bars.index), start=start, cost=COST)
            rows[f"{variant}_{mode}"] = dict(
                timing_metrics(ledger, trades),
                pool_at_split=int(pool[cutoff - 1].sum()),
                pool_at_end=int(pool[-1].sum()),
            )
    return rows


def main():
    result = {market: compare_market(market, states, split) for market, states, split in MARKETS}
    output = EVIDENCE / "TIMING_BR_REALIZED_POOL_DIAGNOSTIC.json"
    output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
