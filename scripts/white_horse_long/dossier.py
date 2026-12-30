"""Produce compact, local comparison tables and reconcile the new trading export."""

from __future__ import annotations

import argparse
import json
import shutil
import zipfile
from itertools import product
from pathlib import Path

from scripts.v2_white_horse_audit import rows, sha
from scripts.v2_white_horse_refresh import (
    compare_export,
    encode_records,
    export_records,
    price_lookup,
)

from . import BASE, REF_END, job, read, save
from .attribution import COMPONENTS, STYLES
from .experiments import EARLY_SERIES, SIZES, table
from .sim import FREQ, REGIMES

DIR = Path(__file__).resolve().parent
PROJECT = DIR.parents[1]
OUT = BASE / "results"
PUB = BASE / "publish"
LABEL = "white-horse-long-d422cb6a"
FOLDERS = dict(
    main="2016 年起",
    pre="原样本之前",
    old="原 CSV 期",
    early="2008–2015 年",
    tail="2016 年至 2026-12-28",
    current="原起点至 2026-12-28",
    long05="2005 年至 2026-12-28 压力测试",
    long08="2008 年至 2026-12-28 压力测试",
)
INCOME = dict(
    current="原起点至 12 月 28 日",
    old="原 CSV 期",
    main="2016 年起",
    tail="2016 年至 12 月 28 日",
    pre="原样本之前",
    early="2008–2015 年",
)
NATIVE = ("main", "m5", "m3", "m2", "through_dec", "through_ref")
NUM = (
    "cagr",
    "dd",
    "total",
    "tickets",
    "turnover",
    "sharpe",
    "vol",
    "invested",
    "largest",
    "mean_n",
    "final",
    "peak",
    "trough",
    "adjusted_p",
    "adj_lo",
    "adj_hi",
    "delta",
)


def select(data, fields):
    return {k: (round(data[k], 6) if isinstance(data[k], float) else data[k]) for k in fields if k in data}


def check_files():
    coverage = read(OUT / "crosscheck.json")
    if coverage["comparison_count"] != len(FOLDERS) * 108 or coverage["observations"] != len(INCOME) * 2:
        raise ValueError("Recheck the daily paths and profit bridges before publication")
    for label in ("main", "recent", "early", "continuous", "through_dec", "through_ref"):
        x = read(BASE / (label + "_verified.json"))
        if not x["full"] or x["digest_mismatch"] or x["drift"]:
            raise ValueError("Unverified input " + label)
    for item in NATIVE:
        control = read(OUT / (item + "_native.json"))
        if (
            control["id"] != job(item).name
            or control["max_error"] >= 0.01
            or control["max_cash_error"] >= 0.01
        ):
            raise ValueError("Missing native match for " + item)
    old = read(BASE / "old-replay-verified.json")
    if not old["offline"] or len(old["hashes"]) != 11:
        raise ValueError("Missing independent replay")
    files = sorted(OUT.glob("native_*.json"))
    if len(files) < 10 or any(read(file)["max_unexplained"] >= 0.01 for file in files):
        raise ValueError("Native ledger checks incomplete")


def records_file(reference):
    # Align only simultaneous rows to the original display order. All numbers
    # come from the independently simulated, current 223-fill ledger.
    root = job("through_ref")
    trades = rows(root / "trades.csv")
    prior = [t for t in trades if t["时间"][:10] <= REF_END]
    prices = price_lookup(root)
    aligned, audit = compare_export(export_records(prior, prices), rows(reference))
    if audit["differences"] or len(prior) != 214 or encode_records(aligned) != reference.read_bytes():
        raise ValueError("Reference trade export changed")
    if len(trades) != 223:
        raise ValueError("Unexpected extension")
    extra = list(reversed(export_records(trades, prices)[len(prior) :]))
    for name, values in (("aligned", aligned), ("additional", extra), ("latest", extra + aligned)):
        (PUB / (name + ".csv")).write_bytes(encode_records(values))
    if sha(PUB / "aligned.csv") != read(OUT / "csv_check.json")["file"]:
        raise AssertionError("Calibration SHA mismatch")


def grid_view(group, data, comparison):
    v = select(data, ("start", "end", "schedules", "bench_years"))
    v["grid"] = {}
    if len(data["grid"]) != 108:
        raise ValueError("Incomplete comparison")
    for rule, n, freq in product(REGIMES, (5, 3, 2), FREQ):
        key = f"{rule}-{n}-{freq}-strict"
        s = data["grid"][key]
        v["grid"][key] = select(s, (*NUM, "roll", "years"))
        comparison.append(
            {
                "区间": FOLDERS[group],
                "现金起点": data["start"],
                "截止": data["end"],
                "状态规则": REGIMES[rule],
                "最多持股": n,
                "调仓": FREQ[freq],
                "年化%": round(s["cagr"], 4),
                "最大回撤%": round(s["dd"], 4),
                "累计%": round(s["total"], 4),
                "期末万元": round(s["final"] / 1e4, 4),
                "年化波动%": round(s["vol"], 4),
                "夏普_无风险2%": round(s["sharpe"], 4),
                "成交笔数": s["tickets"],
                "单边年换手倍数": round(s["turnover"], 4),
                "平均股票仓位%": round(s["invested"], 4),
                "最高个股权重%": round(s["largest"], 4),
                "年化对数差_百分点": round(s["delta"], 4),
                "同时区间下界": round(s["adj_lo"], 4),
                "同时区间上界": round(s["adj_hi"], 4),
                "多重校正p": round(s["adjusted_p"], 5),
                "策略键": key,
                **{k: round(x, 4) for k, x in s["years"].items()},
            }
        )
        m = data["monthlies"][key]
        if abs(100 * (product_return(m) - 1) - s["total"]) > 1.0e-6:
            raise ValueError("Monthly series does not match daily NAV")
    v["curve"] = {k: [round(x, 6) for x in d] for k, d in data["monthlies"].items()}
    v["legacy"] = select(data["legacy"], NUM + ("years",))
    v["equal"] = {str(n): select(data["size"][f"base-{n}-M-equal"], NUM) for n in (2, 3, 5)}
    v["bench"] = select(data["benchmarks"]["csi" if group in EARLY_SERIES else "etf"], NUM)
    return v


def product_return(m):
    import math

    return math.prod(1 + x / 100 for x in m)


def contribution(group, book, stats, bridge):
    values = read(OUT / (group + "_factor.json"))[book]
    components = {k: round(v["yuan"] / 1e4, 6) for k, v in values["components"].items() if k != "rounding"}
    if abs(sum(components.values()) * 1e4 - (stats["final"] - 1e6)) > 0.1:
        raise ValueError("Income split does not equal total profit")
    for k, v in values["components"].items():
        bridge.append(
            {
                "期间": INCOME[group],
                "口径": SIZES[book],
                "现金起点": stats["start"],
                "截止": stats["end"],
                "分项": COMPONENTS[k],
                "模型贡献万元": round(v["yuan"] / 1e4, 6),
                "占净利润%": round(v["yuan"] / values["total"] * 100, 4),
                "年化对数贡献百分点": round(v["annual_log"], 5),
                "增加盈利收益率与净现金流后万元": round(values["augmented"][k]["yuan"] / 1e4, 6),
                "限可买股票模型万元": round(values["buyable"][k]["yuan"] / 1e4, 6),
            }
        )
    for k in ("ep", "net"):
        bridge.append(
            {
                "期间": INCOME[group],
                "口径": SIZES[book],
                "现金起点": stats["start"],
                "截止": stats["end"],
                "分项": COMPONENTS[k],
                "增加盈利收益率与净现金流后万元": round(values["augmented"][k]["yuan"] / 1e4, 6),
            }
        )
    return dict(
        parts=components,
        total=round(values["total"] / 1e4, 5),
        states={k: dict(n=v["n"], pnl=round(v["net_yuan"] / 1e4, 4)) for k, v in values["states"].items()},
        stats=select(stats, NUM + ("start", "end", "div")),
        stocks=[dict(code=x["code"], pnl=round(x["pnl"] / 1e4, 5)) for x in stats["stocks"][:6]],
        without=round(
            stats["without_top"]["cagr"] if "without_top" in stats else stats["tests"]["omit1"]["cagr"], 5
        ),
    )


def tests_table():
    tests = read(OUT / "persistence.json")["segments"]
    data = []
    desc = {
        "sector_only": "行业调整",
        "defensive": "再控制规模、动量、低波动和股息",
        "expanded": "再控制低PB、ROA、增长、盈利收益率和净现金流，排除被测项",
    }
    for period, sub in tests.items():
        for style, test in sub.items():
            for label, r in test.items():
                data.append(
                    {
                        "样本": {
                            "early": "2008–2015",
                            "pre": "2016-01 至 2021-09",
                            "known": "2021-11 至 2026-10",
                            "main": "2016-01 至 2026-10",
                        }[period],
                        "因子": STYLES[style],
                        "调整": desc[label],
                        "月份": r["n"],
                        "月均秩相关": round(r["mean"], 6),
                        "稳健t": round(r["t"], 4),
                        "95%下界": round(r["lo"], 5),
                        "95%上界": round(r["hi"], 5),
                        "组内Holm校正p": round(r["p_holm"], 7),
                        "正相关窗口": r["positive36"],
                        "滚动36月窗口数": r["rolling"],
                    }
                )
    table(PUB / "factors.csv", data)
    return {
        k: {
            name: {
                label: select(v, ("n", "mean", "t", "p_holm", "positive36", "rolling"))
                for label, v in vals.items()
            }
            for name, vals in items.items()
        }
        for k, items in tests.items()
    }


def bundle_data():
    comparison, bridge = [], []
    data = {}
    impl = read(OUT / "implementation.json")
    income = {}
    threshold = read(OUT / "thresholds.json")
    near = {}
    for key in FOLDERS:
        m = read(OUT / (key + ".json"))
        data[key] = grid_view(key, m, comparison)
        near[key] = {
            k: select(v, ("cagr", "dd", "changed", "hot_months", "cold_months"))
            for k, v in threshold["results"][key]["rows"].items()
            if "/" in k
        }
    for group in INCOME:
        stats = impl["intervals"].get(group) or read(OUT / (group + ".json"))
        income[group] = {k: contribution(group, k, stats[k], bridge) for k in ("legacy", "strict")}
    table(PUB / "comparison.csv", comparison)
    table(PUB / "contribution.csv", bridge)
    return dict(
        groups=data,
        income=income,
        styles=STYLES,
        titles=REGIMES,
        names=COMPONENTS,
        freq=FREQ,
        tests=tests_table(),
        cuts=near,
        cold=threshold["rows"],
        hot=threshold["cols"],
        ids={k: job(k).name for k in NATIVE},
    )


def render():
    html = (DIR / "report.html").read_text(encoding="utf8")
    if html.count("__EVIDENCE__") != 1:
        raise ValueError("Missing report placeholder")
    data = json.dumps(bundle_data(), ensure_ascii=False, allow_nan=False, separators=(",", ":")).replace(
        "<", r"\u003c"
    )
    (PUB / "report.html").write_text(html.replace("__EVIDENCE__", data), encoding="utf8")


def package():
    items = {p.name: p for p in PUB.iterdir() if p.is_file() and p.suffix in (".csv", ".html", ".md")}
    items.update(
        {
            "results/" + p.name: p
            for p in OUT.iterdir()
            if p.is_file() and p.suffix in (".csv", ".json") and p.name != "new_reference_native.json"
        }
    )
    for f in ("main", "recent", "early", "continuous", "through_dec", "through_ref"):
        items["evidence/" + f + "_verified.json"] = BASE / (f + "_verified.json")
    items["evidence/old-replay-verified.json"] = BASE / "old-replay-verified.json"
    items["evidence/financial-table-coverage.json"] = BASE / "financial-table-coverage.json"
    for file in [
        *DIR.glob("*.py"),
        DIR / "protocol.md",
        DIR / "report.html",
        PROJECT / "examples/v2/white_horse_long.py",
        PROJECT / "examples/v2/white_horse_rotation.py",
        PROJECT / "tests/v2/test_white_horse_long.py",
    ]:
        items["code/" + file.relative_to(PROJECT).as_posix()] = file
    manifest = dict(
        hashes={name: sha(p) for name, p in sorted(items.items())},
        runs={k: job(k).name for k in NATIVE},
        strategy=read(BASE / "comparison.json"),
    )
    save(PUB / "manifest.json", manifest)
    items["manifest.json"] = PUB / "manifest.json"
    with zipfile.ZipFile(PUB / "research.zip", "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for name, p in sorted(items.items()):
            z.write(p, name)
    with zipfile.ZipFile(PUB / "research.zip") as z:
        import hashlib

        if z.testzip() is not None or set(z.namelist()) != set(items):
            raise ValueError("Corrupt archive")
        for name, checksum in manifest["hashes"].items():
            if hashlib.sha256(z.read(name)).hexdigest() != checksum:
                raise ValueError("Invalid archive member " + name)
    print(len(items), "files", (PUB / "research.zip").stat().st_size, "bytes")


def main(reference, install):
    PUB.mkdir(exist_ok=True, parents=True)
    check_files()
    records_file(reference)
    render()
    shutil.copyfile(PROJECT / "docs/WHITE_HORSE_LONG.md", PUB / "study.md")
    package()
    if install:
        dst = PROJECT / "frontend/dist-v2/assets" / LABEL
        dst.mkdir(parents=True, exist_ok=True)
        for name in (
            "report.html",
            "research.zip",
            "study.md",
            "manifest.json",
            "comparison.csv",
            "contribution.csv",
            "factors.csv",
            "latest.csv",
            "additional.csv",
            "aligned.csv",
        ):
            shutil.copyfile(PUB / name, dst / name)
            if sha(PUB / name) != sha(dst / name):
                raise ValueError("Static asset verification failed")
        print("http://127.0.0.1:7242/assets/" + LABEL + "/report.html")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("reference", type=Path)
    p.add_argument("--install", action="store_true")
    args = p.parse_args()
    main(args.reference, args.install)
