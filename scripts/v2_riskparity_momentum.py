"""Replay Hu Yukun's pinned v5i_wf on BigQMT daily bars and corporate actions."""
from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import asdict, replace
import hashlib
import inspect
import json
import math
from pathlib import Path
import subprocess
import sys
import types

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from quantradar2.data_health import qmt_roots
from quantradar2.dynamic_prepared import _events
from quantradar2.qmt_files import PARSER_REVISION, read_file

COMMIT = "ec1b5003284bc9d39de22d47e73d74efaec4740f"
START = "2020-01-02"
CUTOFF = "2026-04-23"
ALIAS = {"512200.SZ": "512200.SH"}


def upstream(repo):
    # The strategies use akshare only inside their network download functions.
    # No upstream data calls are allowed on this file-only path.
    if subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip() != COMMIT:
        raise ValueError("Expected upstream commit " + COMMIT)
    subprocess.run(["git", "-C", str(repo), "diff", "--exit-code", "HEAD", "--", "src", "results/nav_v5i_wf.csv"], check=True)
    sys.modules.setdefault("akshare", types.ModuleType("akshare"))
    sys.path.insert(0, str(repo / "src"))
    import strategy_v5e_capped as strategy
    return strategy


def load_market(symbols, out, asof, *, start=START, extra_fields=()):
    data = qmt_roots()[0]
    physical = [ALIAS.get(s, s) for s in symbols]
    _events(physical, data.parent, out)
    records = json.loads((out / "corporate-actions.json").read_text(encoding="utf-8"))
    events = {r["symbol"]: r["events"] for r in records["rows"]}
    if set(events) != set(physical) or records["qmt_parser_revision"] != PARSER_REVISION:
        raise ValueError("Incomplete BigQMT corporate action response")
    frames, actions, coverage = {}, defaultdict(list), []
    for s, key in zip(symbols, physical):
        code, market = key.split(".")
        path = data / market / "86400" / (code + ".DAT")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        f = pd.DataFrame(read_file(path)).set_index("date").loc[:asof].copy()
        if digest != hashlib.sha256(path.read_bytes()).hexdigest():
            raise ValueError(f"File changed during capture: {path}")
        f.index = pd.to_datetime(f.index)
        f = f.loc[(f.close > 0) & (f.volume > 0)].copy()
        factor = pd.Series(1.0, index=f.index)
        for e in events[key]:
            day = pd.Timestamp(e["date"])
            if day <= f.index[0] or day > f.index[-1]:
                continue
            if e["allot_num"] or e["gugai"]:
                raise ValueError(f"Unexpected rights action: {key} {day}")
            cash = round(e["interest"], 7)
            shares = round(1 + e["stock_bonus"] + e["stock_gift"], 7)
            # Suspended ex-date actions take effect before the next actual bar.
            idx = f.index.searchsorted(day)
            next_bar = f.index[idx]
            prev = f.close.iloc[idx - 1]
            factor.at[next_bar] *= shares * prev / (prev - cash)
            actions[day].append((s, cash, shares))
        f["signal"] = f.close * factor.cumprod()
        frames[s] = f
        coverage.append(dict(symbol=s, qmt=key, first=f.index[0].date(), last=f.index[-1].date(),
                             rows=len(f), sha256=digest))
    calendar = frames["510300.SH"].index
    end = min(f.index[-1] for f in frames.values())
    calendar = calendar[(calendar >= start) & (calendar <= end)]
    for r in coverage:
        f = frames[r["symbol"]]
        r["missing_after_first_trade"] = len(calendar[calendar >= f.index[0]].difference(f.index))
    pd.DataFrame(coverage).to_csv(out / "coverage.csv", index=False)
    fields = {name: pd.DataFrame({s: f[name] for s, f in frames.items()}).reindex(calendar)
              for name in ("open", "close", "signal", "volume", *extra_fields)}
    return fields, actions


class OpeningAccount:
    def __init__(self, market, events, params, capacity_fraction=None):
        self.open = market["open"]
        self.close = market["close"].ffill()
        self.events = events
        self.fee = params.transaction_cost
        self.cash = params.init_cash
        self.positions = {}
        self.pending = None
        self.orders = []
        # DAT volume is in lots. Size this sensitivity using prior sessions only.
        self.capacity = None if capacity_fraction is None else (
            market["volume"].fillna(0).rolling(20).mean().shift() * capacity_fraction
        ).apply(np.floor) * 100

    def queue(self, day, weights):
        if self.pending is not None:
            raise ValueError("Overlapping targets")
        self.pending = day, weights.copy()

    def day(self, day):
        for symbol, dividend, multiplier in self.events.get(day, []):
            if symbol in self.positions:
                shares = self.positions[symbol]
                self.cash += shares * dividend
                self.positions[symbol] = round(shares * multiplier, 6)
        if self.pending is not None:
            signal, weights = self.pending
            self.fill(signal, day, weights)
            self.pending = None
        mv = self.cash + sum(q * self.close.at[day, s] for s, q in self.positions.items())
        if not np.isfinite(mv) or mv <= 0 or self.cash < -1e-6:
            raise ValueError(f"Invalid account on {day}")
        return mv

    def fill(self, signal, day, weights):
        if not signal < day or sum(weights.values()) > 1 + 1e-8:
            raise ValueError("Invalid opening target")
        opening = self.open.loc[day]
        held = set(self.positions)
        # Determine requested lots with the prior close, including known ex-date
        # entitlements. Auction prints are available only to the fill calculation.
        reference = self.close.loc[signal].copy()
        for s, dividend, multiplier in self.events.get(day, []):
            reference[s] = (reference[s] - dividend) / multiplier
        equity = self.cash + sum(self.positions[s] * reference[s] for s in held)
        orders = []
        for s in sorted(held.union(weights)):
            px = opening[s]
            if not np.isfinite(px) or px <= 0:
                self.orders.append(dict(signal=signal, date=day, symbol=s, status="no_open", shares=0))
                continue
            current = self.positions.get(s, 0)
            w = weights.get(s, 0)
            target = math.floor(equity * w / (100 * reference[s])) * 100
            delta = target - current
            if w > 0:
                delta = math.trunc(delta / 100) * 100
            if self.capacity is not None:
                cap = self.capacity.at[day, s]
                delta = np.sign(delta) * min(abs(delta), cap if np.isfinite(cap) else 0)
            if delta:
                orders.append((delta, s, px))
        # Sells release cash before buys. Each order is bounded by available cash.
        for delta, s, px in sorted(orders, key=lambda order: (order[0] > 0, order[1])):
            if delta > 0:
                delta = min(delta, 100 * math.floor(self.cash / (100 * px * (1 + self.fee))))
            if delta == 0:
                continue
            fee = abs(delta) * px * self.fee
            self.cash -= delta * px + fee
            self.positions[s] = self.positions.get(s, 0) + delta
            if self.positions[s] < 1e-7:
                del self.positions[s]
            self.orders.append(dict(signal=signal, date=day, symbol=s, status="filled",
                                    shares=delta, price=px, fee=fee, cash=self.cash))


def opening_engine(strategy, account):
    """Keep the pinned upstream selection loop; replace only its account hooks."""
    body = inspect.getsource(strategy.run_backtest_v5e)
    begin = body.index("    def _rebalance_to(")
    end = body.index("    def _weight_from(", begin)
    body = body[:begin] + "    _rebalance_to = account.queue\n\n" + body[end:]
    begin = body.index("        mv = cash +", body.index("    for today in cal:"))
    end = body.index("        nav_series.loc[today]", begin)
    body = body[:begin] + "        mv = account.day(today)\n        positions = account.positions\n" + body[end:]
    scope = {**vars(strategy), "account": account}
    exec(compile(body, "<pinned-v5i-opening-account>", "exec"), scope)
    return scope["run_backtest_v5e"]


def metrics(series):
    nav = series.dropna()
    ret = nav.pct_change().dropna()
    gain = nav.iloc[-1] / nav.iloc[0]
    return dict(start=str(nav.index[0].date()), end=str(nav.index[-1].date()), sessions=len(ret),
                total=gain - 1, annual252=gain ** (252 / len(ret)) - 1,
                cagr=gain ** (365.2425 / (nav.index[-1] - nav.index[0]).days) - 1,
                max_drawdown=(nav / nav.cummax() - 1).min(),
                sharpe=ret.mean() / ret.std() * np.sqrt(252))


def audit_orders(account, market, events, nav, initial_cash):
    """Independently reconstruct each close from fills and corporate actions."""
    trades = pd.DataFrame(account.orders)
    traded = trades.loc[trades.status == "filled"].copy()
    calendar = nav.index
    days = calendar.get_indexer(traded.date)
    if (days < 1).any() or not np.array_equal(calendar[days - 1].values, traded.signal.values):
        raise ValueError("A fill did not follow its signal by one session")
    holdings = pd.Series(0.0, index=market["close"].columns)
    closes = market["close"].ffill()
    cash = initial_cash
    reconstructed = []
    by_day = dict(tuple(traded.groupby("date")))
    for day in calendar:
        for s, dividend, multiplier in events.get(day, []):
            cash += holdings[s] * dividend
            holdings[s] = round(holdings[s] * multiplier, 6)
        for order in by_day.get(day, traded.iloc[:0]).itertuples():
            if order.price != market["open"].at[day, order.symbol]:
                raise ValueError("Fill differs from the source open")
            holdings[order.symbol] += order.shares
            cash -= order.shares * order.price + order.fee
            if cash < -1e-6 or holdings[order.symbol] < -1e-6:
                raise ValueError("Negative cash or holding")
        reconstructed.append((cash + (holdings * closes.loc[day]).sum()) / initial_cash)
    np.testing.assert_allclose(reconstructed, nav.values, rtol=0, atol=1e-9)
    traded["share_of_daily_volume"] = [
        abs(o.shares) / (100 * market["volume"].at[o.date, o.symbol]) for o in traded.itertuples()
    ]
    largest = traded.loc[traded.share_of_daily_volume.idxmax()]
    return dict(fills=len(traded), skipped=len(trades)-len(traded), fees=traded.fee.sum(),
                largest_order_symbol=largest.symbol, largest_order_date=str(largest.date.date()),
                largest_share_of_daily_volume=largest.share_of_daily_volume)


def plot_nav(nav, out):
    import matplotlib.pyplot as plt
    from matplotlib.ticker import PercentFormatter
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    fig, axes = plt.subplots(2, 1, figsize=(10, 6), height_ratios=[3, 1], sharex=True)
    for col, label, color in [("qmt_open", "次日开盘模拟", "#186351"),
                              ("published", "作者公布净值", "#a26026"),
                              ("qmt_benchmark", "沪深300 ETF（含分红）", "#607184")]:
        axes[0].plot(nav.index, nav[col], label=label, color=color, lw=1.6)
    dd = nav.qmt_open / nav.qmt_open.cummax() - 1
    axes[1].fill_between(nav.index, dd, 0, color="#46796d", alpha=0.75)
    axes[1].yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    for ax in axes:
        ax.axvline(pd.Timestamp(CUTOFF), color="#787878", lw=1, ls="--")
        ax.grid(axis="y", alpha=0.22)
    axes[0].set_title("风险平价动量 ETF 轮动  |  净值与回撤", loc="left")
    axes[0].set_ylabel("净值（起点 = 1）")
    axes[0].legend(loc="upper left", frameon=False)
    axes[1].set_ylabel("次日开盘回撤")
    axes[0].annotate("原样本截止", (pd.Timestamp(CUTOFF), 1.0), xytext=(-4, 5),
                     textcoords="offset points", ha="right", fontsize=9)
    fig.tight_layout()
    fig.savefig(out / "nav.png", dpi=150)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=ROOT / "var/third-party/riskparity-momentum-etf")
    parser.add_argument("--out", type=Path, default=ROOT / "var/riskparity-momentum")
    parser.add_argument("--asof", default="2026-12-02")
    args = parser.parse_args()
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    strategy = upstream(args.repo.resolve())
    p = strategy.ParamsV5E(n_momentum=3, enable_weight_caps=False, max_category_weight=1.0,
                           max_commodity_weight=0.9, enable_vol_targeting=True, vol_target=0.11,
                           vol_target_window=20, defense_basket_name="B3_diversified", trailing_dd=-0.08,
                           trailing_recovery=0.03, trailing_max_days=20)
    market, events = load_market(list(strategy.ETF_POOL), out, args.asof)
    signal = market["signal"].ffill(limit=5)
    if pd.Timestamp(CUTOFF) not in signal.index:
        raise ValueError("The common BigQMT window must include the published sample end, " + CUTOFF)
    end = str(signal.index[-1].date())
    close = strategy.run_backtest_v5e(signal, START, end, p)
    raw = strategy.run_backtest_v5e(market["close"].ffill(limit=5), START, CUTOFF, p)
    account = OpeningAccount(market, events, p)
    opening = opening_engine(strategy, account)(signal, START, end, p)
    audit = audit_orders(account, market, events, opening.nav, p.init_cash)
    stressed_params = replace(p, transaction_cost=0.001)
    stressed_account = OpeningAccount(market, events, stressed_params, capacity_fraction=0.01)
    stressed = opening_engine(strategy, stressed_account)(signal, START, end, stressed_params)
    stress_audit = audit_orders(stressed_account, market, events, stressed.nav, p.init_cash)
    published = pd.read_csv(args.repo / "results/nav_v5i_wf.csv", index_col=0, parse_dates=True)
    nav = pd.DataFrame(dict(qmt_open=opening.nav, qmt_close=close.nav, qmt_benchmark=close.benchmark_nav,
                            qmt_raw_close=raw.nav, qmt_open_stress=stressed.nav, published=published.strategy,
                            published_benchmark=published.benchmark))
    nav.to_csv(out / "nav.csv", index_label="date")
    plot_nav(nav, out)
    pd.DataFrame(account.orders).to_csv(out / "orders.csv", index=False)
    pd.DataFrame([dict(date=r["date"], kind=r["kind"], weights=json.dumps(r["target"], sort_keys=True))
                  for r in opening.rebalances]).to_csv(out / "signals.csv", index=False)
    windows = {"original": (START, CUTOFF), "2024_to_cutoff": ("2023-12-29", CUTOFF),
               "after_publication": (CUTOFF, end), "all": (START, end)}
    results = {}
    for tag, (start, stop) in windows.items():
        block = nav.loc[start:stop]
        if len(block) > 1:
            results[tag] = {col: metrics(block[col]) for col in block if block[col].notna().all()}
    annual = nav[["qmt_open", "qmt_close", "qmt_benchmark"]].groupby(nav.index.year).last()
    annual = annual.div(annual.shift().fillna(1)) - 1
    annual.to_csv(out / "yearly.csv", index_label="year")
    value = dict(commit=COMMIT, parser=PARSER_REVISION, parameters=asdict(p), order_audit=audit,
                 stress_order_audit=stress_audit, results=results)
    (out / "metrics.json").write_text(json.dumps(value, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
