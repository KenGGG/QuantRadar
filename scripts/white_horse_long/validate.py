"""QuantRadar-native comparisons, daily ledger, selection and fee checks."""

from __future__ import annotations

import numpy as np
from quantradar2.dynamic_prepared import qmt

from scripts.v2_white_horse_audit import rows, sha
from scripts.v2_white_horse_refresh import (
    compare_export,
    encode_records,
    export_records,
    price_lookup,
)

from . import BASE, REF_END, job, read, save
from .sim import Case, Panel, Research, metrics

OUT = BASE / "results"


def suspended_mark(p, day, symbol, native_mark, amount, events):
    """Attribute a pre-2008 double-split pricing difference, never overwrite NAV."""
    j, t = p.idx[symbol], p.on(day)
    if day >= "2008-01-01" or not p.paused[t - 1, j] or p.split[t, j] == 1.0:
        raise ValueError(f"Unexplained price difference {day} {symbol}")
    d = t - 1
    while d > 0 and p.paused[d, j]:
        d -= 1
    factors = [
        1 + e["stock_bonus"] + e["stock_gift"]
        for e in events
        if p.days[d] < e["date"] <= day and e["stock_bonus"] + e["stock_gift"] > 0
    ]
    close = float(p.close[t, j])
    if (
        len(factors) < 2
        or abs(np.prod(factors) - p.split[t, j]) > 1.0e-7
        or abs(close / factors[-1] - native_mark) > 1.0e-7
    ):
        raise ValueError(f"Unexplained split difference {day} {symbol}")
    return dict(
        date=day,
        symbol=symbol,
        factors=factors,
        shares=amount,
        qmt_close=close,
        native_mark=native_mark,
        delta=(native_mark - close) * amount,
    )


def native(s, label, case, *, external=None):
    p = s.p
    m = job(label) if external is None else external
    if read(m / "completion.json")["status"] != "SUCCEEDED":
        raise ValueError("Native run is incomplete")
    q = read(m / "request.json")
    dsid = (
        read(m / "prepared/dynamic-manifest.json")["dataset_key"]
        if external is None
        else read(m / "evidence.json")["input_key"]
    )
    if dsid != p.meta["key"]:
        raise ValueError("Control uses a different frozen input")
    r = s.run(case, p.on(q["start_date"]), p.on(q["end_date"]), detail=True)
    book = rows(m / "daily_records.csv")
    values = np.array([float(x["total_value"]) for x in book])
    if [v["date"][:10] for v in book] != list(p.days[r.start : r.end + 1]):
        raise ValueError("Ledger date discrepancy")
    actual = rows(m / "trades.csv")

    def mismatch(msg):
        raise ValueError(label + " " + msg)

    for i, (row, t) in enumerate(zip(actual, r.trades)):
        if (
            (row["时间"][:10], qmt(row["标的"]), int(row["数量"])) != t[:3]
            or abs(float(row["价格"]) - t[3]) > 1.0e-7
            or abs(float(row["cost"]) - t[4]) > 1.0e-6
        ):
            mismatch("Trade differs " + str((i, row, t)))
    if len(actual) != len(r.trades):
        mismatch("Trade count differs " + str((len(actual), len(r.trades))))
    audits = read(m / "selection_audit.json")
    if len(audits) != len(r.decisions):
        mismatch("Review dates differ")
    for v, u in zip(audits, r.decisions):
        if (v["date"], v["asof"], v["temperature"], v["qualified"], [qmt(i) for i in v["selected"]]) != (
            u["date"],
            u["asof"],
            u["state"],
            u["eligible"],
            u["selected"],
        ):
            mismatch("Ranking differs " + str((v["date"], v["qualified"], v["selected"], u)))
    daily = {d: {} for d in p.days[r.start + 1 : r.end + 1]}
    positions = {}
    for row in rows(m / "daily_positions.csv"):
        day, symbol = row["date"][:10], qmt(row["code"])
        daily[day][symbol] = int(float(row["amount"]))
        positions[day, symbol] = float(row["price"])
    for day, held in zip(daily, r.hold, strict=True):
        if daily[day] != held:
            mismatch("Position discrepancy " + str((day, daily[day], held)))
    delta = values - r.nav
    cash_errors = abs(np.array([float(x["cash"]) for x in book[1:]]) - r.level[1:, 5])
    if cash_errors.max() >= 0.01:
        mismatch("Cash differs on " + book[1 + int(cash_errors.argmax())]["date"])
    residual = delta.copy()
    observations = []
    for k in np.flatnonzero(abs(delta) >= 0.01):
        day = book[k]["date"][:10]
        if p.label not in ("early", "continuous") or day >= "2008-01-01":
            mismatch("NAV differs " + str((day, delta[k])))
        events = read(job(p.label) / "prepared/corporate-actions.json")["rows"]
        for symbol, qty in daily[day].items():
            mark = positions[day, symbol]
            if abs(mark - p.close[p.on(day), p.idx[symbol]]) <= 1.0e-7:
                continue
            record = next(v for v in events if v["symbol"] == symbol)
            obs = suspended_mark(p, day, symbol, mark, qty, record["events"])
            observations.append(obs)
            residual[k] -= obs["delta"]
    if abs(residual).max() >= 0.01:
        mismatch("Unexplained NAV discrepancy " + str(abs(residual).max()))
    return dict(
        name=label,
        id=m.name,
        n=len(actual),
        reviews=len(audits),
        days=len(book),
        dataset=dsid,
        max_error=float(abs(delta).max()),
        source=sha(m / "strategy.py"),
        valuation_observations=observations,
        max_unexplained=float(abs(residual).max()),
        max_cash_error=float(cash_errors.max()),
        **{k: v for k, v in r.stats().items() if k in ("cagr", "dd", "total", "final", "start", "end")},
    )


def check_csv(m, reference):
    original = rows(reference)
    trades = rows(m / "trades.csv")
    prior = [t for t in trades if t["时间"][:10] <= REF_END]
    records = export_records(prior, price_lookup(m))
    aligned, comparison = compare_export(records, original)
    data = encode_records(aligned)
    equal = data == reference.read_bytes()
    stat = dict(
        checks=comparison["comparisons"],
        matches=len(records),
        differences=len(comparison["differences"]),
        equal=equal,
        file=sha(reference),
    )
    if not equal:
        stat["first_differences"] = comparison["differences"][:3]
    return stat


def reference(label, reference_file):
    m = job(label)
    source = read(m / "request.json")
    if source["start_date"] != "2021-10-15":
        raise ValueError("Expected original start")
    result = check_csv(m, reference_file)
    curve = rows(m / "daily_records.csv")
    for day in [REF_END, "2026-12-25", "2026-12-28"]:
        if day > source["end_date"]:
            continue
        values = [float(d["total_value"]) for d in curve if d["date"][:10] <= day]
        orders = [d for d in rows(m / "trades.csv") if d["时间"][:10] <= day]
        result[day] = dict(n=len(orders), **metrics(values))
    save(OUT / "csv_check.json", result)
    return result


if __name__ == "__main__":
    import sys

    label = sys.argv[1]
    s = Research(Panel(label))
    out = []
    for name in sys.argv[2:]:
        q = read(job(name) / "request.json")
        cfg = q["extras"]
        case = (
            Case(size="legacy")
            if not cfg
            else Case(
                n=cfg.get("target", 5), freq=cfg.get("frequency_code", "M"), rule=cfg.get("mode", "base")
            )
        )
        val = native(s, name, case)
        save(OUT / (name + "_native.json"), val)
        print(val)
        out.append(val)
