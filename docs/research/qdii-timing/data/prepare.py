"""Normalize frozen FRED, Eastmoney, and local QMT observations."""

from __future__ import annotations

import argparse
import csv
from datetime import datetime
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import sys
from zipfile import ZipFile
from zoneinfo import ZoneInfo


BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[3]
sys.path.insert(0, str(ROOT / "backend"))

ETF_CODES = ("513500", "159612", "513650", "513100", "159941", "513300", "159696", "159501", "159655")
FIELDS = ("date", "open", "high", "low", "close", "volume", "amount")
QFQ_FIELDS = ("adj_open", "adj_high", "adj_low", "adj_close")
CHINA = ZoneInfo("Asia/Shanghai")
FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=SP500,NASDAQ100,DEXCHUS"
EASTMONEY_URL = "https://push2his.eastmoney.com/api/qt/stock/kline/get"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def write_rows(path, rows, fields):
    rows = list(rows)
    dates = [row["date"] for row in rows]
    if not dates or dates != sorted(set(dates)):
        raise ValueError(f"{path.name}: missing, unordered or duplicate dates")
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    return {"rows": len(rows), "start": dates[0], "end": dates[-1], "sha256": digest(path)}


def fred_rows(source, file_name, series):
    with ZipFile(source) as archive:
        lines = io.TextIOWrapper(archive.open(file_name), encoding="utf-8-sig")
        return [
            {"date": row["observation_date"], "close": float(row[series])}
            for row in csv.DictReader(lines)
            if row[series] not in ("", ".")
        ]


def read_kline(path, code):
    payload = json.loads(path.read_bytes())["data"]
    if not payload or payload["code"] != code:
        raise ValueError(f"Unexpected Eastmoney symbol for {path.name}")
    rows = {}
    for line in payload["klines"]:
        day, opn, close, high, low, volume, amount, _, _, _, turnover = line.split(",")
        row = {
            "date": day, "open": float(opn), "high": float(high), "low": float(low),
            "close": float(close), "volume": int(volume), "amount": float(amount),
            "turnover_pct": float(turnover),
        }
        if day in rows or not (0 < row["low"] <= min(row["open"], row["close"]) <= max(row["open"], row["close"]) <= row["high"]):
            raise ValueError(f"Duplicate or invalid OHLC in {path.name}: {day}")
        rows[day] = row
    return payload["name"], rows


def nav_rows(path):
    source = path.read_text(encoding="utf-8-sig", errors="strict")

    def values(variable):
        match = re.search(rf"\b{variable}\s*=\s*(.*?);", source, re.S)
        return json.loads(match.group(1))

    def local_day(stamp):
        return datetime.fromtimestamp(stamp / 1000, CHINA).date().isoformat()

    unit = {local_day(row["x"]): row["y"] for row in values("Data_netWorthTrend")}
    cumulative = {local_day(stamp): value for stamp, value in values("Data_ACWorthTrend")}
    return unit, cumulative


def audit_qmt(code, raw):
    from quantradar2.data_health import qmt_roots
    from quantradar2.qmt_files import PARSER_REVISION, read_file

    market = "SH" if code.startswith("5") else "SZ"
    candidates = [root / market / "86400" / f"{code}.DAT" for root in qmt_roots()]
    source = next((path for path in candidates if path.is_file()), None)
    if source is None:
        return {"status": "no local DAT"}
    before = digest(source)
    rows = read_file(source, "daily")
    if digest(source) != before:
        raise ValueError(f"QMT source changed: {code}")
    compared = 0
    mismatches = []
    for row in rows:
        other = raw.get(row["date"])
        if other is None:
            continue
        compared += 1
        if any(abs(row[field] - other[field]) > 0.00101 for field in ("open", "high", "low", "close")):
            mismatches.append(row["date"])
    return {
        "status": "compared", "parser_revision": PARSER_REVISION, "source": str(source),
        "sha256": before, "qmt_rows": len(rows), "overlap": compared,
        "ohlc_mismatch_gt_0.00101": len(mismatches), "sample_mismatches": mismatches[:10],
        "start": rows[0]["date"], "end": rows[-1]["date"],
    }


def prepare_etf(output, code, compare_qmt):
    source = output / "raw"
    raw_path = source / f"{code}-raw.json"
    adjusted_path = source / f"{code}-qfq.json"
    nav_path = source / f"{code}-nav.js"
    name, raw = read_kline(raw_path, code)
    _, adjusted = read_kline(adjusted_path, code)
    if raw.keys() != adjusted.keys():
        raise ValueError(f"Raw and adjusted date sets differ for {code}")
    unit, cumulative = nav_rows(nav_path)
    rows = []
    for day, row in sorted(raw.items()):
        adj = adjusted[day]
        rows.append({
            **row,
            **{f"adj_{field}": adj[field] for field in ("open", "high", "low", "close")},
            "nav": unit.get(day), "cumulative_nav": cumulative.get(day),
        })
    nav_data = [
        {"date": day, "nav": unit.get(day), "cumulative_nav": cumulative.get(day)}
        for day in sorted(unit.keys() | cumulative.keys())
    ]
    return {
        **write_rows(output / f"{code}.csv", rows, FIELDS + ("turnover_pct",) + QFQ_FIELDS + ("nav", "cumulative_nav")),
        "name": name,
        "nav": write_rows(output / f"{code}-nav.csv", nav_data, ("date", "nav", "cumulative_nav")),
        "same_reference_day_nav_overlap": sum(row["nav"] is not None for row in rows),
        "raw_sources": {path.name: digest(path) for path in (raw_path, adjusted_path, nav_path)},
        "kline_endpoint": EASTMONEY_URL,
        "kline_fields": {"f51": "date", "f52": "open", "f53": "close", "f54": "high", "f55": "low", "f56": "volume_lots", "f57": "amount_cny", "f61": "turnover_pct"},
        "kline_parameters": {"secid": ("1." if code.startswith("5") else "0.") + code, "klt": 101, "raw_fqt": 0, "adjusted_fqt": 1, "end": "20261106"},
        "nav_endpoint": f"https://fund.eastmoney.com/pingzhongdata/{code}.js",
        "nav_publication_timestamps_verified": False,
        "qmt_audit": audit_qmt(code, raw) if compare_qmt else None,
    }


def prepare_index_archive(output, code, series, ref_rows, target):
    path = output / "raw" / f"{code}-raw.json"
    name, archive = read_kline(path, code)
    differences = {
        row["date"]: round(archive[row["date"]]["close"] - row["close"], 6)
        for row in ref_rows if row["date"] in archive
    }
    if len(differences) < 1000 or max(abs(delta) / archive[day]["close"] for day, delta in differences.items()) > 0.0005:
        raise ValueError(f"Archive does not reconcile with {series}: {code}")
    fields = FIELDS[:5]
    rows = ({key: row[key] for key in fields} for _, row in sorted(archive.items()))
    return {
        **write_rows(output / target, rows, fields),
        "provider": "Eastmoney",
        "code": code,
        "name": name,
        "url": EASTMONEY_URL,
        "parameters": {"secid": f"100.{code}", "klt": 101, "fqt": 0, "beg": "19500101", "end": "20261106"},
        "raw_sha256": digest(path),
        "crosscheck": {
            "FRED_series": series,
            "overlap": len(differences),
            "max_close_abs_delta": max(abs(delta) for delta in differences.values()),
            "close_deltas_over_one_cent": {day: delta for day, delta in differences.items() if abs(delta) > 0.01},
        },
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--data", type=Path, default=BASE)
    cli.add_argument("--qmt-audit", action="store_true")
    cli.add_argument("--fred-only", action="store_true")
    args = cli.parse_args()
    output = args.data
    fred = output / "fred-source.zip"
    manifest = {"fred": {"url": FRED_URL, "sha256": digest(fred)}, "series": {}, "etfs": {}}
    refs = {}
    for name, series, file_name in [
        ("spx", "SP500", "daily,_close.csv"), ("ndx", "NASDAQ100", "daily,_close.csv"),
        ("usdcny", "DEXCHUS", "daily.csv"),
    ]:
        rows = refs[name] = fred_rows(fred, file_name, series)
        target = "spx-fred.csv" if name == "spx" and not args.fred_only else f"{name}.csv"
        manifest["series"][name] = {
            **write_rows(output / target, rows, ("date", "close")),
            "provider": "FRED", "series": series,
        }
    if not args.fred_only:
        manifest["series"]["spx_fred"] = manifest["series"].pop("spx")
        manifest["series"]["spx"] = prepare_index_archive(output, "SPX", "SP500", refs["spx"], "spx.csv")
        manifest["series"]["ndx_ohlc"] = prepare_index_archive(output, "NDX100", "NASDAQ100", refs["ndx"], "ndx-ohlc.csv")
        for code in ETF_CODES:
            manifest["etfs"][code] = prepare_etf(output, code, args.qmt_audit)
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
