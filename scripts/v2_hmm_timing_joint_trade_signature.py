"""Test joint Table 3 trade counts and wins on the frozen CSI300 BR path."""

from itertools import combinations
import json
from pathlib import Path
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from quantradar2.hmm_timing import timing_book, timing_metrics

EVIDENCE = ROOT / "var/quantradar2/research/hmm-papers"
MODEL = EVIDENCE / "timing-models-v3/CSI300-published_six-9"
STATE_COUNT = 9
START = "2014-01-02"
# Table 3 integer wins are uniquely implied by the displayed win rates.
FIXED_ROWS = (("static", 3, 10, 9, 5), ("oracle", 4, 14, 13, 9))


def exact_count_pools(bars, forecasts, size, opens, closes, required_wins):
    results = []
    for pool in combinations(range(STATE_COUNT), size):
        ledger, trades = timing_book(bars, forecasts.isin(pool).astype(int), start=START)
        sales = trades.loc[trades.side == "sell"]
        if (int(trades.side.eq("buy").sum()), len(sales)) == (opens, closes):
            results.append(dict(
                pool=pool,
                wins=int(sales.realized_profit.gt(0).sum()),
                required_wins=required_wins,
                **timing_metrics(ledger, trades),
            ))
    return results


def main():
    forecasts = pd.read_csv(MODEL / "states.csv", index_col="date").forecast
    prices = pd.read_csv(EVIDENCE / "timing-inputs-v1/CSI300.csv", index_col="date")
    bars = prices.loc[forecasts.index]
    results = {
        mode: exact_count_pools(bars, forecasts, size, opens, closes, wins)
        for mode, size, opens, closes, wins in FIXED_ROWS
    }
    dynamic = pd.read_csv(MODEL / "dynamic-trades.csv")
    results["dynamic_frozen"] = {
        "buys": int(dynamic.side.eq("buy").sum()),
        "sells": int(dynamic.side.eq("sell").sum()),
        "wins": int(dynamic.realized_profit.gt(0).sum()),
        "required_wins": 8,
    }
    output = EVIDENCE / "TIMING_BR_CSI300_JOINT_TRADE_SIGNATURE.json"
    output.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
