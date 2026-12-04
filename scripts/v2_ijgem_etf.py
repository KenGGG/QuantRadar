"""Walk-forward ETF selection experiment for Huang (2024), IJGEM 3(3), 301–308."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import LinearSVC

from v2_riskparity_momentum import ROOT, OpeningAccount, audit_orders, load_market, metrics
from quantradar2.data_health import qmt_roots
from quantradar2.qmt_files import PARSER_REVISION, read_file


# Top ten eligible equity/cross-border ETFs on each exchange, by 2017 value traded.
# Amounts in CNY millions. SSE Fact Book 2018, PDF pp.146–153 (trading value);
# SZSE December 2017 ETF trading summary, January–December column (10,000 CNY).
UNIVERSE = [
    ("510900.SH", "H股ETF", 238120.54), ("510050.SH", "上证50ETF", 201572.10),
    ("510300.SH", "沪深300ETF华泰柏瑞", 103122.60), ("510500.SH", "中证500ETF南方", 41801.83),
    ("510810.SH", "上海国企ETF", 7342.02), ("510180.SH", "上证180ETF", 7031.12),
    ("512880.SH", "证券ETF国泰", 6132.89), ("512660.SH", "军工ETF国泰", 4526.69),
    ("513050.SH", "中概互联网ETF", 4222.22), ("510880.SH", "红利ETF", 3828.33),
    ("159920.SZ", "恒生ETF", 55992.7610), ("159915.SZ", "创业板ETF易方达", 52631.1644),
    ("159902.SZ", "中小板ETF（现中小100）", 9568.9030), ("159919.SZ", "沪深300ETF嘉实", 9386.0027),
    ("159901.SZ", "深证100ETF", 7072.1212), ("159952.SZ", "创业板ETF广发", 1719.6819),
    ("159949.SZ", "创业板50ETF", 1719.5792), ("159905.SZ", "深红利ETF", 1284.1319),
    ("159938.SZ", "医药卫生ETF广发", 719.3592), ("159948.SZ", "创业板ETF南方", 474.4222),
]
SOURCES = {
    "paper": "https://doi.org/10.62051/ijgem.v3n3.34",
    "sse": "https://www.sse.com.cn/aboutus/publication/yearly/documents/c/10061076/files/effd56e72ceb4e899dca64c00fb5cfe0.pdf#page=146",
    "szse": "https://www.szse.cn/English/siteMarketData/publication/monthly/MonthlyReportDoc/P020181124407870932257.html",
}
MOMENTUM = ["return20", "ema_gap20", "rsi14"]
FEATURES = [*MOMENTUM, "volatility20", "volume5_over20"]
BASE = pd.Timestamp("2018-12-28")
PAPER_END = pd.Timestamp("2023-12-29")
PUBLICATION = pd.Timestamp("2024-07-28")
INITIAL_CASH = 1_000_000
TRAIN_MONTHS = 36
SEED = 42


def qualify_volume(market, pool, out):
    # Exchange totals and QMT continuous-market totals can differ. Check the
    # scale for each exchange and retain the individual discrepancies.
    official = pool.set_index("symbol").turnover_2017_cny_million
    value = market["amount"].loc["2017"].sum() * 100 / 1e6
    check = pd.DataFrame({"exchange_cny_million": official, "qmt_cny_million": value})
    check["relative_error"] = value / official - 1
    check.to_csv(out / "turnover-check.csv", index_label="symbol")
    typical = check.relative_error.abs().groupby(check.index.str[-2:]).median()
    if (typical > .001).any():
        raise ValueError("QMT ETF turnover scale differs from exchange turnover")

    # Daily implied VWAP must fit inside the quoted bar to one ETF price tick.
    # Leave ambiguous volume missing for training and participation matching.
    implied = market["amount"] / market["volume"]
    invalid = market["volume"].notna() & ~(
        implied.ge(market["low"] - .001) & implied.le(market["high"] + .001)
    )
    data = {k: market[k].where(invalid).stack() for k in ("low", "high", "amount", "volume")}
    excluded = pd.DataFrame(data)
    excluded.to_csv(out / "unverified-volume.csv", index_label=["date", "symbol"])
    market["volume"] = market["volume"].mask(invalid)
    return dict(excluded_symbol_days=len(excluded), max_relative_2017_error=check.relative_error.abs().max(),
                median_absolute_2017_error_by_exchange=typical.to_dict())


def features(market, month_ends):
    price, volume = market["signal"], market["volume"]
    change = price.diff()
    up = change.clip(lower=0).rolling(14).sum()
    moves = change.abs().rolling(14).sum()
    one_day = price.pct_change(fill_method=None)
    values = {
        "return20": price.pct_change(20, fill_method=None),
        "ema_gap20": price / price.ewm(span=20, adjust=False, min_periods=20).mean() - 1,
        "rsi14": (100 * up / moves).where(moves != 0, 50),
        "volatility20": one_day.rolling(20).std(),
        "volume5_over20": volume.rolling(5).mean() / volume.rolling(20).mean(),
    }
    frame = pd.concat({key: data.loc[month_ends].stack() for key, data in values.items()}, axis=1)
    frame.index.names = ["signal", "symbol"]
    return frame.replace([np.inf, -np.inf], np.nan).dropna()


def monthly_panel(market):
    calendar = market["open"].index
    months = calendar.to_period("M")
    boundary = months[:-1] != months[1:]
    month_ends, first_opens = calendar[:-1][boundary], calendar[1:][boundary]
    frame = features(market, month_ends)
    # No label or future opening price is used to filter prediction candidates.
    adjustment = market["signal"] / market["close"]
    opens = (market["open"] * adjustment).loc[first_opens]
    forward = opens.shift(-1) / opens - 1
    forward.index = month_ends
    forward.index.name, forward.columns.name = "signal", "symbol"
    frame["forward_return"] = forward.stack().reindex(frame.index)
    entries = pd.Series(first_opens, index=month_ends)
    frame["exit_open"] = frame.index.get_level_values("signal").map(entries.shift(-1))
    return frame, entries


def rank_month(frame, day):
    history = frame.loc[frame.exit_open.le(day)].dropna(subset=["forward_return"])
    cohorts = history.index.unique("signal")[-TRAIN_MONTHS:]
    history = history.loc[history.index.isin(cohorts, level="signal")]
    if len(cohorts) != TRAIN_MONTHS:
        raise ValueError(f"Insufficient settled training history on {day}")
    current = frame.xs(day, level="signal")[FEATURES].sort_index()
    if len(current) < 10:
        raise ValueError(f"Insufficient eligible ETFs on {day}")
    target = history.forward_return.gt(0)
    models = {
        "logistic": make_pipeline(StandardScaler(), LogisticRegression(C=1, max_iter=1000)),
        "svm": make_pipeline(StandardScaler(), LinearSVC(C=1, dual=False, max_iter=10000, random_state=SEED)),
        "forest": RandomForestClassifier(n_estimators=100, max_depth=4, min_samples_leaf=10,
                                         max_features="sqrt", random_state=SEED, n_jobs=1),
    }
    scores = pd.DataFrame(index=current.index)
    for name, model in models.items():
        model.fit(history[FEATURES], target)
        scores[name] = (model.decision_function(current) if name == "svm"
                        else model.predict_proba(current)[:, 1])
    # Sum integer/half-integer ranks before dividing so mathematical ties
    # remain exact. The stable portfolio sort then breaks ties by symbol.
    ml_ranks = scores[["logistic", "svm", "forest"]].rank().sum(axis=1)
    trend_ranks = current[MOMENTUM].rank().sum(axis=1)
    scores["ml"] = ml_ranks / (3 * len(current))
    scores["momentum"] = trend_ranks / (3 * len(current))
    scores["combined"] = (ml_ranks + trend_ranks) / (6 * len(current))
    audit = dict(signal=day, first_train_signal=cohorts[0], last_train_signal=cohorts[-1],
                 last_observed_label=history.exit_open.max(), months=len(cohorts),
                 rows=len(history), eligible=len(current))
    return scores.join(current), audit


def simulate(market, events, weights, fee, *, participation=False):
    # The month's target is fixed at the preceding close. A participation order
    # consumes volume as it trades; final daily volume bounds fills, not signals.
    if participation:
        market = {**market, "open": market["amount"] / market["volume"]}
    account = OpeningAccount(market, events, SimpleNamespace(init_cash=INITIAL_CASH, transaction_cost=fee),
                             capacity_fraction=.01 if participation else None)
    if participation:
        same_day_cap = np.floor(market["volume"].fillna(0) * .01) * 100
        account.capacity = account.capacity.clip(upper=same_day_cap)
    calendar = market["close"].loc[BASE:].index
    nav = {}
    for day in calendar:
        nav[day] = account.day(day) / INITIAL_CASH
        if day in weights:
            account.queue(day, weights[day])
    nav = pd.Series(nav)
    audit = audit_orders(account, market, events, nav, INITIAL_CASH)
    trades = pd.DataFrame(account.orders)
    if participation:
        filled = trades.loc[trades.status.eq("filled")]
        at = pd.MultiIndex.from_frame(filled[["date", "symbol"]])
        lo = market["low"].stack().reindex(at).to_numpy()
        hi = market["high"].stack().reindex(at).to_numpy()
        price = filled.price.to_numpy()
        if not ((price >= lo - .001) & (price <= hi + .001)).all():
            raise ValueError("Implied ETF execution VWAP outside reported daily range")
        if audit["largest_share_of_daily_volume"] > .01 + 1e-12:
            raise ValueError("Realized participation limit exceeded")
    return nav, trades, audit


def plot_nav(nav, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import PercentFormatter

    plt.rcParams.update({"font.sans-serif": ["Microsoft YaHei", "SimHei", "DejaVu Sans"],
                         "axes.unicode_minus": False})
    fig, (top, below) = plt.subplots(2, 1, figsize=(10.4, 6.0), sharex=True,
                                     height_ratios=[3, 1.05], layout="constrained")
    curves = [("combined_volume", "组合", "#006658", 1.9), ("momentum_volume", "纯动量", "#be702d", 1),
              ("ml_volume", "纯机器学习", "#6273a5", 1), ("equal_volume", "同池等权", "#796679", 1),
              ("csi300", "沪深300价格指数", "#65717c", 1)]
    for column, label, color, width in curves:
        top.plot(nav.index, nav[column], color=color, lw=width, label=label, zorder=4 if column == "combined_volume" else 2)
    top.legend(ncol=5, loc="upper left", frameon=False, fontsize=9)
    top.set_title("20 只 ETF 月度选基  |  次日成交量约束、单边成本 0.10%", loc="left", fontsize=15)
    top.set_ylabel("净值（起点为 1）")
    dd = nav.combined_volume / nav.combined_volume.cummax() - 1
    below.fill_between(nav.index, dd, 0, color="#317f73", alpha=.8)
    below.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    below.set_ylabel("组合回撤")
    for ax in (top, below):
        ax.grid(axis="y", alpha=.22)
        ax.spines[["top", "right"]].set_visible(False)
        for date in (PAPER_END, PUBLICATION):
            if date <= nav.index[-1]:
                ax.axvline(date, ls="--", lw=.8, color="#69747a")
    for date, label, align in ((PAPER_END, "原样本结束", "right"), (PUBLICATION, "论文发表", "left")):
        if date <= nav.index[-1]:
            below.text(date, .05, label, transform=below.get_xaxis_transform(), ha=align, fontsize=9)
    fig.savefig(out / "nav.png", dpi=155)
    plt.close(fig)


def write_report(out, summary, receipt, targets, pool):
    names = {"momentum_volume": "纯动量", "ml_volume": "纯机器学习", "combined_volume": "组合",
             "equal_volume": "同池等权", "csi300": "沪深300价格指数"}
    lines = [
        "# ETF 动量与机器学习月度选基",
        "",
        "Huang（2024）研究了 2019—2023 年 200 只股票与跨境 ETF。表 2 报告的组合年化收益为 19.3%、最大回撤为 8.2%、夏普比率为 1.6。原文未给出完整代码池、预测标签、窗口、评分权重、持仓只数、成交成本和逐期持仓。以下是本地代理实验。",
        "",
        "## 收益与风险",
        "",
        "账户以 100 万元起步。下表按次日全天成交均价模拟，每笔单边成本 0.10%，单只成交不超过前 20 日均量与成交日总量两者各自的 1%。日内分批成交和冲击是模拟假设。指数按价格指数收盘点位计算。最大回撤取每日收盘净值，展示损失幅度。年化为自然年复合收益，夏普采用日收益、252 日及零无风险利率。",
    ]
    indexed = summary.set_index(["window", "strategy"])
    for window, title in (("paper", "论文区间"), ("after_publication", "发表后回溯")):
        if window not in indexed.index.get_level_values("window"):
            continue
        rows = indexed.loc[window]
        lines.extend(["", f"### {title}（基期收盘 {rows.iloc[0].start} 至 {rows.iloc[0].end}）", "",
                      "| 组合 | 累计收益 | 年化收益 | 最大回撤 | 夏普 |",
                      "| --- | ---: | ---: | ---: | ---: |"])
        for case, name in names.items():
            r = rows.loc[case]
            lines.append(f"| {name} | {r.total:+.2%} | {r.cagr:+.2%} | {-r.max_drawdown:.2%} | {r.sharpe:.2f} |")
    open_case = indexed.loc[("paper", "combined")]
    observed = receipt["csi300"]
    example = targets[(targets.strategy == "combined") & (targets.signal == "2023-10-31")]
    names_by_symbol = pool.set_index("symbol").name
    picks = "、".join(f"{names_by_symbol[s]}（{s}）" for s in example.symbol)
    quality = receipt["volume_audit"]
    lines.extend([
        "", f"按次日开盘全额成交、单边成本 0.05% 模拟，原区间组合年化为 {open_case.cagr:+.2%}，回撤为 {-open_case.max_drawdown:.2%}。部分模拟订单的份额超过该 ETF 当天记录的全部成交量。",
        "", f"沪深300从 {observed['start_close']:.2f} 点升至 {observed['end_close']:.2f} 点。区间最大回撤发生在 {observed['peak']} 至 {observed['trough']}。表 2 给基准的年化为 12.5%、回撤为 11.2%。",
        "", "## 如何生成每月指令", "",
        "1. 固定使用 2017 年沪深交易所统计中两市成交额各前十只股票及跨境 ETF。现金、债券和黄金类未入池。每个信号日仅使用价量特征完整的基金，同池等权也使用当天相同名单。",
        "2. 月末收盘后，按复权价格计算 20 日收益、收盘价相对 20 日 EMA 的偏离、14 日 RSI。每项按当月 ETF 排名，三个百分位等权形成动量分。",
        "3. 用最近 36 个已有完整收益标签的月份训练逻辑回归、线性支持向量机与随机森林。模型还读取 20 日波动率、5 日与 20 日均量之比。标签是下月首日开盘至再下月首日开盘的复权收益是否为正。逻辑回归和 SVM 的标准化只用训练样本，三模型各自的横截面排名等权。",
        "4. 动量与模型各占一半，选总分前五只，各以 20% 为目标，平分按代码排序。排名落后的持仓卖出。规则保持权益仓位，没有绝对趋势门槛、止损或单指数集中度上限。",
        "5. 次日按照上一收盘价和已知除权换算成整手委托，先卖后买，现金约束限制买入，未成交余量留到下次调仓重算。分红于除息日入账并计入账户。成交量约束仅用于撮合，实际当日成交量不进入前一日信号。",
        "", f"2023-10-31 收盘选出{picks}，目标各 20%，调仓日在 2023-11-01。",
        "", "## 数据与实盘使用", "",
        f"行情为本机国信大 QMT 未复权日线及公司行为。模型没有使用与公布时间逐日对应的基金净值。全期（含预热）有 {quality['excluded_symbol_days']} 个 ETF 日的成交额除以成交量与高低价不符，量特征和成交量约束撮合均视为缺失。2017 年各 ETF 成交额与交易所统计最大相差 {quality['max_relative_2017_error']:.2%}，代码池始终按交易所金额选取。",
        "",
        "实盘观察可保留月末排名，同时记录同一指数合计权重、实际买卖价差、成交份额与跨境折溢价，再与同池等权的净收益比较。20 只高成交额老基金只代表这个固定样本。成本率、盘中成交和分红到账时间都会影响实盘偏差。",
        "", "## 数据文件", "",
        "nav.png 和 nav.csv 给出净值与回撤图和每日净值。metrics.csv 列出原文区间、原样本之后、论文发表之后与全程指标。带 _volume 的账户使用全天成交量约束，其他 ETF 账户使用开盘成交。combined_n3 和 combined_n10 仅改变选取只数。csi300 是沪深300价格指数。",
        "",
        "scores.csv 记录全部候选的指标及三个模型输出，targets.csv 记录目标权重，orders.csv 记录模拟成交，training.csv 给出每次拟合的数据截止日。audit.json 记录账户回放、源数据标识和日期校验，coverage.csv 与其他核对表提供行情覆盖和成交量证据。",
        "", "运行入口为仓库根目录下的 `.venv-v2/Scripts/python.exe scripts/v2_ijgem_etf.py`。",
        "", f"[论文]({SOURCES['paper']}) · [上海证券交易所统计年鉴]({SOURCES['sse']}) · [深圳证券交易所 ETF 成交表]({SOURCES['szse']})",
    ])
    (out / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run(out, asof):
    out.mkdir(parents=True, exist_ok=True)
    pool = pd.DataFrame(UNIVERSE, columns=["symbol", "name", "turnover_2017_cny_million"])
    pool.to_csv(out / "universe.csv", index=False)
    market, events = load_market(pool.symbol.tolist(), out, asof, start="2014-01-01",
                                 extra_fields=("amount", "low", "high"))
    volume_audit = qualify_volume(market, pool, out)
    index_path = qmt_roots()[0] / "SH/86400/000300.DAT"
    index_digest = hashlib.sha256(index_path.read_bytes()).hexdigest()
    index = pd.DataFrame(read_file(index_path)).set_index("date").close
    if hashlib.sha256(index_path.read_bytes()).hexdigest() != index_digest:
        raise ValueError("CSI 300 file changed during capture")
    index.index = pd.to_datetime(index.index)
    calendar = market["open"].index
    if calendar.empty or not calendar.equals(index.loc[calendar[0]:asof].index):
        raise ValueError("ETF calendar or common data end differs from the CSI 300 calendar")
    if BASE not in calendar or calendar[-1] < PAPER_END:
        raise ValueError("The full original window must be present")
    frame, entries = monthly_panel(market)
    signals, fits = {}, []
    for day in entries.index[entries.index >= BASE]:
        signals[day], audit = rank_month(frame, day)
        fits.append(audit)
    scores = pd.concat(signals, names=["signal", "symbol"])
    scores.to_csv(out / "scores.csv")
    pd.DataFrame(fits).to_csv(out / "training.csv", index=False)

    # Recalculate a historical signal after physically removing later prices.
    check_day = pd.Timestamp("2023-10-31")
    truncated = {k: v.loc[:entries.at[check_day]] for k, v in market.items()}
    prefix, _ = monthly_panel(truncated)
    # The first session of the new month identifies the calendar boundary.
    # Labels that were still unsettled at the signal close are unavailable.
    prefix.loc[prefix.exit_open.gt(check_day), "forward_return"] = np.nan
    repeated, repeated_fit = rank_month(prefix, check_day)
    pd.testing.assert_frame_equal(signals[check_day], repeated)
    if repeated_fit != next(row for row in fits if row["signal"] == check_day):
        raise ValueError("Training history changed under truncation")

    standard = [("momentum", "momentum", 5), ("ml", "ml", 5), ("combined", "combined", 5),
                ("equal", None, len(pool))]
    cases = [(name, score, n, .0005, False) for name, score, n in standard]
    cases.extend((name + "_volume", score, n, .001, True) for name, score, n in standard)
    cases.extend([("combined_n3", "combined", 3, .0005, False),
                  ("combined_n10", "combined", 10, .0005, False)])
    navs, orders, targets, audits = {}, [], [], {}
    for case, score, count, fee, participation in cases:
        weights = {}
        for day, values in signals.items():
            ranked = values.sort_values(score, ascending=False, kind="stable") if score else values
            selected = list(ranked.index[:count])
            weights[day] = dict.fromkeys(selected, 1 / len(selected))
            targets.extend(dict(strategy=case, signal=day, next_open=entries.at[day],
                                symbol=s, weight=w) for s, w in weights[day].items())
        navs[case], trades, audits[case] = simulate(market, events, weights, fee, participation=participation)
        orders.append(trades.assign(strategy=case))
    nav = pd.DataFrame(navs)
    nav["csi300"] = index.loc[nav.index] / index.at[BASE]
    nav.to_csv(out / "nav.csv", index_label="date")
    pd.concat(orders, ignore_index=True).to_csv(out / "orders.csv", index=False)
    targets = pd.DataFrame(targets)
    targets.to_csv(out / "targets.csv", index=False)
    plot_nav(nav, out)
    windows = {"paper": (BASE, PAPER_END), "all": (BASE, nav.index[-1])}
    if nav.index[-1] > PAPER_END:
        windows["after_sample"] = (PAPER_END, nav.index[-1])
    if nav.index[-1] > PUBLICATION:
        windows["after_publication"] = (nav.index[nav.index < PUBLICATION][-1], nav.index[-1])
    summary = []
    for window, (start, end) in windows.items():
        for case in nav:
            summary.append(dict(window=window, strategy=case, **metrics(nav.loc[start:end, case])))
    summary = pd.DataFrame(summary)
    summary.to_csv(out / "metrics.csv", index=False)
    index_window = index.loc[BASE:PAPER_END]
    dd = index_window / index_window.cummax() - 1
    receipt = dict(sources=SOURCES, qmt_parser=PARSER_REVISION, sklearn=sklearn.__version__,
                   initial_cash=INITIAL_CASH, seed=SEED, train_months=TRAIN_MONTHS,
                   first_signal=str(min(signals).date()), last_signal=str(max(signals).date()),
                   asof=str(nav.index[-1].date()), monthly_signals=len(signals),
                   prefix_match=str(check_day.date()), accounts=audits,
                   volume_audit=volume_audit,
                   csi300=dict(sha256=index_digest, start_close=index_window.iloc[0],
                               end_close=index_window.iloc[-1], peak=str(index_window.loc[:dd.idxmin()].idxmax().date()),
                               trough=str(dd.idxmin().date())))
    (out / "audit.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2,
                                              allow_nan=False), encoding="utf-8")
    write_report(out, summary, receipt, targets, pool)
    files = ("REPORT.md", "audit.json", "corporate-actions.json", "coverage.csv", "metrics.csv",
             "nav.csv", "nav.png", "orders.csv", "scores.csv", "targets.csv", "training.csv",
             "turnover-check.csv", "universe.csv", "unverified-volume.csv")
    with ZipFile(out / "evidence.zip", "w", compression=ZIP_DEFLATED) as archive:
        for name in files:
            archive.write(out / name, arcname=name)
    print(summary.query("window in ['paper', 'after_publication']")
          [["window", "strategy", "total", "cagr", "max_drawdown", "sharpe"]].to_string(index=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "var/ijgem-etf")
    parser.add_argument("--asof", default="2026-12-03")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="ijgem-run-", dir=args.out.parent) as staging:
        stage = Path(staging)
        run(stage, args.asof)
        # Keep previously verified results available throughout computation.
        # The self-contained archive is the last, atomic publication step.
        for artifact in sorted(stage.iterdir(), key=lambda p: p.name == "evidence.zip"):
            artifact.replace(args.out / artifact.name)
