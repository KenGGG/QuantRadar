"""Offline white-horse review. Read frozen QMT evidence, never execute strategy code or send orders."""

from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
import json
import sys
from collections import Counter, defaultdict
from datetime import date, datetime
from math import isfinite
from pathlib import Path

import pandas as pd

RUN = "e5837dbd8cb543d082747b27bb278ca0"
SOURCE = "4fafd1aeb9ff7290c19fdd0bb0bbbec1610db40677ef0ee535173b7ecf521f88"
INDEX = "000300.XSHG"
RULES = {"cold": (2, 1.5, -15), "warm": (1, 2, 0), "hot": (0.5, 3, 20)}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def reviews(calendar):
    """Keep the one-time bootstrap distinct from ordinary monthly decisions."""
    if len(calendar) < 2 or calendar != sorted(set(calendar)):
        raise ValueError("Missing or inconsistent trading calendar")
    for i, (close, execution) in enumerate(itertools.pairwise(calendar)):
        if i == 0 or close[:7] != execution[:7]:
            yield close, execution


def regime(closes, prior):
    if len(closes) != 220 or not all(isfinite(x) and x > 0 for x in closes):
        raise ValueError("Need 220 valid closes")
    low, high = min(closes), max(closes)
    height = (sum(closes[-5:]) / 5 - low) / (high - low) if high != low else 0.5
    if height < 0.20:
        return "cold"
    if height > 0.90:
        return "hot"
    return "warm" if max(closes[-60:]) / low > 1.20 else prior


def shortlist(frame, state, cutoff):
    """Independent replication of the pinned cold_buffer rules, before execution."""
    if frame.empty or frame.code.duplicated().any() or frame.dropna().empty:
        raise ValueError("Missing or duplicate stock data")
    if frame.publication_date.max() > int(cutoff.replace("-", "")):
        raise ValueError("Future publication")
    f = frame.dropna()
    cash, roe, growth = RULES[state]
    pb = f.pb_mrq.round(2) if state == "cold" else f.pb_mrq
    valid = (pb > 3) if state == "hot" else ((pb > 0) & (pb < 1))
    profit = f.quarterly_adjusted_profit
    valid &= (profit > 0) & (f.quarterly_operating_inflow > 0)
    valid &= f.quarterly_operating_inflow / profit > cash
    valid &= (f.quarterly_roe > roe) & (f.quarterly_profit_growth > growth)
    scores = f.quarterly_roa if state == "hot" else f.quarterly_roa / pb
    return (
        f.assign(score=scores)
        .loc[valid]
        .sort_values(["score", "code"], ascending=[False, True])
        .code.head(6)
        .tolist()
    )


def preview(held, ranked, protected):
    """Only conditional changes. Open fills, execution price and available cash are unknown."""
    exits = sorted(set(held).difference(ranked, protected))
    keep = sorted(set(held).difference(exits))
    slots = max(0, 5 - len(keep))
    # The original default can produce a 6th holding: flag, never silently change the rule.
    watch = [code for code in ranked[:5] if code not in keep] if slots else []
    return {
        "keep": keep,
        "exits": exits,
        "watch": watch,
        "protected": sorted(protected),
        "slots": slots,
        "confirm_limit": len(keep) + len(watch) > 5,
    }


def compare_changes(rows):
    """Compare sets, not prices, share counts or fills in the user's account."""
    differences = []
    for row in rows:
        before, after = set(row["before"]), set(row["after"])
        buys = set(row["preview"]["watch"]) ^ (after - before)
        exits = set(row["preview"]["exits"]) ^ (before - after)
        if buys or exits:
            differences.append(
                {"execution": row["execution"], "buys": sorted(buys), "exits": sorted(exits)}
            )
    return differences


def verify_fills(path, comparisons):
    """Ensure the audited position changes also exist in the independent fill ledger."""
    actual = Counter()
    with path.open(encoding="utf-8-sig") as file:
        for trade in csv.DictReader(file):
            actual[(trade["时间"][:10], trade["方向"], trade["标的"])] += 1
    expected = Counter()
    for row in comparisons:
        before, after = set(row["before"]), set(row["after"])
        for side, codes in (("买入", after - before), ("卖出", before - after)):
            expected.update((row["execution"], side, code) for code in codes)
    if actual != expected:
        raise ValueError("Unexpected fills or position changes outside a review")
    return {
        "entries": sum(n for (_, side, _), n in actual.items() if side == "买入"),
        "exits": sum(n for (_, side, _), n in actual.items() if side == "卖出"),
    }


def historical(run, *, provider=None):
    from quantradar2.dynamic_prepared import DynamicProvider, qmt

    prepared = run / "prepared"
    source = (run / "strategy.py").read_text(encoding="utf-8")
    if (
        hashlib.sha256(source.encode()).hexdigest() != SOURCE
        or read(prepared / "task-identity.json")["strategy_sha256"] != SOURCE
        or read(run / "completion.json")["status"] != "SUCCEEDED"
        or read(run / "request.json")["extras"]
    ):
        raise ValueError("Expected the completed default monthly white-horse revision")
    if provider is None:
        provider = DynamicProvider(prepared)
    elif provider.directory.resolve() != prepared.resolve():
        raise ValueError("Snapshot and run disagree")
    data = provider.dataset
    sessions = [s for s in data["calendar"] if data["run_start"] <= s <= data["run_end"]]
    with (run / "daily_records.csv").open(encoding="utf-8-sig") as file:
        if sessions != [row["date"][:10] for row in csv.DictReader(file)]:
            raise ValueError("Daily records disagree with calendar")
    index = provider._frame(INDEX)
    features = [name.split(".")[-1] for name in data["features"]]
    positions = defaultdict(set)
    with (run / "daily_positions.csv").open(encoding="utf-8-sig") as file:
        for row in csv.DictReader(file):
            if float(row["amount"]) > 0:
                positions[row["date"][:10]].add(row["code"])
    previous = "warm"
    comparisons = []
    for (close, execution), audit in zip(
        reviews(sessions), read(run / "selection_audit.json"), strict=True
    ):
        if (close, execution) != (audit["asof"], audit["date"]):
            raise ValueError("Unexpected review date")
        closes = index.loc[:close, "close"].tail(220).tolist()
        state = regime(closes, previous)
        values = provider.financial[:, data["financial_calendar"].index(close), :]
        frame = pd.DataFrame(values, columns=features, index=data["symbols"])

        def pool(day):
            return [
                s
                for s in provider.get_index_stocks(INDEX, day)
                if s.startswith(("60", "00"))
                and not provider.st.is_st(qmt(s), day)
                and not provider._frame(s).at[pd.Timestamp(day), "paused"]
            ]

        # Finish the provisional list BEFORE reading next-session eligibility.
        today = pool(close)
        provisional = shortlist(frame.loc[today].rename_axis("code").reset_index(), state, close)
        protected = set()
        for code in positions[close].difference(provisional):
            bar = provider.get_price(
                code, end_date=close, count=1, fq="none", fields=["close", "high_limit"]
            ).iloc[-1]
            if bar["close"] >= bar["high_limit"]:
                protected.add(code)
        plan = preview(positions[close], provisional, protected)
        tomorrow = pool(execution)
        facts = frame.loc[tomorrow].rename_axis("code").reset_index()
        actual = shortlist(facts, state, close)
        reset = regime(closes, "warm")
        reset_selection = shortlist(facts, reset, close) if reset != state else actual
        if state != audit["temperature"] or actual != audit["selected"] or len(tomorrow) != audit["pool"]:
            raise ValueError(f"Selection differs from original on {execution}")
        comparisons.append(
            {
                "close": close,
                "execution": execution,
                "state": state,
                "reset_differs": reset != state,
                "reset_changes_list": actual != reset_selection,
                "pool_changed": set(today) != set(tomorrow),
                "provisional": provisional,
                "confirmed": actual,
                "preview": plan,
                "before": sorted(audit["before"]),
                "after": sorted(audit["after"]),
                "skipped": audit["skipped"],
            }
        )
        previous = state
    return {
        "run_id": run.name,
        "strategy_sha256": SOURCE,
        "dataset": provider.manifest["dataset_key"],
        "start": sessions[0],
        "end": sessions[-1],
        "sessions": len(sessions),
        "reviews": len(comparisons),
        "pool_changes": sum(x["pool_changed"] for x in comparisons),
        "top_six_changes": sum(x["provisional"] != x["confirmed"] for x in comparisons),
        "top_five_set_changes": sum(
            set(x["provisional"][:5]) != set(x["confirmed"][:5]) for x in comparisons
        ),
        "resets": sum(x["reset_differs"] for x in comparisons),
        "reset_list_changes": sum(x["reset_changes_list"] for x in comparisons),
        "execution_skips": sum(bool(x["skipped"]) for x in comparisons),
        "fills": verify_fills(run / "trades.csv", comparisons),
        "conditional_differences": compare_changes(comparisons),
        "proposed_entries": sum(len(x["preview"]["watch"]) for x in comparisons),
        "proposed_exits": sum(len(x["preview"]["exits"]) for x in comparisons),
        "preview_limit_warnings": sum(x["preview"]["confirm_limit"] for x in comparisons),
        "unchanged": sum(x["before"] == x["after"] for x in comparisons),
        "over_five": sum(len(x["after"]) > 5 for x in comparisons),
        "details": comparisons,
    }


def inventory(project, day, period):
    """Observe raw file coverage. No market API connection or account access."""
    from quantradar2.data_health import qmt_roots
    from quantradar2.qmt_files import CHINA, StreamReader
    from quantradar2.qmt_history import IndexHistory, StHistory
    from quantradar2.qmt_quarterly import _report, records
    from quantradar2.qmt_session_archive import archived_calendar

    root = qmt_roots()[0]
    history = root.parent / "data"
    index = IndexHistory.from_file(history / "SH_XXXXXX_2012_86400000.csv", "000300.SH")
    st = StHistory.from_file(history / "SH_XXXXXX_2011_86400000.csv")
    universe = index.members(day)
    stocks = [s for s in universe if s.startswith(("60", "00")) and not st.is_st(s, day)]
    if len(universe) != 300 or not stocks:
        raise ValueError("Incomplete constituent baseline")

    def last_bar(rows):
        dates = (
            datetime.fromtimestamp(row["timestamp_ms"] / 1000, CHINA).date().isoformat()
            for row in rows
            if row["close"] > 0
        )
        return max((d for d in dates if d <= day), default="missing")

    bars, reports, indices, incomplete = Counter(), Counter(), {}, []
    with StreamReader() as reader:
        for symbol in ["000300.SH", "000001.SH", "399001.SZ", *stocks]:
            code, market = symbol.split(".")
            daily = root / market / "86400" / (code + ".DAT")
            last = last_bar(reader.read(daily, "daily")) if daily.exists() else "missing"
            if symbol not in stocks:
                indices[symbol] = last
                continue
            bars[last] += 1
            complete = True
            visible = {}
            for table in (7001, 7002, 7003, 7008):
                path = root / "Finance" / market / "86400" / f"{code}_{table}.DAT"
                earliest = f"{int(day[:4]) - 3}-01-01"
                rows = records(table, path, reader.read(path, "finance"), earliest) if path.exists() else []
                visible[table] = {
                    end: (ann, values)
                    for ann, _, end, values in sorted(rows, key=lambda x: x[0])
                    if ann <= day
                }
                if period in visible[table]:
                    reports[str(table)] += 1
                else:
                    complete = False
            reports["all_four"] += int(complete)
            # Financial statement checks only, not a qualification of PB or the whole strategy.
            usable = _report(visible)
            if usable is not None and usable[0] == period:
                reports["quarterly_inputs"] += 1
            else:
                incomplete.append(symbol)
    calendar = archived_calendar(
        project / "var/quantradar2/data-cache", project / "var/qdata1/runtime/data-hub/calendar", day, day
    )
    return {
        "inspected": datetime.now(CHINA).isoformat(timespec="seconds"),
        "asof": day,
        "source": "local QMT files",
        "period": period,
        "symbols": len(stocks),
        "calendar_contains_day": bool(calendar and day in calendar[0]),
        "last_index_change": index.last_transition_date,
        "st_file": datetime.fromtimestamp(st.source["mtime_ns"] / 1e9, CHINA).date().isoformat(),
        "index_bars": indices,
        "stock_bars": dict(bars),
        "report_presence": dict(reports),
        "incomplete_quarterly": incomplete,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--project", type=Path, required=True, help="Installed QuantRadar2 with QMT adapters"
    )
    parser.add_argument("--asof", type=date.fromisoformat, help="Optional local data coverage check")
    parser.add_argument("--period", type=date.fromisoformat, help="Report period to check with --asof")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if bool(args.asof) != bool(args.period) or (args.period and args.period > args.asof):
        parser.error("Provide both dates, with period <= asof, or neither")
    project = args.project.resolve()
    sys.path.insert(0, str(project / "backend"))
    report = historical(project / "var/quantradar2/runs" / RUN)
    if args.asof:
        report["inventory"] = inventory(project, args.asof.isoformat(), args.period.isoformat())
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "details"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
