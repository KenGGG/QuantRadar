"""Replay Derick Hu's weekly LogBias ETF rotation on QuantRadar's BigQMT files."""
from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import replace
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import types

import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")
from v2_riskparity_momentum import OpeningAccount, ROOT, audit_orders
from quantradar2.data_health import qmt_roots
from quantradar2.dynamic_prepared import _events
from quantradar2.qmt_files import PARSER_REVISION, read_file

COMMIT = "a8ea35603927d76f64c713d81928397f77a15305"
AUDIT_COMMIT = "32bfb6acddd4e25b5203a952dee3d5a35b72fbd7"
UPSTREAM = "https://github.com/Maisie1019/Strategy_A-Share-ETF-Rotation-Strategy"
OUT = ROOT / "var/quantradar2/research/logbias-weekly"
START = pd.Timestamp("2020-01-02")
AUDIT_END = pd.Timestamp("2026-04-20")
RELEASE_BASE = pd.Timestamp("2026-04-30")  # Last close before the May 2 merge.
BENCH = "510300.SH"
ALIASES = {"512200.SZ": "512200.SH"}


def upstream(repo):
    revision = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    if revision != COMMIT:
        raise ValueError(f"Expected upstream revision {COMMIT}, found {revision}")
    subprocess.run(["git", "-C", str(repo), "diff", "--exit-code", "HEAD", "--", "src/*.py", "results"], check=True)
    # The data-loader imports these clients even for its pure frame transformations.
    # No network loader or notification entry point is used by this replay.
    for name in ("akshare", "tushare"):
        sys.modules.setdefault(name, types.ModuleType(name))
    sys.path.insert(0, str(repo))
    from src import pipeline
    from src.data_loader import repair_price_series_with_pct_chg
    p = pd.read_csv(repo / "results/best_parameters.csv", dtype=str).set_index("parameter").value.to_dict()
    for key, value in p.items():
        if value in ("False", "True"):
            p[key] = value == "True"
        elif key not in ("exposure_map_version", "defensive_mode"):
            p[key] = float(value)
    return pipeline, repair_price_series_with_pct_chg, p


def capture(symbols, end, out, snapshot=None):
    root = snapshot if snapshot else qmt_roots()[0]
    physical = [ALIASES.get(s, s) for s in symbols]
    if snapshot:
        (out / "corporate-actions.json").write_bytes((snapshot / "corporate-actions.json").read_bytes())
    else:
        _events(physical, root.parent, out)
    snapshot = json.loads((out / "corporate-actions.json").read_text(encoding="utf-8"))
    events = {r["symbol"]: r["events"] for r in snapshot["rows"]}
    if set(events) != set(physical) or snapshot["qmt_parser_revision"] != PARSER_REVISION:
        raise ValueError("Incomplete corporate action snapshot")
    frames, actions, coverage = {}, defaultdict(list), []
    for s, actual in zip(symbols, physical):
        code, exchange = actual.split(".")
        path = root / exchange / "86400" / (code + ".DAT")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        f = pd.DataFrame(read_file(path))
        if digest != hashlib.sha256(path.read_bytes()).hexdigest():
            raise ValueError(f"Daily file changed during capture: {path}")
        f = f.set_index(pd.to_datetime(f.pop("date"))).sort_index().loc[:end].copy()
        f = f.loc[(f.volume > 0) & (f.open > 0) & (f.close > 0), ["open", "high", "low", "close", "volume"]]
        factor = pd.Series(1.0, index=f.index)
        for e in events[actual]:
            day = pd.Timestamp(e["date"])
            if not f.index[0] < day <= f.index[-1]:
                continue
            if e["allot_num"] or e["gugai"]:
                raise ValueError(f"Unrecognized ETF action: {actual} {day}")
            cash = round(e["interest"], 7)
            shares = round(1 + e["stock_bonus"] + e["stock_gift"], 7)
            i = f.index.searchsorted(day)
            previous = f.close.iloc[i - 1]
            factor.iloc[i] *= shares * previous / (previous - cash)
            actions[day].append((s, cash, shares))
        f["factor"] = factor.cumprod()
        frames[s] = f
        coverage.append(dict(symbol=s, exchange_code=actual, first=f.index[0], last=f.index[-1],
                             rows=len(f), file_sha256=digest))
    end = min(f.index[-1] for f in frames.values())
    pd.DataFrame(coverage).to_csv(out / "coverage.csv", index=False)
    return {s: f.loc[:end] for s, f in frames.items()}, actions


def price_frames(frames, end, repair=None):
    """Apply either the upstream vendor repair policy or causal ex-date adjustments."""
    result = {}
    for s, raw in frames.items():
        f = raw.loc[:end].copy()
        if f.empty:
            continue
        if repair:
            # The original provider's percentage-change field was not archived.
            f["pct_chg"] = (f.close * f.factor).pct_change() * 100
            f = repair(f.reset_index(), s).set_index("date")
        else:
            columns = ["open", "high", "low", "close"]
            f[columns] = f[columns].mul(f.factor, axis=0)
        result[s] = f.assign(symbol=s, is_trading=True).reset_index()
    return result


def make_panel(pipeline, prices, p, start, end):
    cfg = pipeline.build_backtest_config(p)
    cfg.use_trading_calendar = False  # Closed historical sessions use adjacent bar dates.
    bounded = {s: f.loc[f.date.between(start, end)].copy() for s, f in prices.items()}
    benchmark = bounded.pop(BENCH)
    aligned = pipeline.align_market_data({s: f for s, f in bounded.items() if not f.empty})
    shifts = {name + "_shifts": {cat: p[cat + "_" + name + "_shift"] for cat in pipeline.OPTIMIZED_CATEGORIES}
              for name in ("entry", "soft", "stop")}
    panel = pipeline.prepare_panel_rsi_only(aligned, benchmark, cfg, p["rsi_entry"], p["rsi_exit"], **shifts)
    return cfg, panel, benchmark


def source_run(pipeline, panel, benchmark, cfg):
    equity, trades, metrics, _, _ = pipeline.RSIRotationBacktester(cfg).run(panel, benchmark_df=benchmark)
    return equity.set_index("date"), trades, metrics


class PaperAccount(OpeningAccount):
    """Fix order quantities from the signal close, then match once on the next open."""

    def __init__(self, market, actions, cfg):
        account_params = types.SimpleNamespace(init_cash=cfg.initial_capital, transaction_cost=cfg.fee_rate)
        super().__init__(market, actions, account_params, capacity_fraction=0.01)
        self.slippage = cfg.slippage_rate
        self.one_price = market["high"].eq(market["low"])
        self.risks = {}
        self.triggers = {}

    def fill(self, signal, day, weights):
        reference = self.close.loc[signal].copy()
        for symbol, dividend, multiplier in self.events.get(day, []):
            reference[symbol] = (reference[symbol] - dividend) / multiplier
        equity = self.cash + sum(q * reference[s] for s, q in self.positions.items())
        quantities = {}
        if self.risks:
            for s, (ratio, _) in self.risks.items():
                held = self.positions[s]
                quantities[s] = -held if ratio == 1 else -100 * math.floor(held * ratio / 100)
        else:
            for s in dict.fromkeys([*weights, *self.positions]):
                held = self.positions.get(s, 0)
                w = weights.get(s, 0)
                if w == 0:
                    quantities[s] = -held
                else:
                    lots = math.floor(equity * w / (100 * reference[s]))
                    quantities[s] = 100 * math.trunc((100 * lots - held) / 100)
        for s, requested in sorted(quantities.items(), key=lambda pair: pair[1] > 0):
            if not requested:
                continue
            px = self.open.at[day, s]
            cap = self.capacity.at[day, s]
            qty = math.copysign(min(abs(requested), cap), requested) if pd.notna(cap) else 0
            status = "volume_cap"
            if pd.isna(px) or self.one_price.at[day, s]:
                qty, status = 0, "no_open_or_one_price"
            elif qty > 0:
                spend = min(self.cash / (1 + self.fee + self.slippage), (self.cash - 5) / (1 + self.slippage))
                qty = min(qty, 100 * max(0, math.floor(spend / (100 * px))))
                status = "cash_or_volume_cap"
            cost = 0
            if qty:
                amount = abs(qty) * px
                cost = max(5.0, amount * self.fee) + amount * self.slippage
                self.cash -= qty * px + cost
                self.positions[s] = self.positions.get(s, 0) + qty
                if self.positions[s] < 1e-7:
                    del self.positions[s]
                status = "filled"
            self.orders.append(dict(signal=signal, date=day, symbol=s, exchange_code=ALIASES.get(s, s),
                                    trigger=self.triggers.get(s, "weekly_rebalance"), status=status,
                                    requested_shares=requested, shares=qty, price=px, fee=cost, cash=self.cash))


def paper_run(pipeline, cfg, panel, frames, actions, next_session):
    calendar = frames[BENCH].loc[START:].index
    market = {col: pd.DataFrame({s: f[col] for s, f in frames.items()}).reindex(calendar)
              for col in ("open", "close", "high", "low", "volume")}
    engine = pipeline.RSIRotationBacktester(cfg)
    sessions = engine._build_market_view(panel)
    if sorted(sessions) != list(calendar):
        raise ValueError("ETF sessions differ from benchmark calendar")
    account = PaperAccount(market, actions, cfg)
    peak = cfg.initial_capital
    marks, plans = [], []
    for i, day in enumerate(calendar):
        value = account.day(day)
        peak = max(peak, value)
        marks.append(dict(date=day, nav=value / cfg.initial_capital, cash=account.cash,
                          exposure=1 - account.cash / value))
        tomorrow = calendar[i + 1] if i + 1 < len(calendar) else next_session
        if tomorrow is None:
            continue
        rows = sessions[day]
        weekly = engine._should_rebalance(day, tomorrow)
        cap = engine._get_drawdown_exposure_cap(value, peak)
        selected = engine._generate_target_weights(rows, account.positions, cap, 0) if weekly else {}
        # Express only the share count in adjusted units for the source's weight
        # calculation. The actual account always holds and trades exchange shares.
        signal_units = {s: qty * account.close.at[day, s] / rows[s]["close"] for s, qty in account.positions.items()}
        plan = engine._build_trade_plan_snapshot(day, tomorrow, rows, signal_units, account.positions,
                                                  account.cash, weekly, selected, cap, 0)
        risks = engine._build_next_day_risk_orders(rows, account.positions)
        hard_count = sum(bool(r["rotation_candidate"]) for r in rows.values())
        for row in plan["rows"]:
            s = row["symbol"]
            plans.append(dict(signal=day, intended_open=tomorrow, weekly=weekly, hard_count=hard_count,
                              **row, exchange_code=ALIASES.get(s, s), rotation_score=rows[s]["rotation_score"]))
        target_sum = sum(plan["target_weights"].values())
        plans.append(dict(signal=day, intended_open=tomorrow, weekly=weekly, hard_count=hard_count,
                          symbol="CASH", name="现金", current_weight=account.cash / value,
                          target_weight=1 - target_sum, delta_weight=1 - target_sum - account.cash / value))
        if target_sum < -1e-10 or target_sum > 1 + 1e-10:
            raise ValueError(f"Invalid target sum on {day}")
        if weekly or risks:
            account.risks = {} if weekly else risks
            account.triggers = plan["trigger_types"]
            account.queue(day, plan["target_weights"])
    equity = pd.DataFrame(marks).set_index("date")
    checks = audit_orders(account, market, actions, equity.nav, cfg.initial_capital)
    return equity, pd.DataFrame(account.orders), pd.DataFrame(plans), checks


def summarize(nav, opening_balance=False):
    nav = nav.dropna()
    nav = nav / nav.iloc[0]
    returns = nav.pct_change().iloc[1:] if opening_balance else nav.pct_change().fillna(0)
    gain = nav.iloc[-1]
    return dict(observations=len(returns), total_return=gain - 1, annual_return=gain ** (252 / len(returns)) - 1,
                max_drawdown=(nav / nav.cummax() - 1).min(),
                sharpe_ratio=returns.mean() / returns.std(ddof=0) * np.sqrt(252))


def plot(nav, out):
    import matplotlib.pyplot as plt
    from matplotlib.ticker import PercentFormatter
    plt.rcParams.update({"font.sans-serif": ["Microsoft YaHei", "SimHei", "DejaVu Sans"], "axes.unicode_minus": False})
    fig, (top, bottom) = plt.subplots(2, 1, figsize=(10.4, 5.9), height_ratios=[3, 1], sharex=True,
                                     layout="constrained")
    for key, label, color in [("audit_qmt", "4 月修正版规则 · QMT", "#ac6827"),
                              ("paper", "整手模拟账户", "#126354"), ("benchmark_tr", "沪深300ETF · 含分红", "#586b90")]:
        top.plot(nav.index, nav[key], lw=1.6, label=label, color=color)
    top.set_title("ETF 周度板块轮动", loc="left", fontsize=17)
    top.set_ylabel("净值（起点为 1）")
    top.legend(loc="upper left", frameon=False, ncol=3, fontsize=9)
    dd = nav.paper / nav.paper.cummax() - 1
    bottom.fill_between(nav.index, dd, 0, color="#398471", alpha=.78)
    bottom.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    bottom.set_ylabel("整手账户回撤")
    for ax in (top, bottom):
        ax.axvline(AUDIT_END, color="#797979", ls="--", lw=1)
        ax.grid(axis="y", color="#dedede", lw=.6)
        ax.spines[["top", "right"]].set_visible(False)
        ax.margins(x=.01)
    top.annotate("4 月审计窗口结束", xy=(AUDIT_END, .96), xycoords=("data", "axes fraction"),
                 xytext=(-5, 0), textcoords="offset points", ha="right", va="top", color="#686868", fontsize=8)
    fig.savefig(out / "nav.png", dpi=150)
    plt.close(fig)


def run(repo, out, asof, next_session, snapshot=None):
    out.mkdir(parents=True, exist_ok=True)
    pipeline, repair, params = upstream(repo)
    frames, actions = capture([*pipeline.THREE_CLASS_MAP, BENCH], asof, out, snapshot)
    end = frames[BENCH].index[-1]
    if end <= RELEASE_BASE:
        raise ValueError("The full study needs data after the May 2 release")
    if next_session is not None and next_session <= end:
        raise ValueError("The supplied next session must follow the actual last close")
    source_prices = price_frames(frames, AUDIT_END, repair)
    cfg, panel, bench = make_panel(pipeline, source_prices, params, START, AUDIT_END)
    fixed, _, fixed_metrics = source_run(pipeline, panel, bench, replace(cfg, stamp_duty_rate=0))
    current, _, current_metrics = source_run(pipeline, panel, bench, cfg)
    train_cfg, train_panel, train_bench = make_panel(pipeline, source_prices, params, "2009-01-01", "2019-12-31")
    train, _, train_metrics = source_run(pipeline, train_panel, train_bench, replace(train_cfg, stamp_duty_rate=0))

    paper_prices = price_frames(frames, end)
    cfg, paper_panel, _ = make_panel(pipeline, paper_prices, params, START, end)
    paper, orders, plans, checks = paper_run(pipeline, cfg, paper_panel, frames, actions, next_session)
    raw_bench = paper_prices[BENCH].set_index("date").close.reindex(paper.index)
    nav = pd.DataFrame(dict(paper=paper.nav, benchmark_tr=raw_bench / raw_bench.iloc[0], audit_qmt=fixed.nav,
                            fork_qmt=current.nav, benchmark_source=bench.set_index("date").close / bench.close.iloc[0]))

    author = json.loads((repo / "results/timing_fix_compare/timing_fix_metrics.json").read_text(encoding="utf-8"))
    published = author["after"]["test"]
    implied_count = 252 * np.log1p(published["total_return"]) / np.log1p(published["annual_return"])
    if not np.isclose(implied_count, len(fixed)) or not fixed.index.equals(nav.loc[:AUDIT_END].index):
        raise ValueError("Reference window does not match the published number of observations")
    for label, data, original in [("audit", fixed, fixed_metrics), ("fork", current, current_metrics)]:
        independent = summarize(data.nav)
        for key in ("total_return", "annual_return", "max_drawdown", "sharpe_ratio"):
            np.testing.assert_allclose(original[key], independent[key], rtol=1e-10, err_msg=f"{label}/{key}")

    metrics = []
    def add(period, model, values, start, stop):
        keys = ("total_return", "annual_return", "max_drawdown", "sharpe_ratio")
        metrics.append(dict(period=period, model=model, start=start, end=stop, **{k: values[k] for k in keys}))
    for period, start, stop, key in [("train", train.index[0], train.index[-1], "train"),
                                      ("reference", START, AUDIT_END, "test")]:
        for version in ("before", "after"):
            add(period, "published_" + version, author[version][key], start, stop)
    add("train", "audit_qmt", train_metrics, train.index[0], train.index[-1])
    for model in nav:
        add("reference", model, summarize(nav.loc[:AUDIT_END, model]), START, AUDIT_END)
    for model in ("paper", "benchmark_tr"):
        add("full", model, summarize(nav[model]), START, end)
        post = nav.loc[RELEASE_BASE:, model]
        add("post_release", model, summarize(post, opening_balance=True), post.index[1], end)
    dates = nav.index
    yearly = []
    for year in dates.year.unique():
        first = dates.get_loc(dates[dates.year == year][0])
        for model in ("paper", "benchmark_tr"):
            s = nav[model].iloc[max(0, first - 1):].loc[:str(year)]
            yearly.append(dict(year=year, model=model, **summarize(s, opening_balance=first > 0)))

    nav.to_csv(out / "nav.csv", index_label="date")
    orders.to_csv(out / "orders.csv", index=False, encoding="utf-8-sig")
    plans.to_csv(out / "signals.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(yearly).to_csv(out / "yearly.csv", index=False)
    pd.DataFrame(metrics).to_csv(out / "metrics.csv", index=False)
    snapshot = pd.read_csv(repo / "results/top10_scored_targets_test.csv")
    snapshot_day = pd.Timestamp(snapshot.date.iloc[0])
    local = pipeline.build_top_scored_targets({s: f.loc[f.date <= snapshot_day] for s, f in panel.items()})
    rank_check = snapshot[["symbol", "rank", "rotation_score"]].merge(local[["symbol", "rank", "rotation_score"]],
                                      on="symbol", how="outer", suffixes=("_upstream", "_qmt"))
    rank_check.to_csv(out / "ranking-check.csv", index=False)
    filled = orders.loc[orders.status.eq("filled")]
    checks.update(reference_observations=len(fixed), train_observations=len(train), commit=COMMIT,
                  audit_commit=AUDIT_COMMIT, end=str(end.date()), parser_revision=PARSER_REVISION,
                  params=params, candidates=len(frames)-1, same_rank_top10=int(rank_check.rank_qmt.eq(rank_check.rank_upstream).sum()),
                  overlapping_top10=int(rank_check.dropna().shape[0]), signal_date=str(snapshot_day.date()),
                  partial_fills=int((filled.shares.abs() + 1e-6 < filled.requested_shares.abs()).sum()),
                  commission_min=5, commission_rate=cfg.fee_rate, slippage=cfg.slippage_rate,
                  fork_sell_tax=cfg.stamp_duty_rate, paper_sell_tax=0, capacity_fraction=0.01)
    (out / "audit.json").write_text(json.dumps(checks, ensure_ascii=False, indent=2), encoding="utf-8")
    plot(nav, out)
    print(pd.DataFrame(metrics).round(5).to_string(index=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream", type=Path, default=ROOT / "var/third-party/maisie-etf-rotation")
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--as-of", type=pd.Timestamp, default=pd.Timestamp("2026-12-03"))
    parser.add_argument("--next-session", type=pd.Timestamp, help="Confirmed next exchange session for the final plan")
    parser.add_argument("--snapshot", type=Path, help="Frozen daily files and corporate-actions.json")
    args = parser.parse_args()
    run(args.upstream, args.out, args.as_of, args.next_session, args.snapshot)
