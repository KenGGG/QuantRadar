"""Compare original-panel output to locked, publicly reported BBT statistics."""
import argparse
import json
from pathlib import Path

import pandas as pd


def reconcile(results):
    rows = []
    manifest = json.loads((results / "manifest.json").read_text(encoding="utf-8"))
    targets = json.loads((Path(__file__).resolve().parents[1] / "PUBLIC_TARGETS.json")
                         .read_text(encoding="utf-8-sig"))["bbt"]

    def add(exhibit, metric, expected, actual, tolerance):
        delta = None if actual is None else float(actual) - expected
        rows.append(dict(exhibit=exhibit, metric=metric, expected=expected, actual=actual,
                         delta=delta, tolerance=tolerance,
                         status="missing" if delta is None else
                         "within_display_precision" if abs(delta) <= tolerance + 1e-12 else "different"))

    years = pd.read_csv(results / "asset-years.csv")
    add("Figure 1", "complete_asset_years", targets["figure_1_3"]["asset_years"], len(years), 0)
    expansion = years.year.between(2009, 2019)
    add("Figure 3", "expansion_asset_years", 466, expansion.sum(), 0)
    add("Figure 3", "other_asset_years", 792, (~expansion).sum(), 0)

    regression = manifest.get("regression_ex_2020", {})
    add("Figure 2", "slope_decimal_return_per_disagreement", -.19, regression.get("slope"), .005)
    add("Figure 2", "r_squared", .69, regression.get("r_squared"), .005)

    metrics = pd.read_csv(results / "portfolio-metrics.csv")
    for branch, variant in (("dynamic", "printed"), ("static_slow", "static12")):
        row = metrics[(metrics.fast == 2) & (metrics.variant == variant) & (metrics.period == "full")]
        for period, expected_normalized in (
            ("full", 8.0 if branch == "dynamic" else 6.4),
            ("expansion", 3.4 if branch == "dynamic" else .3),
        ):
            period_rows = metrics[(metrics.fast == 2) & (metrics.variant == variant)
                                  & (metrics.period == period)]
            actual_normalized = None
            if len(period_rows) == 1:
                period_row = period_rows.iloc[0]
                actual_normalized = 100 * (period_row.turning_10pct_annual
                                           + period_row.agreeing_10pct_annual)
            add("Figure 4", f"{branch}.{period}.normalized_return_pct",
                expected_normalized, actual_normalized, .05)
        expected = targets["table_e1_full_sample_unscaled"][branch]
        for metric, col, scale, tolerance in (
            ("annual_excess_pct", "annual_excess", 100, .05),
            ("sharpe", "sharpe", 1, .005),
            ("max_drawdown_pct", "drawdown", 100, .05),
            ("annual_turnover_pct", "annual_turnover", 100, .5),
        ):
            actual = float(row.iloc[0][col]) * scale if len(row) == 1 and col in row else None
            add("Table E.1", f"{branch}.{metric}", expected[metric], actual, tolerance)

    return pd.DataFrame(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    reconcile(args.results).to_csv(args.output, index=False)
