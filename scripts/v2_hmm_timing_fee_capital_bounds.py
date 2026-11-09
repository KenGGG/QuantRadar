"""Bound starting capital from paper 2 all-in long/flat turnover.

Assumes proportional fees on both sides, no external cash, and drawdown
measured from a closing NAV path that includes initial capital. Bounds are
necessary for the published metrics and do not identify a trade path.
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGETS = ROOT / "docs/research/hmm-papers/targets.json"
OUTPUT = ROOT / "var/quantradar2/research/hmm-papers/TIMING_PUBLISHED_FEE_CAPITAL_BOUNDS.json"
FEE = 0.0015
ROWS = {
    "CSI300_dynamic": "p2.table3.dynamic_3_to_4",
    "CSI300_static": "p2.table3.static_3",
    "CSI300_oracle": "p2.table3.static_4_oracle",
    "SP500_static": "p2.table4.static_2",
    "SP500_oracle": "p2.table4.static_3_oracle",
}


def bounds(entries, prefix):
    def displayed(metric):
        return entries[f"{prefix}.{metric}"]["displayed_value"]

    def rounding(metric):
        return entries[f"{prefix}.{metric}"]["tolerance_display_units"]

    buys = displayed("opens")
    sells = displayed("closes")
    if buys - sells not in (0, 1):
        raise ValueError(f"{prefix} does not fit alternating long/flat orders")
    terminal_flat = buys == sells
    intermediate_pairs = buys - 1
    drawdown = (displayed("drawdown_pct") + rounding("drawdown_pct")) / 100
    terminal_low = 1 + (displayed("return_pct") - rounding("return_pct")) / 100
    terminal_high = 1 + (displayed("return_pct") + rounding("return_pct")) / 100

    # An exit and the next entry share the same intermediate cash balance.
    paired_turnover = 1 / (1 - FEE) + 1 / (1 + FEE)
    initial_turnover = 1 / (1 + FEE)
    turnover_low = initial_turnover + intermediate_pairs * (1 - drawdown) * paired_turnover
    turnover_high = initial_turnover + intermediate_pairs * terminal_high / (1 - drawdown) * paired_turnover
    if terminal_flat:
        turnover_low += terminal_low / (1 - FEE)
        turnover_high += terminal_high / (1 - FEE)

    fee_total = displayed("cost_cny")
    fee_error = rounding("cost_cny")
    return {
        "minimum_initial_capital": (fee_total - fee_error) / (FEE * turnover_high),
        "maximum_initial_capital": (fee_total + fee_error) / (FEE * turnover_low),
        "interim_cash_pairs": intermediate_pairs,
        "terminal_flat": terminal_flat,
    }


def main():
    targets = json.loads(TARGETS.read_text(encoding="utf-8"))["targets"]
    entries = {target["id"]: target for target in targets}
    result = {name: bounds(entries, prefix) for name, prefix in ROWS.items()}
    result["common_initial_capital_range"] = [
        max(row["minimum_initial_capital"] for row in result.values()),
        min(row["maximum_initial_capital"] for row in result.values()),
    ]
    OUTPUT.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(OUTPUT)


if __name__ == "__main__":
    main()
