"""Diagnostics, active returns, reference decomposition, and paired uncertainty."""

import math

import numpy as np
import pandas as pd
from common import CASH, END, OUT, PRE, START, R, export, load, write_json
from market import Market
from quantradar2.dynamic_prepared import qmt
from reconcile import stats
from rules import CASES


def trial(label):
    return load(OUT / "trials" / (label + ".pkl"))


def perf(x):
    return stats(x.to_numpy(), list(x.index))


def daily_returns(series):
    return series / series.shift(1).fillna(CASH) - 1


def account(label):
    return trial(label)["account"].set_index("d")["eq"]


def blocks(n, b=3, reps=10000, seed=12128):
    rng = np.random.default_rng(seed)
    return (
        (rng.integers(0, n, size=(reps, math.ceil(n / b)))[:, :, None] + np.arange(b)) % n
    ).reshape(reps, -1)[:, :n]


def compare(paths):
    # A block resamples whole adjacent months, jointly for every rule.
    # Sum actual days in each resample to preserve the 250-session convention.
    months = paths.index.str[:7]
    daily = paths / paths.shift(1).fillna(CASH)
    ll = np.log(daily).groupby(months).sum()
    count = daily.groupby(months).size().to_numpy()
    bs = blocks(len(ll))
    size = count[bs].sum(axis=1)
    ref = ll.base.to_numpy()
    annual_base = np.expm1(250 * ref[bs].sum(axis=1) / size)
    base_annual = np.expm1(250 * ref.sum() / count.sum())
    comp = []
    for case, v in ll.items():
        y = v.to_numpy()
        a = np.expm1(250 * y[bs].sum(axis=1) / size) - annual_base
        spread = y - ref
        a0 = np.expm1(250 * y.sum() / count.sum()) - base_annual
        roll = spread if len(y) < 12 else np.convolve(spread, np.ones(12), "valid")
        comp.append(
            {
                "case": case,
                "months": len(spread),
                "positive": int((spread > 1e-9).sum()),
                "same": int((abs(spread) <= 1e-9).sum()),
                "h12": len(roll),
                "h12_win": (roll > 1e-9).mean(),
                "delta": a0,
                "lo": np.quantile(a, 0.025),
                "hi": np.quantile(a, 0.975),
                "bootstrap_positive": (a > 1e-9).mean(),
                "max_month": v.index[spread.argmax()],
                "best_delta_log": max(spread),
                "min_month": v.index[spread.argmin()],
                "worst_delta_log": min(spread),
                "ex_best_log": (spread.sum() - max(spread))
                * 250
                / (count.sum() - count[spread.argmax()]),
            }
        )
    return pd.DataFrame(comp)


def benchmark(m, start, end):
    j = m.dmap[start]
    k = m.dmap[end] + 1
    p = {}
    for s in ("000300.SH", "000905.SH", "510300.SH", "515180.SH", "510880.SH"):
        i = m.ids[s]
        if not m.cl[i, j - 1] > 0:
            continue
        if s.startswith("0"):
            v = m.cl[i, j:k] / m.cl[i, j - 1]
        else:
            v = np.cumprod(
                (m.cl[i, j:k] * (1 + m.split[i, j:k]) + m.ex[i, j:k]) / m.cl[i, j - 1 : k - 1]
            )
        p[s] = CASH * v
    return pd.DataFrame(p, index=pd.Index(m.days[j:k], name="d"))


def style_test(paths, reference):
    # Daily exposures with HAC (5 lags) standard errors. Market and ETF spread,
    # plus a price-index spread as a rough mid-cap style control.
    rf = 0.04 / 250
    a = paths / paths.shift(1).fillna(CASH) - 1
    r = reference / reference.shift(1).fillna(CASH) - 1
    out = []
    for tag in ("reference", "base", "parent_dual", "peg_parent", "no_mom", "no_mom_parent"):
        if tag not in a:
            continue
        y = a[tag].to_numpy() - rf
        market = r["510300.SH"].to_numpy()
        div = r["515180.SH" if "515180.SH" in r else "510880.SH"].to_numpy()
        mid = (r["000905.SH"] - r["000300.SH"]).to_numpy()
        for name, x in [
            ("market", [market - rf]),
            ("market_dividend", [market - rf, div - market]),
            ("market_dividend_mid", [market - rf, div - market, mid]),
        ]:
            X = np.c_[np.ones(len(r)), np.array(x).T]
            coef = np.linalg.lstsq(X, y, rcond=None)[0]
            e = y - X @ coef
            resid = e[:, None] * X
            cov = resid.T @ resid
            inv = np.linalg.inv(X.T @ X)
            for lag in range(1, 6):
                lagcov = resid[lag:].T @ resid[:-lag]
                cov += (1 - lag / 6) * (lagcov + lagcov.T)
            se = np.sqrt(np.diag(inv @ cov @ inv))
            out.append(
                {
                    "case": tag,
                    "model": name,
                    "alpha": coef[0] * 250,
                    "t_alpha": coef[0] / se[0],
                    "se": se[0] * 250,
                    "beta_mkt": coef[1],
                    "beta_div": coef[2] if len(coef) >= 3 else None,
                    "beta_mid": coef[3] if len(coef) >= 4 else None,
                    "r2": 1 - e @ e / ((y - y.mean()) @ (y - y.mean())),
                    "n": len(y),
                }
            )
    return out


def paths_tests(m):
    stats_ = []
    years = []
    sub = []
    pairs = []
    sty = []
    monthly = []
    focus = [
        "base",
        "parent_dual",
        "peg_parent",
        "no_mom",
        "no_mom_parent",
        "no_revenue",
        "no_peg",
        "no_growth",
        "no_both",
        "no_roe",
        "no_pe",
        "no_exit",
        "strict_exit",
        "dy_20",
        "n15",
        "n20",
        "cap2",
        "cash_cover",
        "one_year",
        "buffer15",
        "literal",
        "n20_fill",
        "low_peg",
        "low_pe",
        "div_only",
        "yield_pe",
        "platform",
        "strict10_fill",
        "yield12",
        "yield15",
        "dual_wide",
        "rev_rank",
        "rev_blend",
    ]
    for period, start, end in [("main", START, END), ("earlier", PRE, "2021-10-14")]:
        paths = pd.DataFrame({k: account(period + "_" + k) for k in CASES})
        b = benchmark(m, start, end)
        if period == "main":
            paths["reference"] = account("roster_reference")
            paths["fixed_monthly"] = account("roster_monthly")
            paths["fixed_strict"] = account("roster_strict")
        pairs.append(compare(paths).assign(period=period))
        sty += [dict(period=period, **v) for v in style_test(paths, b)]
        all_ = pd.concat([paths, b], axis=1)
        assert not all_.isna().any().any()
        mr = all_.groupby(all_.index.str[:7]).last()
        monthly.append((mr / mr.shift().fillna(CASH) - 1).assign(period=period).reset_index())
        yr = all_.groupby(all_.index.str[:4]).last()
        years.append((yr / yr.shift().fillna(CASH) - 1).assign(period=period).reset_index())
        sel = (
            (["reference", "fixed_monthly", "fixed_strict"] if period == "main" else [])
            + focus
            + list(b.columns)
        )
        export(all_[sel].reset_index(), "paths_" + period)
        for name, v in all_.items():
            stats_.append(dict(period=period, case=name, **perf(v)))
            starts = (
                ["2021-10-15", "2024-01-01", "2024-05-01", "2025-01-01", "2026-01-01"]
                if period == "main"
                else [PRE, "2018-01-01", "2019-01-01", "2020-01-01"]
            )
            for day in starts:
                a = v[v.index >= day]
                base = v[v.index < day].iloc[-1] if len(v[v.index < day]) else CASH
                sub.append(
                    dict(
                        period=period,
                        case=name,
                        start=a.index[0],
                        end=a.index[-1],
                        **stats(a.to_numpy(), list(a.index), base),
                    )
                )
    export(pd.concat(pairs), "paired_tests")
    export(pd.DataFrame(sty), "style")
    export(pd.DataFrame(stats_), "performance")
    export(pd.concat(years), "by_year")
    export(pd.concat(monthly), "by_month")
    export(pd.DataFrame(sub), "later_starts")
    return pd.DataFrame(stats_)


def attribution(m):
    p = OUT / "native/original"
    acct = pd.read_csv(p / "daily_records.csv")
    trades = pd.read_csv(p / "trades.csv")
    pos = pd.read_csv(p / "daily_positions.csv")
    ev = pd.read_csv(p / "dividend_split_events.csv")
    days = acct.date.str[:10].tolist()
    raw = pd.read_csv(R / "reconciled_orders.csv")

    def wide(a, d, k, n):
        return (
            a.assign(date=a[d].str[:10], sym=a[k].map(qmt))
            .pivot_table(index="date", columns="sym", values=n, aggfunc="sum")
            .reindex(days)
            .fillna(0.0)
        )

    mv = wide(pos, "date", "code", "value")
    orders = wide(
        trades.assign(flow=-trades["数量"] * trades["价格"] - trades.cost), "时间", "标的", "flow"
    )
    div = wide(ev, "event_date", "code", "cash_in").reindex(columns=mv.columns).fillna(0.0)
    pnl = mv - mv.shift().fillna(0.0) + orders + div
    assert np.allclose(
        pnl.sum(axis=1),
        acct.total_value - acct.total_value.shift().fillna(CASH),
        rtol=0,
        atol=0.001,
    )
    groups = {s: m.sectors[m.ids[s]] for s in mv}
    eq = acct.total_value.to_numpy()
    w = mv.div(eq, axis=0)
    sector = w.T.groupby(groups).sum().T

    def summ(money, weights, dividends):
        lo = "2024-05-13"
        hi = "2024-09-13"
        return pd.DataFrame(
            {
                "net": money.sum(),
                "div": dividends.sum(),
                "peak_to_trough": money[(money.index > lo) & (money.index <= hi)].sum(),
                "mean_weight": weights.mean(),
                "peak_weight": weights.max(),
                "peak_date": weights.idxmax(),
                "sessions": (weights > 0).sum(),
            }
        ).sort_values("net", ascending=False)

    syms = summ(pnl, w, div).rename_axis("sym").reset_index()
    syms["industry"] = syms.sym.map(groups)
    ind = (
        summ(pnl.T.groupby(groups).sum().T, sector, div.T.groupby(groups).sum().T)
        .rename_axis("industry")
        .reset_index()
    )
    export(syms, "stock_contribution")
    export(ind, "industry_contribution")
    export(sector.reset_index(), "sector_weights")
    dollar = acct.total_value - acct.total_value.shift().fillna(CASH)
    ret = acct.total_value / acct.total_value.shift().fillna(CASH) - 1
    yr = acct.date.str[:4]
    fees = trades.groupby(trades.时间.str[:4]).cost.sum()
    cashflows = div.sum(axis=1).groupby(div.index.str[:4]).sum()
    totals = dollar.groupby(yr).sum()
    exposure = mv.sum(axis=1).values / eq
    annual = pd.DataFrame(
        {
            "profit": totals,
            "div": cashflows,
            "costs": fees,
            "appreciation_before_fees": totals + fees - cashflows,
            "avg_exposure": pd.Series(exposure).groupby(yr).mean(),
            "trades": trades.groupby(trades.时间.str[:4]).size(),
        }
    )
    export(annual.rename_axis("year").reset_index(), "account_bridge")
    exit_ev = pd.read_csv(R / "closed_positions.csv")
    exits = []
    for row in exit_ev[~exit_ev.monthly].itertuples():
        i = m.ids[row.sym]
        j = m.dmap[row.sell]
        nxt = next((k for k in m.months(START) if k > j), None)

        def to(k, close=False, i=i, j=j):
            if k is None or k >= len(m.days):
                return np.nan
            shares = 1.0
            income = 0.0
            for t in range(j + 1, k + 1):
                income += m.ex[i, t] * shares
                shares *= 1 + m.split[i, t]
            val = m.cl[i, k] if close else m.op[i, k]
            return (shares * val + income) / m.op[i, j] - 1

        exits.append(
            {
                "sym": row.sym,
                "buy": row.buy,
                "sell": row.sell,
                "realized": row.net,
                "t2_up": row.t2_up,
                "after5": to(j + 5),
                "after10": to(j + 10),
                "next_date": m.days[nxt] if nxt else None,
                "until_next": to(nxt),
                "amount": m.op[i, j] * row.qty,
            }
        )
    ex = pd.DataFrame(exits)
    export(ex, "exit_events")
    total = eq[-1] - CASH

    def exdays(k):
        return float(np.prod(1 + ret.drop(ret.nlargest(k).index)) - 1)

    summary = {
        "net": total,
        "market_gain": total - div.sum().sum(),
        "div": div.sum().sum(),
        "div_share": div.sum().sum() / total,
        "commission": trades.commission.sum(),
        "stamp": trades.tax.sum(),
        "slippage": (abs(raw.px - raw.open) * raw.qty).sum(),
        "biggest5": syms.net.nlargest(5).sum() / total,
        "biggest10": syms.net.nlargest(10).sum() / total,
        "peak_sector": sector.max().idxmax(),
        "peak_weight": sector.max().max(),
        "peak_day": sector.max().max() and str(sector.max(axis=1).idxmax()),
        "peak_single": w.max().max(),
        "cash": 1 - exposure.mean(),
        "ex_best5": exdays(5),
        "ex_best10": exdays(10),
        "immediate_sales": ex.realized.sum(),
        "exit_events": len(ex),
        "exit_full": int(ex.until_next.notna().sum()),
        "exit_next_mean": ex.until_next.mean(),
        "exit_next_med": ex.until_next.median(),
        "exit_5_mean": ex.after5.mean(),
        "exit_next_positive": int((ex.until_next > 0).sum()),
        "exit_profit_share": ex.realized.sum() / exit_ev.net.sum(),
        "realized": exit_ev.net.sum(),
        "net_open": total - exit_ev.net.sum(),
        "avg_win": exit_ev.loc[exit_ev.net > 0, "net"].mean(),
        "avg_loss": exit_ev.loc[exit_ev.net <= 0, "net"].mean(),
        "win_rate": (exit_ev.net > 0).mean(),
        "median_days": exit_ev.days.median(),
    }
    write_json(R / "attribution.json", summary)
    print("bridge", summary)


if __name__ == "__main__":
    m = Market()
    attribution(m)
    paths_tests(m)
