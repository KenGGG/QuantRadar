"""Check 250-session linear annualization against paper 2 Tables 3 and 4."""

import json
import math
from pathlib import Path

from v2_hmm_timing_table2_annualization import TARGETS, intersection, interval

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "var/quantradar2/research/hmm-papers"
SESSIONS_PER_YEAR = 250
MARKETS = {"table3": "CSI300", "table4": "SP500"}


def candidate_sessions(low, high):
    return list(range(
        math.ceil(low * SESSIONS_PER_YEAR),
        math.floor(high * SESSIONS_PER_YEAR) + 1,
    ))


def table_constraints(entries, observed):
    rows = {}
    for name, metrics in entries.items():
        row = interval(metrics["return_pct"], metrics["annual_pct"])
        row.pop("annual_782_sessions")
        row["implied_sessions"] = candidate_sessions(row["divisor_low"], row["divisor_high"])
        row["annual_using_observed_sessions"] = row["cumulative"] * SESSIONS_PER_YEAR / observed
        rows[name] = row
    common = intersection(list(rows.values()))
    return {
        "observed_sessions": observed,
        "rows": rows,
        "intersection": common,
        "common_implied_sessions": candidate_sessions(*common),
    }


def main():
    targets = json.loads(TARGETS.read_text(encoding="utf-8"))["targets"]
    coverage = json.loads((EVIDENCE / "timing-inputs-v1/manifest.json").read_text(
        encoding="utf-8"
    ))["coverage"]
    sessions = {row["market"]: row["evaluation_days"] for row in coverage}
    tables = {table: {} for table in MARKETS}
    for entry in targets:
        if (entry["paper"] == 2 and entry["table"] in tables
                and entry["metric"] in {"return_pct", "annual_pct"}):
            tables[entry["table"]].setdefault(entry["row"], {})[entry["metric"]] = entry
    result = {
        table: table_constraints(entries, sessions[MARKETS[table]])
        for table, entries in tables.items()
    }
    output = EVIDENCE / "TIMING_TABLE34_ANNUALIZATION_CONSTRAINTS.json"
    output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
