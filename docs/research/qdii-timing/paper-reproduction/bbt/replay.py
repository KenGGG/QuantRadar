"""BBT formula replay. Default input is a documented price-index proxy."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT.parents[1] / "monthly-yahoo"
PERIODS = {"full": ("1990", "2022"), "through_gfc": ("1990", "2008"),
           "post_gfc": ("2009", "2022"), "expansion": ("2009", "2019")}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def proxy():
    cash_path = ROOT / "fred-tb3ms.csv"
    cash = pd.read_csv(cash_path, parse_dates=["observation_date"]).set_index("observation_date")
    # A full release-month buffer. The discount yield / 1200 is a proxy,
    # not the actual monthly return of cash or funding of a futures position.
    rf = cash.TB3MS.rename(index=lambda d: d.to_period("M")).shift(2) / 1200
    data, hashes = {}, {cash_path.name: sha(cash_path)}
    for symbol in ("spx", "ndx"):
        path = SOURCE / f"{symbol}-yahoo.csv"
        close = pd.read_csv(path, parse_dates=["date"]).set_index("date").close
        monthly = close.groupby(close.index.to_period("M")).last()
        data[symbol] = monthly.pct_change(fill_method=None).sub(rf).dropna()
        hashes[path.name] = sha(path)
    return data, hashes


def static_weights(r, k):
    mean = r.rolling(k).mean().shift(1)
    return mean.ge(0).mul(2).sub(1).where(mean.notna())


def states(r, fast):
    slow, quick = static_weights(r, 12), static_weights(r, fast)
    name = pd.Series(np.select(
        [(slow == 1) & (quick == 1), (slow == 1) & (quick == -1),
         (slow == -1) & (quick == -1), (slow == -1) & (quick == 1)],
        ["bull", "correction", "bear", "rebound"], default="warmup"), index=r.index)
    return name


def mixing(history, branch):
    groups = {name: group.r.to_numpy() for name, group in history.groupby("state")
              if name != "warmup"}
    phases = ("bull", "correction", "bear", "rebound")
    if any(len(groups.get(name, [])) < 12 for name in phases):
        return None
    bull, bear = groups["bull"], groups["bear"]
    count = len(bull) + len(bear)
    pooled_sq = np.mean(np.r_[bull, bear]**2)
    if pooled_sq == 0:
        return None
    normalizer = (bull.sum() - bear.sum()) / (count * pooled_sq)
    correction, rebound = groups["correction"], groups["rebound"]
    if abs(normalizer) < 1e-12 or not np.any(correction) or not np.any(rebound):
        return None
    correction_raw = .5 * (1 - np.mean(correction) / np.mean(correction**2) / normalizer)
    rebound_sign = -1 if branch == "printed" else 1
    rebound_raw = .5 * (1 + rebound_sign * np.mean(rebound) / np.mean(rebound**2) / normalizer)
    a_co, a_re = np.clip([correction_raw, rebound_raw], 0, 1)
    return dict(a_co=a_co, a_re=a_re, raw_co=correction_raw, raw_re=rebound_raw,
                normalizer=normalizer, **{f"n_{name}": len(groups[name]) for name in phases})


def dynamic(r, phase, branch):
    history = pd.DataFrame(dict(r=r, state=phase))
    output, estimates = [], []
    active, last_fit = None, None
    for i, (month, state) in enumerate(phase.items()):
        if last_fit is None or i - last_fit >= 30:
            estimate = mixing(history.iloc[:i], branch)
            if estimate is not None:
                active, last_fit = estimate, i
                estimates.append(dict(month=month, last_observed=history.index[i - 1], **estimate))
            else:
                active = None
        if active is None:
            output.append(np.nan)
        else:
            output.append({"bull": 1, "bear": -1, "correction": 1 - 2 * active["a_co"],
                           "rebound": 2 * active["a_re"] - 1, "warmup": np.nan}[state])
    return pd.Series(output, index=r.index), estimates


def rows_for(r):
    for horizon in (1, 2):
        phase = states(r, horizon)
        static = {f"static{k}": static_weights(r, k) for k in (1, 3, 12)}
        static["static_avg"] = sum(static.values()) / 3
        for key, weight in static.items():
            yield horizon, key, phase, weight, []
        for branch in ("printed", "rebound_sign"):
            weight, estimates = dynamic(r, phase, branch)
            yield horizon, branch, phase, weight, estimates


def summary(frame):
    r = frame.strategy_return
    if len(r) < 2:
        return {}
    vol = r.std(ddof=1) * np.sqrt(12)
    annual = r.mean() * 12
    wealth = (1 + r).cumprod()
    dd = (wealth / wealth.cummax().clip(lower=1) - 1).min()
    turning = frame.state.isin(["correction", "rebound"])
    scaled = r * .1 / vol
    return dict(months=len(r), annual=annual, vol=vol, sharpe=annual / vol,
                drawdown=dd, gross=frame.weight.abs().mean(),
                turnover=frame.weight.diff().abs().fillna(frame.weight.abs()).mean() * 12,
                normalized_annual=scaled.mean() * 12,
                normalized_disagreement=(scaled * turning).mean() * 12,
                normalized_agreement=(scaled * ~turning).mean() * 12)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "results")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    data, hashes = proxy()
    summaries, month_rows, fits, annuals = [], [], [], []
    for asset, r in data.items():
        assert r.index.is_unique and r.index.is_monotonic_increasing
        for horizon, key, phase, weight, estimates in rows_for(r):
            fit = pd.DataFrame(estimates).assign(asset=asset, fast=horizon, variant=key)
            if not fit.empty:
                assert (fit.last_observed < fit.month).all()
                assert (fit[[f"n_{p}" for p in ("bull", "bear", "correction", "rebound")]] >= 12).all().all()
                assert np.all(np.diff(fit.month.astype("int64")) == 30)
                fits.append(fit)
            frame = pd.DataFrame(dict(r=r, state=phase, weight=weight, strategy_return=weight * r))
            month_rows.append(frame.loc["1990":"2022"].assign(asset=asset, fast=horizon, variant=key))
            for period, (start, end) in PERIODS.items():
                values = summary(frame.loc[start:end].dropna())
                if values:
                    assert np.isclose(values["normalized_annual"],
                                      values["normalized_disagreement"] + values["normalized_agreement"])
                    summaries.append(dict(asset=asset, fast=horizon, variant=key, period=period, **values))
            if horizon == 1 and key == "static12":
                for year, months in frame.loc["1990":"2022"].dropna().groupby(lambda m: m.year):
                    if len(months) == 12:
                        annuals.append(dict(asset=asset, year=year, n_disagreement=int(
                            months.state.isin(["correction", "rebound"]).sum()), **summary(months)))
        for horizon in (1, 2):
            phase = states(r, horizon)
            for branch in ("printed", "rebound_sign"):
                full, _ = dynamic(r, phase, branch)
                cut = r.loc[:"2008-12"]
                prefix, _ = dynamic(cut, states(cut, horizon), branch)
                pd.testing.assert_series_equal(full.loc[:"2008-12"], prefix)
    pd.DataFrame(summaries).to_csv(args.output / "metrics.csv", index=False)
    monthly = pd.concat(month_rows)
    monthly.to_csv(args.output / "monthly.csv.gz", compression={"method": "gzip", "mtime": 0})
    matched = []
    for (asset, fast), variants in monthly.groupby(["asset", "fast"]):
        valid = variants.loc[(variants.variant == "printed") & variants.weight.notna()].index
        for variant, values in variants.groupby("variant"):
            comparable = values.loc[values.index.intersection(valid)]
            for period, (start, end) in PERIODS.items():
                stats = summary(comparable.loc[start:end].dropna())
                if stats:
                    matched.append(dict(asset=asset, fast=fast, variant=variant, period=period, **stats))
    pd.DataFrame(matched).to_csv(args.output / "matched-metrics.csv", index=False)
    pd.concat(fits).to_csv(args.output / "fit-weights.csv", index=False)
    year = pd.DataFrame(annuals)
    year.to_csv(args.output / "asset-years.csv", index=False)
    portfolio = monthly[(monthly.fast == 1) & (monthly.variant == "static12")].groupby(level=0)
    returns = portfolio.strategy_return.mean()
    scaled = returns * .10 / (returns.std(ddof=1) * np.sqrt(12))
    points = pd.DataFrame({
        "n_disagreement": year.groupby("year").n_disagreement.mean(),
        "annual_return": (1 + scaled).groupby(lambda m: m.year).prod() - 1,
        "annual_return_simple_sum": scaled.groupby(lambda m: m.year).sum(),
    })
    points.to_csv(args.output / "proxy-portfolio-years.csv", index_label="year")
    sample = points.drop(index=2020)
    slope, intercept = np.polyfit(sample.n_disagreement, sample.annual_return, 1)
    metadata = dict(kind="two price-index proxies with lagged Treasury-bill rate",
                    inputs=hashes, complete_years=len(year),
                    proxy_regression=dict(years=len(sample), slope=float(slope), intercept=float(intercept),
                                          r_squared=float(sample.n_disagreement.corr(sample.annual_return)**2)),
                    prefix_checks=8)
    (args.output / "manifest.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
