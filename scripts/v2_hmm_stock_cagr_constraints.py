"""Check paper 1 full-period CAGR against the inferred rebalance count."""

from hashlib import sha256
import json
from math import expm1, log1p
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TARGETS = ROOT / "docs/research/hmm-papers/targets.json"
BASE = ROOT / "var/quantradar2/research/hmm-papers"
WIN_COUNTS = BASE / "STOCK_WIN_COUNT_RECONCILIATION.json"
OUTPUT = BASE / "STOCK_CAGR_CONSTRAINTS.json"
TABLES = ("table1", "table3", "table5")


def reconcile(targets_bytes, wins_bytes):
    targets = json.loads(targets_bytes)["targets"]
    counts = json.loads(wins_bytes)["aggregate"]
    compatible = [set(n for _, n in r["overall_compatible_counts"]) for r in counts.values()]
    total_periods, = set.intersection(*compatible)

    grouped = {}
    for target in targets:
        table, metric = target["table"], target["metric"]
        if target["paper"] == 1 and table in TABLES and metric in ("return_pct", "annual_pct"):
            grouped.setdefault((table, target["row"]), {})[metric] = target

    rows = []
    for (table, row), metrics in grouped.items():
        cumulative = metrics["return_pct"]["displayed_value"]
        annual_target = metrics["annual_pct"]
        annual = annual_target["displayed_value"]
        implied = total_periods * log1p(annual / 100) / log1p(cumulative / 100)
        periods_per_year = round(implied)
        computed = 100 * expm1(log1p(cumulative / 100) * periods_per_year / total_periods)
        rows.append({
            "table": table,
            "row": row,
            "target_id": annual_target["id"],
            "published_cumulative_pct": cumulative,
            "published_annual_pct": annual,
            "implied_periods_per_year": implied,
            "nearest_integer_periods_per_year": periods_per_year,
            "recomputed_annual_pct": computed,
            "matches_display": abs(computed - annual) <= annual_target["tolerance_display_units"],
        })
    return {
        "scope": "Display consistency check using common implied win-rate denominator; does not identify original rebalance dates or validate published cumulative returns.",
        "inputs_sha256": {"targets.json": sha256(targets_bytes).hexdigest(),
                           WIN_COUNTS.name: sha256(wins_bytes).hexdigest()},
        "common_total_periods": total_periods,
        "rows": rows,
    }


if __name__ == "__main__":
    result = reconcile(TARGETS.read_bytes(), WIN_COUNTS.read_bytes())
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(OUTPUT)
