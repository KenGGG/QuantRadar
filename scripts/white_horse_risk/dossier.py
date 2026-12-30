"""Publish a self-contained, static research appendix. Nothing is sent to a broker or chat."""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import zipfile
from collections import Counter
from hashlib import sha256
from pathlib import Path

import numpy as np

from scripts.white_horse_long import BASE
from scripts.white_horse_long.experiments import table
from scripts.white_horse_long.sim import metrics

from . import BOOKS, PERIODS, RESULTS, RISK, ROOT, read, save
from .rules import INDEX

LABEL = RISK.name
PUB = RISK / "publish"
HERE = Path(__file__).parent
SOURCE = ROOT / "examples/v2/white_horse_drawdown.py"
TEST = ROOT / "tests/v2/test_white_horse_risk.py"
URL = "http://127.0.0.1:7242/assets/" + LABEL + "/"
CONTROLS = ("half12", "loss12", "loss5", "down3", "lowhalf12")
FILES = [
    "report.html",
    "comparison.csv",
    "reductions.csv",
    "touch.csv",
    "streaks.csv",
    "combinations.csv",
    "strategy.py",
    "study.md",
    "manifest.json",
    "research.zip",
]


def digest(path):
    with path.open("rb") as f:
        h = sha256()
        for buf in iter(lambda: f.read(1024 * 1024), b""):
            h.update(buf)
        return h.hexdigest()


def rows(name):
    with (RESULTS / (name + ".csv")).open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def display_stats(stats):
    names = (
        "cagr",
        "dd",
        "invested",
        "worst_month",
        "worst_day",
        "vol",
        "avg_largest",
        "largest",
        "sharpe",
        "calmar",
        "tickets",
        "stops",
        "deferred",
        "overlap",
        "peak",
        "trough",
        "recovered",
        "deep20",
        "underwater",
        "changes",
    )
    return {k: round(stats[k], 5) if isinstance(stats[k], float) else stats[k] for k in names}


def collect():
    all_cases = []
    evidence = {}
    verified = 0
    total_days = 0
    fills = 0
    for g, label in PERIODS.items():
        d = read(RESULTS / (g + ".json"))
        values = rows(g + "_nav")
        timing = [x["date"] for x in values]
        end = [
            i for i in range(1, len(timing)) if i == len(timing) - 1 or timing[i][:7] != timing[i + 1][:7]
        ]
        periods = [timing[t][:7] for t in end]
        if len(timing) != d["days"] or timing[0] != d["start"] or timing[-1] != d["end"]:
            raise ValueError(g)
        info = dict(start=d["start"], end=d["end"], label=label, months=periods)
        order_count = Counter((q["book"], q["key"]) for q in rows(g + "_orders"))
        exit_count = Counter((q["book"], q["key"]) for q in rows(g + "_events"))
        for book in BOOKS:
            verified += d[book + "_checked"]
            info[book] = {}
            for k, case in d[book].items():
                r = case["stats"]
                if (
                    case["max_gap"] > 1.0e-5
                    or order_count[book, k] != r["tickets"]
                    or exit_count[book, k] != r["stops"]
                ):
                    raise ValueError("Evidence mismatch " + str((g, book, k)))
                nav = np.array([float(x[book + "_" + k]) for x in values])
                m = metrics(nav)
                if any(abs(m[n] - r[n]) > 1.0e-7 for n in ("cagr", "dd", "vol", "sharpe")):
                    raise ValueError("Regenerated NAV metrics differ")
                drawdown = 100 * (nav / np.maximum.accumulate(nav) - 1)
                # The lowest daily drawdown reached in each month. Retain the true maximum.
                lows = np.minimum.reduceat(drawdown, np.r_[1, np.array(end[:-1]) + 1])
                if abs(min(lows) - r["dd"]) > 1.0e-7:
                    raise ValueError("Lost daily trough")
                next5 = case["stops"].get("after5")
                entry = dict(
                    **display_stats(r),
                    low=np.round(lows, 2).tolist(),
                    yr={year: round(ret, 2) for year, ret in case["years"].items()},
                    ref=case["reference"],
                    forward=[next5["positive"], next5["n"], round(next5["mean"], 2)] if next5 else None,
                )
                info[book][k] = entry
                total_days += len(timing)
                fills += r["tickets"]
                base = d[book]["hold"]["stats"]
                all_cases.append(
                    {
                        "研究区间": label,
                        "持仓方式": BOOKS[book],
                        "规则编号": k,
                        "规则": INDEX[k].name,
                        "起点": r["start"],
                        "截止": r["end"],
                        "年化%": r["cagr"],
                        "最大回撤%": r["dd"],
                        "年化变化_百分点": r["cagr"] - base["cagr"],
                        "回撤收窄_百分点": r["dd"] - base["dd"],
                        "波动率%": r["vol"],
                        "平均股票仓位%": r["invested"],
                        "最差单日%": r["worst_day"],
                        "最差单月%": r["worst_month"],
                        "起跌日": r["peak"],
                        "谷底日": r["trough"],
                        "回本日": r["recovered"],
                        "回撤至少20%的日数": r["deep20"],
                        "成交笔数": r["tickets"],
                        "独立止损成交": r["stops"],
                        "受阻后成交": r["deferred"],
                        "同期同股正常调出": r["overlap"],
                        "降仓恢复次数": r["changes"],
                        "年单边换手倍数": r["turnover"],
                        "年化交易摩擦%": r["drag"],
                        "夏普": r["sharpe"],
                        "卡玛": r["calmar"],
                        "年化对数增量_百分点": case["paired"]["delta"],
                        "多重校正下限": case["paired"]["adj_lo"],
                        "多重校正上限": case["paired"]["adj_hi"],
                    }
                )
        evidence[g] = info
    table(PUB / "comparison.csv", all_cases)
    counts = dict(
        windows=len(evidence), runs=len(all_cases), values=total_days, parent=verified, fills=fills
    )
    return evidence, counts


def reductions():
    orig = [r for r in rows("main_events") if r["key"] == "half12" and r["book"] == "strict"]
    lines = []
    detail = []
    for r in orig:
        data = {
            label: r[k]
            for label, k in [
                ("股票", "code"),
                ("建仓日", "entry"),
                ("触发日", "signal"),
                ("收盘价", "signal_price"),
                ("收盘含息盈亏%", "trigger_ret"),
                ("连续下跌天数", "streak"),
                ("本轮连跌幅度%", "streak_loss"),
                ("成交日", "date"),
                ("延迟天数", "blocked"),
                ("卖出股数", "qty"),
                ("模拟卖价", "fill"),
                ("卖出佣金与税", "fee"),
                ("已卖出部分净盈亏%", "exit_ret"),
                ("5日后同股变化%", "after5"),
                ("20日后同股变化%", "after20"),
                ("下一次月调日", "next_date"),
                ("至下一月调同股变化%", "next_ret"),
                ("原本调出日", "normal_date"),
                ("至原本调出日同股变化%", "until_rank"),
            ]
        }
        lines.append(data)
        detail.append(
            [
                r["code"],
                r["signal"],
                float(r["trigger_ret"]),
                r["date"],
                float(r["exit_ret"]),
                float(r["after5"]),
                r["normal_date"],
                float(r["until_rank"]),
            ]
        )
    table(PUB / "reductions.csv", lines)
    return detail


def short_table(name, fields, where=lambda r: True):
    result = []
    for r in rows(name):
        if where(r):
            result.append({k: r[k] for k in fields.split()})
    return result


def live_data(evidence, counts):
    native = {k: read(RESULTS / ("native_" + k + ".json")) for k in CONTROLS}
    touch = read(RESULTS / "touch.json")
    for key, m in native.items():
        r = evidence["main"]["strict"][key] if key != "lowhalf12" else touch["main"]["stats"]
        if (
            m["evidence"]["source"] != digest(SOURCE)
            or m["days"] != touch["main"]["stats"]["days"]
            or (r["tickets"], r["stops"]) != (m["tickets"], m["sells"])
            or max(m["max_equity_error"], m["max_cash_error"]) >= 0.01
        ):
            raise ValueError("Missing native validation")
    counts["native"] = sum(x["tickets"] for x in native.values())
    rules = {k: [rule.name, rule.family] for k, rule in INDEX.items()}
    rules["lowhalf12"] = ["当天最低价触及亏 12% 次日减半", "追加检验"]
    for g, item in evidence.items():
        extra = read(RESULTS / (g + "_touch_summary.json"))
        if len(extra["lows"]) != len(item["months"]):
            raise ValueError("Missing monthly drawdowns")
        item["strict"]["lowhalf12"] = dict(
            **display_stats(extra["stats"]),
            ref="hold",
            low=[round(x, 2) for x in extra["lows"]],
            yr={y: round(v, 2) for y, v in extra["years"].items()},
            forward=extra["forward"],
        )
    counts["touch_appendix"] = len(evidence)
    detail = reductions()
    tests = read(RESULTS / "uncertainty.json")["main"]
    streaks = short_table("streaks", "group minimum cum_loss half cagr dd stops after5_n after5_gain")
    combos = short_table("combined", "group variant key cagr dd invested stops")
    combos += short_table("low_combined", "group variant key cagr dd invested stops")
    nearby = short_table("thresholds", "group book threshold half cagr dd stops")
    timing = read(RESULTS / "timing.json")
    for x in timing:
        if x["key"] == "half12" and x["mode"] == "low_next":
            assert all(abs(x[k] - touch[x["group"]]["stats"][k]) < 1.0e-7 for k in ("dd", "cagr"))
    tests["r36"]["lowhalf12"] = touch["main"]["rolling"]
    tests["b63"]["lowhalf12"] = touch["main"]["b63"]
    return dict(
        samples=evidence,
        counts=counts,
        names=rules,
        events=detail,
        paired=tests["b63"],
        timing=timing,
        rolling=tests["r36"],
        runs=streaks,
        combos=combos,
        nearby=nearby,
    )


def render():
    PUB.mkdir(exist_ok=True, parents=True)
    evidence, counts = collect()
    data = live_data(evidence, counts)
    raw = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).replace(
        "<", r"\u003c"
    )
    template = (HERE / "report.html").read_text("utf8")
    if template.count("__EVIDENCE__") != 1:
        raise ValueError("Report placeholder")
    (PUB / "report.html").write_text(template.replace("__EVIDENCE__", raw), encoding="utf8")
    for old, new in (
        ("streaks.csv", "streaks.csv"),
        ("combined.csv", "combinations.csv"),
        ("main_touch.csv", "touch.csv"),
    ):
        shutil.copyfile(RESULTS / old, PUB / new)
    shutil.copyfile(SOURCE, PUB / "strategy.py")
    shutil.copyfile(ROOT / "docs/WHITE_HORSE_RISK.md", PUB / "study.md")
    print("balanced", counts, flush=True)
    return counts


def package(counts):
    files = {
        name: PUB / name for name in FILES if name not in ("research.zip", "manifest.json", "strategy.py")
    }
    files["strategy.py"] = PUB / "strategy.py"
    for f in RESULTS.iterdir():
        if f.suffix in (".json", ".csv"):
            files["results/" + f.name] = f
    for f in [*HERE.glob("*.py"), HERE / "protocol.md", HERE / "report.html", TEST, SOURCE]:
        files[f.relative_to(ROOT).as_posix()] = f
    for f in ["__init__.py", "panel.py", "sim.py", "stats.py", "experiments.py", "extras.py"]:
        files["scripts/white_horse_long/" + f] = HERE.parent / "white_horse_long" / f
    sources = {
        f.name: digest(f)
        for f in BASE.glob("*_arrays.npz")
        if f.stem.split("_")[0] in ("early", "recent", "continuous")
    }
    sources.update({f.name: digest(f) for f in BASE.glob("*_extras.npz")})
    manifest = dict(
        summary=counts,
        input_snapshots=sources,
        hashes={name: digest(f) for name, f in sorted(files.items())},
    )
    save(PUB / "manifest.json", manifest)
    files["manifest.json"] = PUB / "manifest.json"
    archive = PUB / "research.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for name, f in sorted(files.items()):
            z.write(f, name)
    with zipfile.ZipFile(archive) as z:
        if z.testzip() or set(z.namelist()) != set(files):
            raise ValueError("Archive corrupt")
        for k, v in manifest["hashes"].items():
            if sha256(z.read(k)).hexdigest() != v:
                raise ValueError("Member differs " + k)
    print(len(files), "files", archive.stat().st_size, "bytes", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--install", action="store_true")
    args = parser.parse_args()
    counts = render()
    package(counts)
    if args.install:
        loc = ROOT / "frontend/dist-v2/assets" / LABEL
        loc.mkdir(parents=True, exist_ok=True)
        for name in FILES:
            shutil.copyfile(PUB / name, loc / name)
            if digest(PUB / name) != digest(loc / name):
                raise AssertionError(name)
        print(URL + "report.html")


if __name__ == "__main__":
    main()
