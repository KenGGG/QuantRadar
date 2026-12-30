"""Freeze QMT files through QuantRadar's pinned reader, including retired tickers."""

import hashlib
import re
import struct
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed

import numpy as np
import pandas as pd
from common import END, INDICES, OUT, QR, load, read_json, save, sha, write_json
from quantradar2.data_health import qmt_roots
from quantradar2.dynamic_prepared import _events
from quantradar2.hub_history import _FINANCE_LAYOUTS, _raw_day
from quantradar2.qmt_files import PARSER_REVISION, StreamReader, executable
from quantradar2.qmt_history import StHistory
from quantradar2.qmt_quarterly import _num, operating_cash

ROOT = qmt_roots()[0].parent
DATA = ROOT / "datadir"
CACHE = QR / "var/quantradar2/data-cache/qmt-recovered-daily"
FROZEN = OUT / "frozen"
FROZEN.mkdir(exist_ok=True)


def universe():
    stocks = set()
    for m, prefix in [("SH", "60"), ("SZ", "(?:00|30)")]:
        for f in (DATA / m / "86400").glob("*.DAT"):
            if re.fullmatch(prefix + r"\d{4}", f.stem):
                stocks.add(f.stem + "." + m)
        for f in (DATA / "Finance" / m / "86400").glob("*_7002.DAT"):
            if re.fullmatch(prefix + r"\d{4}_7002", f.stem):
                stocks.add(f.stem[:6] + "." + m)
        for f in CACHE.glob("*." + m + ".csv"):
            if re.fullmatch(prefix + r"\d{4}", f.stem[:6]):
                stocks.add(f.stem)
    return sorted(stocks)


def prices(s, reader, sources):
    c, m = s.split(".")
    p = DATA / m / "86400" / (c + ".DAT")
    if p.is_file():
        sources[str(p)] = sha(p)
        rows = reader.read(p, "daily")
        a = np.array(
            [
                [
                    r["timestamp_ms"],
                    r["open"],
                    r["high"],
                    r["low"],
                    r["close"],
                    r["volume"] * 100,
                    r["amount"] * 100,
                    r["file_pre_close"],
                ]
                for r in rows
            ],
            dtype=float,
        )
    elif (CACHE / (s + ".csv")).is_file():
        p = CACHE / (s + ".csv")
        sources[str(p)] = sha(p)
        df = pd.read_csv(p, parse_dates=["date"])
        df["ms"] = df.date.dt.tz_localize("Asia/Shanghai").astype("int64") / 1e6
        a = df[["ms", "open", "high", "low", "close", "volume", "money", "pre_close"]].to_numpy(
            float
        )
    else:
        return None
    if not len(a):
        return None
    a[:, 0] = np.floor((a[:, 0] + 28800000) / 86400000)
    a[:, [1, 2, 3, 4, 7]] = a[:, [1, 2, 3, 4, 7]].round(3 if s in INDICES else 2)
    assert np.all(np.diff(a[:, 0]) > 0)
    return a


def reports(s, reader, sources, counts):
    c, m = s.split(".")
    filings = []
    for table in (7001, 7002, 7003, 7004, 7008):
        p = DATA / "Finance" / m / "86400" / f"{c}_{table}.DAT"
        if not p.is_file():
            counts["no_" + str(table)] += 1
            continue
        raw = p.read_bytes()
        sources[str(p)] = hashlib.sha256(raw).hexdigest()
        rows = reader.read(p, "finance")
        stride, offset, _ = _FINANCE_LAYOUTS[table]
        assert len(raw) % stride == 0, (s, table)
        for i, row in enumerate(rows):
            if table != 7004 and row["report_date"][:10] < "2010-01-01":
                continue
            raw_period, raw_ann = struct.unpack_from("<2q", raw, i * stride + offset)
            try:
                period = _raw_day(raw_period, "period").isoformat()
                ann = _raw_day(raw_ann, "announcement").isoformat()
            except ValueError:
                counts["invalid_date_" + str(table)] += 1
                continue
            if period != row["report_date"][:10] or ann != row["announce_date"][:10]:
                counts["misaligned_" + str(table)] += 1
                continue
            if table != 7004 and ann < period:
                counts["early_" + str(table)] += 1
                continue
            if ann > END or period > END:
                continue
            d = row["data"]
            if table == 7004:
                v = (d.get("total_share"),)
                if not _num(v[0]) > 0:
                    continue
            else:
                vals = d["values"]
                if table == 7001:
                    assert d["column_names"][106] == "tot_shrhldr_eqy_excl_min_int"
                    v = [vals[i] for i in (73, 106, 98)]
                elif table == 7002:
                    assert (
                        d["column_names"][25] == "net_profit_excl_min_int_inc"
                        and d["column_names"][41] == "net_profit_incl_min_int_inc"
                    )
                    v = [vals[i] for i in (0, 28, 41, 25, 44)]
                elif table == 7003:
                    v = operating_cash(vals)
                else:
                    assert len(vals) == 41
                    v = [vals[i] for i in (39, 40, 23, 16, 1, 9, 11, 12)]
            filings.append((max(ann, period), table, period, tuple(map(_num, v))))
    return sorted(filings, key=lambda r: r[:3])


def part(idx, syms):
    dest = FROZEN / f"chunk{idx:03d}.pkl"
    if dest.exists() and load(dest)[0] == syms:
        return idx, "exists"
    data = {}
    counts = Counter()
    sources = {}
    errors = {}
    with StreamReader() as reader:
        for s in syms:
            try:
                a = prices(s, reader, sources)
                if a is None:
                    counts["no_daily"] += 1
                    continue
                if a[-1, 0] < np.datetime64("2013-01-01").astype(int):
                    counts["old_inactive"] += 1
                    continue
                f = reports(s, reader, sources, counts) if s not in INDICES else []
                data[s] = (a, f)
            except (OSError, ValueError, RuntimeError, KeyError) as e:
                errors[s] = repr(e)
    save(dest, (syms, data, sources, dict(counts), errors))
    return idx, (len(data), errors)


def snapshot():
    stocks = universe()
    syms = INDICES + stocks
    print("symbols", len(stocks), flush=True)
    hist = StHistory.from_file(ROOT / "data/SH_XXXXXX_2011_86400000.csv")
    sectors = {}
    for f in sorted((DATA / "Sector" / "申万一级行业板块").glob("SW1*")):
        for s in re.findall(
            r"\d{6}\.(?:SH|SZ)", f.read_bytes().decode("gb18030", errors="replace")
        ):
            sectors[s] = f.name[3:]
    if not (FROZEN / "corporate-actions.json").is_file():
        details = _events(syms, ROOT, FROZEN)
        write_json(FROZEN / "action-identity.json", details)
    acts = read_json(FROZEN / "corporate-actions.json")["rows"]
    print("actions", len(acts), sum(len(row["events"]) for row in acts), len(sectors), flush=True)
    print(
        next((row["events"][-2:] for row in acts if row["symbol"] == "601088.SH"), []), flush=True
    )
    batches = [syms[i : i + 65] for i in range(0, len(syms), 65)]
    with ProcessPoolExecutor(max_workers=6) as pool:
        jobs = [pool.submit(part, i, g) for i, g in enumerate(batches)]
        for j, job in enumerate(as_completed(jobs)):
            idx, res = job.result()
            if j % 5 == 0 or (res != "exists" and res[1]):
                print(j + 1, "/", len(jobs), idx, res, flush=True)
    files = {}
    stats = Counter()
    errors = {}
    daily = {}
    chunks = []
    for i, g in enumerate(batches):
        p = FROZEN / f"chunk{i:03d}.pkl"
        sy, data, source, count, err = load(p)
        assert sy == g
        files.update(source)
        stats.update(count)
        errors.update(err)
        chunks.append((p.name, sha(p)))
        for s, (a, f) in data.items():
            daily[s] = (
                str(np.datetime64(int(a[0, 0]), "D")),
                str(np.datetime64(int(a[-1, 0]), "D")),
                len(a),
                max((e[2] for e in f if e[1] == 7002), default=""),
            )
    print(
        "captured", len(daily), len(files), stats, "errors", len(errors), list(errors.items())[:6]
    )
    print(
        Counter([v[1] for v in daily.values()]).most_common(10),
        Counter([v[3] for v in daily.values()]).most_common(10),
    )
    write_json(
        FROZEN / "source.json",
        {
            "symbols": stocks,
            "daily": daily,
            "stats": stats,
            "errors": errors,
            "st": hist._by_symbol,
            "st_identity": hist.source,
            "sectors": sectors,
            "files": files,
            "chunks": chunks,
            "parser": PARSER_REVISION,
            "reader": sha(executable()),
            "actions": sha(FROZEN / "corporate-actions.json"),
        },
    )


if __name__ == "__main__":
    snapshot()
