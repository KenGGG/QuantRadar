"""Check whether paper 2 Table 2 admits a common linear annualization divisor."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGETS = ROOT / "docs/research/hmm-papers/targets.json"
OUTPUT = ROOT / "var/quantradar2/research/hmm-papers/TIMING_TABLE2_ANNUALIZATION_CONSTRAINTS.json"
CANDIDATE_DIVISOR = 782 / 250
ROW_LABELS = {"average": "mean", "parentheses_best_return": "maximum_cumulative"}


def interval(cumulative, annual):
    total = cumulative["displayed_value"]
    total_error = cumulative["tolerance_display_units"]
    rate = annual["displayed_value"]
    rate_error = annual["tolerance_display_units"]
    return {
        "cumulative": total,
        "annual": rate,
        "divisor_low": (total - total_error) / (rate + rate_error),
        "divisor_high": (total + total_error) / (rate - rate_error),
        "annual_782_sessions": total / CANDIDATE_DIVISOR,
    }


def intersection(rows):
    return [max(row["divisor_low"] for row in rows), min(row["divisor_high"] for row in rows)]


def main():
    targets = json.loads(TARGETS.read_text(encoding="utf-8"))["targets"]
    entries = {
        (target["row"], target["metric"]): target
        for target in targets
        if target["paper"] == 2 and target["table"] == "table2"
        and target["metric"] in {"return_pct", "annual_pct"}
    }
    rows = {}
    for (row, metric), cumulative in entries.items():
        if metric == "return_pct":
            feature, kind = row.split(".")
            rows[f"{feature}_{ROW_LABELS[kind]}"] = interval(cumulative, entries[row, "annual_pct"])
    result = {
        "rows": rows,
        "intersection_all": intersection(list(rows.values())),
        "intersection_maximum": intersection(
            [row for label, row in rows.items() if label.endswith("_maximum_cumulative")]
        ),
        "intersection_mean": intersection([row for label, row in rows.items() if label.endswith("_mean")]),
    }
    OUTPUT.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(OUTPUT)


if __name__ == "__main__":
    main()
