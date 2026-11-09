"""Replay the paper's sign-only state control with and without short positions.

This theoretical account trades at the next open, uses one times equity as
gross exposure before entry fees, and pays 0.15% per side. Short proceeds stay
in cash as collateral. Borrow fees, interest and margin calls are omitted.
"""

import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from quantradar2.hmm_timing import virtual_state_wealth

EVIDENCE = ROOT / "var/quantradar2/research/hmm-papers"
FEE = 0.0015
MARKETS = (("CSI300", 9, "2014-01-01"), ("SP500", 4, "2007-01-01"))


def replay(bars, targets, cutoff):
    cash, units, previous = 1.0, 0.0, 0
    opens, closes = 0, 0
    nav = [1.0]
    for target, opening, closing in zip(targets[cutoff - 1:-1], bars.open.iloc[cutoff:],
                                        bars.close.iloc[cutoff:], strict=True):
        if previous != target:
            if previous:
                cash += units * opening - abs(units) * opening * FEE
                units = 0.0
                closes += 1
            if target:
                units = target * cash / (opening * (1 + FEE))
                cash -= units * opening + abs(units) * opening * FEE
                opens += 1
        nav.append(cash + units * closing)
        previous = target
    nav = np.asarray(nav)
    return {
        "return_pct": (nav[-1] - 1) * 100,
        "drawdown_pct": (1 - (nav / np.maximum.accumulate(nav)).min()) * 100,
        "opens": opens,
        "closes": closes,
        "short_days": int((targets[cutoff - 1:-1] < 0).sum()),
    }


def compare_market(market, state_count, validation_start):
    model = EVIDENCE / "timing-models-v3" / f"{market}-published_six-{state_count}"
    forecasts = pd.read_csv(model / "states.csv", index_col="date").forecast
    prices = pd.read_csv(EVIDENCE / "timing-inputs-v1" / f"{market}.csv", index_col="date")
    bars = prices.loc[forecasts.index]
    cutoff = int((bars.index < validation_start).sum())
    wealth, _, _ = virtual_state_wealth(bars.open, bars.close, forecasts, state_count, cost=FEE)
    pools = {"static": np.broadcast_to(wealth[cutoff - 1], wealth.shape), "dynamic": wealth}
    results = {}
    for name, pool in pools.items():
        signed = np.sign(pool[np.arange(len(forecasts)), forecasts.to_numpy()] - 1)
        results[f"{name}_flat"] = replay(bars, np.maximum(signed, 0), cutoff)
        results[f"{name}_short"] = replay(bars, signed, cutoff)
    return results


def main():
    result = {market: compare_market(market, count, start) for market, count, start in MARKETS}
    output = EVIDENCE / "TIMING_BR_SIGN_LONG_SHORT_CONTROL.json"
    output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
