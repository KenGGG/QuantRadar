"""Check 250-session linear annualization against paper 2 Tables 3 and 4."""

import csv
from datetime import date, timedelta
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


def observed_calendar(coverage):
    start = date.fromisoformat(coverage["evaluation_start"])
    end = date.fromisoformat(coverage["evaluation_end"])
    source = EVIDENCE / "timing-inputs-v1" / f"{coverage['market']}.csv"
    with source.open(encoding="utf-8", newline="") as stream:
        sessions = {row["date"] for row in csv.DictReader(stream)
                    if start.isoformat() <= row["date"] <= end.isoformat()}
    if len(sessions) != coverage["evaluation_days"]:
        raise ValueError(f"Frozen calendar coverage changed: {coverage['market']}")
    days = [start + timedelta(days=offset) for offset in range((end - start).days + 1)]
    weekdays = [day.isoformat() for day in days if day.weekday() < 5]
    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "weekdays": len(weekdays),
        "weekdays_without_session": [day for day in weekdays if day not in sessions],
    }


def table_constraints(entries, coverage):
    observed = coverage["evaluation_days"]
    rows = {}
    for name, metrics in entries.items():
        row = interval(metrics["return_pct"], metrics["annual_pct"])
        row.pop("annual_782_sessions")
        row["implied_sessions"] = candidate_sessions(row["divisor_low"], row["divisor_high"])
        row["annual_using_observed_sessions"] = row["cumulative"] * SESSIONS_PER_YEAR / observed
        rows[name] = row
    common = intersection(list(rows.values()))
    calendar = observed_calendar(coverage)
    implied = candidate_sessions(*common)
    return {
        "observed_sessions": observed,
        "rows": rows,
        "intersection": common,
        "common_implied_sessions": implied,
        "observed_calendar": calendar,
        "weekday_count_matches_implied_sessions": calendar["weekdays"] in implied,
    }


def main():
    targets = json.loads(TARGETS.read_text(encoding="utf-8"))["targets"]
    coverage = json.loads((EVIDENCE / "timing-inputs-v1/manifest.json").read_text(
        encoding="utf-8"
    ))["coverage"]
    markets = {row["market"]: row for row in coverage}
    tables = {table: {} for table in MARKETS}
    for entry in targets:
        if (entry["paper"] == 2 and entry["table"] in tables
                and entry["metric"] in {"return_pct", "annual_pct"}):
            tables[entry["table"]].setdefault(entry["row"], {})[entry["metric"]] = entry
    result = {
        table: table_constraints(entries, markets[MARKETS[table]])
        for table, entries in tables.items()
    }
    result["weekday_candidate_scope"] = (
        "CSI300-only hypothesis. Weekday count matches the domestic inferred divisor, "
        "but the US table instead matches observed sessions. The paper does not document this rule."
    )
    output = EVIDENCE / "TIMING_TABLE34_ANNUALIZATION_CONSTRAINTS.json"
    output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
