"""Isolate MA equality and validation-start position rules on frozen CSI300 data."""

import itertools
import json
from pathlib import Path
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from quantradar2.hmm_timing import timing_book, timing_metrics

EVIDENCE = ROOT / "var/quantradar2/research/hmm-papers"
WINDOWS = (5, 10, 20, 30, 60)
START = "2014-01-02"


def compare(bars):
    averages = {window: bars.close.rolling(window).mean() for window in WINDOWS}
    first_signal = bars.index.get_loc(START) - 1
    results = {}
    for fast, slow in itertools.combinations(WINDOWS, 2):
        spread = averages[fast] - averages[slow]
        baseline = (spread > 0).astype(int)
        rules = {
            "strict_carry": baseline,
            "equal_long_carry": (spread >= 0).astype(int),
            "equal_keep_carry": (spread > 0).where(spread.ne(0)).ffill().fillna(False).astype(int),
        }
        rows = {}
        for rule, signal in rules.items():
            for initialization in ("carry", "flat"):
                orders = signal.copy()
                if initialization == "flat":
                    orders.iloc[first_signal] = 0
                ledger, trades = timing_book(bars, orders, start=START)
                metrics = timing_metrics(ledger, trades)
                rows[f"{rule.removesuffix('_carry')}_{initialization}"] = {
                    key: metrics[key] for key in ("opens", "closes", "return_pct", "drawdown_pct")
                }
        results[f"MA{fast}_{slow}"] = {
            "test_signal_equalities": int(spread.iloc[first_signal:-1].eq(0).sum()),
            "variants": rows,
        }
    return results


def main():
    bars = pd.read_csv(EVIDENCE / "timing-inputs-v1/CSI300.csv", index_col="date")
    accounts = compare(bars)
    variants = next(iter(accounts.values()))["variants"]
    totals = {
        variant: {
            metric: sum(account["variants"][variant][metric] for account in accounts.values())
            for metric in ("opens", "closes")
        }
        for variant in variants
    }
    result = {"accounts": accounts, "totals": totals}
    output = EVIDENCE / "TIMING_TABLE5_MA_BOUNDARY_RULES.json"
    output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(totals)


if __name__ == "__main__":
    main()
