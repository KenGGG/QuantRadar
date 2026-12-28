"""Build the private, offline reader and its Chinese CSV evidence bundle."""

import hashlib
import json
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np
import pandas as pd
from audit_stats import trial
from common import BASE, OUT, QR, START, R, read_json, reference_file, sha
from jinja2 import Environment, FileSystemLoader, select_autoescape
from rules import CASES

SRC = Path(__file__).resolve().parent
DEST = OUT / "output"
DEST.mkdir(exist_ok=True)
PDFTITLE = "高息低估成长-回测与因子诊断.pdf"
CHART = {
    "reference": "补齐流水回放",
    "base": "独立重建",
    "parent_dual": "加归母门槛",
    "yield15": "缺额补至前15%",
    "dual_wide": "两项一起",
    "515180.SH": "红利ETF 515180",
    "510880.SH": "红利ETF 510880",
    "000300.SH": "沪深300价格",
    "510300.SH": "沪深300ETF",
}
FACTORS = {
    "dy": "三年股息率高",
    "q_revenue": "营收增速高",
    "q_growth": "合并净利增速高",
    "q_parent": "归母净利增速高",
    "q_roe": "扣非 ROE 高",
    "pe": "正市盈率低",
    "peg": "正 PEG 低",
    "cf_profit": "现金流／净利润高",
    "mom": "中期动量强",
    "mv": "市值小",
    "ttm_growth": "近四季利润增速高",
}
CNFIELDS = {
    "period": "区间",
    "case": "方案代号",
    "label": "方案",
    "annual": "年化收益",
    "cum": "累计收益",
    "cagr": "自然年复合收益",
    "dd": "最大回撤",
    "vol": "年化波动",
    "peak": "回撤峰值日",
    "low": "回撤谷底日",
    "recovery": "修复日",
    "avg_n": "平均持仓数",
    "ntrades": "成交笔数",
    "avg_cash": "平均现金占比",
    "turnover": "年化单边换手倍数",
    "dividends": "分红合计元",
    "commission": "佣金元",
    "tax": "印花税元",
    "slippage": "估计滑点元",
    "start": "起始日",
    "end": "截止日",
    "final": "期末权益元",
    "execution": "费税情景",
    "execution_delay": "月调仓延后交易日",
    "divtax": "现金股息个税估计元",
    "transfer": "过户费估计元",
    "d": "日期",
    "sym": "证券代码",
    "side": "方向",
    "qty": "数量",
    "px": "模拟成交价",
    "open": "开盘价",
    "stamp": "印花税元",
    "amt": "成交金额元",
    "cost": "原表费用元",
    "pnl": "原表盈亏元",
    "source": "数据来源",
    "reason": "调仓原因",
    "asof": "信息截止日",
    "rank": "排名",
    "report": "报告期",
    "publication": "公告日",
    "dy": "三年股息率百分数",
    "ann_yield": "年均股息率百分数",
    "pe": "市盈率TTM",
    "q_roe": "单季扣非ROE百分数",
    "q_revenue": "单季营收同比百分数",
    "q_growth": "单季净利同比百分数",
    "q_parent": "单季归母同比百分数",
    "peg": "PEG",
    "cf_profit": "经营现金流除以净利",
    "payout": "年均股息除以滚动归母利润",
    "bought": "当月买入",
    "rebuilt": "重建持有",
    "gate": "是否通过所有条件",
    "paid_rank_pct": "分红股中排名比例",
    "quality": "扣非利润除以归母",
    "mv": "市值亿元",
    "reference": "补齐回放",
    "base": "独立重建",
    "parent_dual": "加归母门槛",
    "yield15": "缺额补至前15%",
    "dual_wide": "两项一起",
    "000300.SH": "沪深300价格",
    "515180.SH": "红利ETF515180含息",
    "510880.SH": "红利ETF510880含息",
    "510300.SH": "沪深300ETF含息",
    "target": "回放持仓数",
    "overlap": "相同持仓数",
    "missing": "重建缺少",
    "extra": "重建多出",
    "net": "净损益元",
    "div": "现金分红元",
    "mean_weight": "平均权重",
    "peak_weight": "最高权重",
    "peak_date": "最高权重日",
    "peak_to_trough": "最大回撤期间贡献元",
    "sessions": "持有交易日",
    "industry": "行业",
}


def get(name):
    return pd.read_csv(R / (name + ".csv"))


def pct(n):
    return "—" if pd.isna(n) else f"{n * 100:.2f}%"


def pp(n):
    return "—" if pd.isna(n) else f"{n * 100:+.2f}"


def asjson(df):
    return json.loads(df.to_json(orient="records", double_precision=8, force_ascii=False))


def data():
    tests = get("experiments")
    assert set(tests.case) == set(CASES)
    # This narrative is specific to a fixed research run. Fail closed on refreshed data.
    checks = read_json(R / "checks.json")
    assert checks["dataset_key"].startswith("913ca9e6") and not checks["failed"]
    assert checks["unique_comparisons"] == 2 * len(CASES)
    assert sha(reference_file()) == checks["snapshot"]["original_sha256"]
    assert len(tests) == 150 and len(get("sensitivity")) == 888
    for name, expected in [
        ("base", "18.74%"),
        ("yield15", "19.85%"),
        ("parent_dual", "19.39%"),
        ("dual_wide", "19.97%"),
    ]:
        row = tests[(tests.period == "main") & (tests.case == name)].iloc[0]
        assert pct(row.annual) == expected

    paths = {}
    matrix = {}
    access = {}
    for period in ["main", "earlier"]:
        v = get("paths_" + period)
        z = {c: np.rint(v[c].values).astype(int).tolist() for c in CHART if c in v}
        for c in CASES:
            if c not in z:
                z[c] = np.rint(trial(period + "_" + c)["account"]["eq"].values).astype(int).tolist()
        paths[period] = {"days": list(v.d), "equity": z}
        ex = tests[tests.period.eq(period)]
        tab = ex.set_index("case")
        access[period] = tab.to_dict("index")
        pairs = get("paired_tests")
        part = pairs[pairs.period.eq(period)].set_index("case")
        more = get("sensitivity")
        sub = more[more.period.eq(period)]
        cols = ["case", "annual", "cum", "dd", "vol", "avg_cash", "avg_n", "turnover", "ntrades"]
        matrix[period] = {
            "fixed": asjson(
                ex[cols].merge(part[["lo", "hi", "delta"]], left_on="case", right_index=True)
            )
        }
        for k, lag in [
            ("personal", 0),
            ("personal20", 0),
            ("personal30", 0),
            ("fixed", 1),
            ("fixed", 3),
            ("fixed", 5),
        ]:
            m = sub[(sub.execution == k) & (sub.execution_delay == lag)][cols].copy()
            m["delta"] = m.annual - m.loc[m.case == "base", "annual"].iloc[0]
            matrix[period][k + str(lag)] = asjson(m)
    info = {"labels": CASES, "chart": CHART, "paths": paths, "matrix": matrix}
    years = get("by_year")
    style = get("factor_ic").query("sample=='high_div'").set_index(["period", "factor"])
    fr = get("fixed_roster").set_index("variant")
    allstats = get("performance").query("period=='main'").set_index("case").to_dict("index")
    steps = get("shapley").query("metric=='annual'").set_index("period").to_dict("index")
    ci = get("paired_tests").query("period=='main'").set_index("case").to_dict("index")
    return {
        "content": info,
        "years": years[years.period == "main"].to_dict("records"),
        "factor": style.to_dict("index"),
        "metrics": allstats,
        "shapley": steps,
        "ci": ci,
        "main": access["main"],
        "earlier": access["earlier"],
        "fx": fr.to_dict("index"),
        "pct": pct,
        "pp": pp,
        "ncases": len(CASES),
        "pdf": PDFTITLE,
        "labels": CASES,
    }


def build():
    env = Environment(loader=FileSystemLoader(SRC), autoescape=select_autoescape(["html"]))
    page = env.get_template("report.html").render(**data())
    (DEST / "report.html").write_text(page, encoding="utf8")
    print("Report", len(page))


def material():
    """Chinese exports, independent of the raw input file and its order identifiers."""
    out = {}

    def add(file, frame, columns=None):
        df = frame.copy()
        if columns:
            df = df[columns]
        labels = dict(CNFIELDS)
        if "side" in df:
            df["side"] = df.side.map({"BUY": "买入", "SALE": "卖出"}).fillna(df.side)
        if "reason" in df:
            df["reason"] = df.reason.replace({"monthly": "月度调仓", "crack": "近涨停后回落"})
        if "period" in df:
            df["period"] = df.period.replace({"main": "截图期", "earlier": "早期"})
        if "execution" in df:
            df["execution"] = df.execution.replace(
                {
                    "fixed": "固定费税",
                    "personal": "个人税费 单边0.10%",
                    "personal20": "个人税费 单边0.20%",
                    "personal30": "个人税费 单边0.30%",
                }
            )
        percent = {
            "annual",
            "cagr",
            "cum",
            "vol",
            "dd",
            "avg_cash",
            "mean_weight",
            "peak_weight",
            "paid_rank_pct",
        }
        if "收益" in file and "annual" not in df:
            percent.update(k for k in df if k not in ("d", "period"))
        for k in percent & set(df.columns):
            df[k] = df[k].map(lambda v: "" if pd.isna(v) else f"{100 * v:.4f}%")
        if "持仓对照" in file:
            labels["rebuilt"] = "重建持仓数"
        if "订单" in file:
            labels["cost"] = "佣金元"
        x = df.rename(columns=labels)
        assert not x.columns.duplicated().any()
        out["01_中文速查/" + file + ".csv"] = x.to_csv(
            index=False, float_format="%.12g", lineterminator="\r\n"
        ).encode("utf-8-sig")

    def names(x):
        return x.assign(label=x.case.map(CASES))

    primary = [
        "period",
        "case",
        "label",
        "annual",
        "cum",
        "cagr",
        "dd",
        "vol",
        "peak",
        "low",
        "recovery",
        "ntrades",
        "avg_n",
        "avg_cash",
        "turnover",
        "final",
        "dividends",
        "commission",
        "tax",
        "slippage",
    ]
    add("01_全部方案收益与风险", names(get("experiments")), primary)
    add(
        "02_成本和延迟",
        names(get("sensitivity")),
        primary[:3] + ["execution", "execution_delay"] + primary[3:] + ["divtax", "transfer"],
    )
    for n, v, k in [("03", "by_year", "分年收益"), ("04", "by_month", "分月收益")]:
        add(n + "_" + k, get(v), ["period", "d", *CHART])
    add("05_每日权益元", get("paths_main"), ["d", *CHART])
    add("06_补齐订单含来源", get("reconciled_orders"))
    add("07_持仓对照", get("position_match"))
    add("08_回放持仓因子", get("reference_factors"))
    add("09_个股贡献", get("stock_contribution"))
    add("10_行业贡献", get("industry_contribution"))
    df = pd.read_pickle(OUT / "panel.pkl")
    from rules import select_stocks

    panel = {d: h.assign(code=h.sym) for d, h in df[df.d >= START].groupby("d")}
    for i, (case, name) in enumerate(
        [
            ("base", "独立重建"),
            ("yield15", "补位"),
            ("parent_dual", "加归母"),
            ("dual_wide", "两项一起"),
        ]
    ):
        r = trial("main_" + case)
        add(str(11 + 2 * i) + "_" + name + "订单", r["orders"])
        chosen = []
        for h in panel.values():
            h = select_stocks(h, case).head(10).copy()
            h["rank"] = range(1, len(h) + 1)
            chosen.append(h)
        add(
            str(12 + 2 * i) + "_" + name + "调仓目标",
            pd.concat(chosen),
            [
                "d",
                "asof",
                "sym",
                "rank",
                "report",
                "publication",
                "dy",
                "ann_yield",
                "pe",
                "q_roe",
                "q_revenue",
                "q_growth",
                "q_parent",
                "peg",
                "cf_profit",
                "payout",
            ],
        )
    return out


def bundle():
    from verify import native_paths

    paths = native_paths()
    checks = read_json(R / "checks.json")
    assert (
        checks["checked_hashes"]
        and not checks["failed"]
        and checks["unique_comparisons"] == len(CASES) * 2
    )
    allfiles = material()
    allfiles["使用说明.md"] = (SRC / "README.md").read_bytes()
    for path in sorted(R.iterdir()):
        if path.suffix in (".csv", ".json"):
            allfiles["02_研究明细/" + path.name] = path.read_bytes()
    for (p, key), runs in sorted(paths.items()):
        root = runs[0]
        prefix = "03_引擎证据/" + p + "/" + key + "/"
        # Native full daily runs and executed source for the key figures.
        if key in ("base", "yield15", "parent_dual", "dual_wide", "replay"):
            for name in [
                "trades.csv",
                "daily_records.csv",
                "daily_positions.csv",
                "dividend_split_events.csv",
                "strategy.py",
                "selection_audit.json",
                "issuer_events.json",
            ]:
                if (root / name).is_file():
                    allfiles[prefix + name] = (root / name).read_bytes()
            meta = read_json(root / "case.json")
            meta["engine"] = {
                k: v
                for k, v in meta["engine"].items()
                if k
                in (
                    "adapter_fingerprint",
                    "native_config_fingerprint",
                    "source_fingerprint",
                    "engine_sha256",
                    "bullettrade_version",
                    "event_adapter",
                )
            }
            allfiles[prefix + "case.json"] = json.dumps(meta, ensure_ascii=False, indent=2).encode(
                "utf8"
            )
    for path in sorted(SRC.iterdir()):
        if path.suffix in (".py", ".md", ".html"):
            allfiles["04_复核代码/scripts/dividend_growth/" + path.name] = path.read_bytes()
    test = BASE / "tests/v2/test_dividend_growth.py"
    allfiles["04_复核代码/tests/v2/" + test.name] = test.read_bytes()
    allfiles["05_报告/report.html"] = (DEST / "report.html").read_bytes()
    allfiles["05_报告/pdf/" + PDFTITLE] = (DEST / "pdf" / PDFTITLE).read_bytes()
    # The standalone copy in the archive is for offline reading. Link to the exported comparison table.
    allfiles["05_报告/report.html"] = allfiles["05_报告/report.html"].replace(
        b'href="research.zip" download',
        'href="../01_中文速查/01_全部方案收益与风险.csv" download'.encode(),
    )
    allfiles["05_报告/report.html"] = allfiles["05_报告/report.html"].replace(
        "下载复核数据与代码".encode(), "打开全部方案 CSV".encode()
    )
    sums = {k: hashlib.sha256(v).hexdigest() for k, v in allfiles.items()}
    cm = {
        "checksums": sums,
        "dataset_key": checks["dataset_key"],
        "original_csv_sha256": sha(reference_file()),
    }
    allfiles["SHA256.json"] = json.dumps(cm, ensure_ascii=False, indent=2).encode("utf8")
    path = DEST / "research.zip"
    with ZipFile(path, "w", compression=ZIP_DEFLATED, compresslevel=6) as z:
        for n, v in allfiles.items():
            z.writestr(n, v)
    with ZipFile(path) as z:
        assert z.testzip() is None
        md = json.loads(z.read("SHA256.json"))
        for k, v in md["checksums"].items():
            assert hashlib.sha256(z.read(k)).hexdigest() == v
        for k in z.namelist():
            if k.endswith((".json", ".csv", ".md", ".html", ".py")):
                blob = z.read(k)
                assert str(Path.home()).encode() not in blob and str(QR).encode() not in blob, k
    print("Verified", len(allfiles), "files, zip", path.stat().st_size)


if __name__ == "__main__":
    if "--bundle" in sys.argv:
        bundle()
    else:
        build()
