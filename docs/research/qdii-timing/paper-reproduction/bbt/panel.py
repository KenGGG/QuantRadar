"""BBT replication entry for a vetted original 43-market monthly excess-return panel."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from replay import PERIODS, rows_for, sha, summary

CLASSES = {"equity": 11, "bond": 8, "commodity": 24}


def load_panel(path):
    frame = pd.read_csv(path, dtype={"asset": str, "asset_class": str})
    required = {"month", "asset", "asset_class", "excess_return"}
    if not required.issubset(frame) or frame[list(required)].isna().any().any():
        raise ValueError("Need complete month, asset, asset_class, excess_return fields")
    frame["month"] = pd.PeriodIndex(frame.month, freq="M")
    if frame.duplicated(["month", "asset"]).any() or not np.isfinite(frame.excess_return).all():
        raise ValueError("Duplicate monthly keys or invalid return")
    assets = frame[["asset", "asset_class"]].drop_duplicates()
    if assets.asset.duplicated().any() or assets.asset_class.value_counts().to_dict() != CLASSES:
        raise ValueError("Expected the 11 equity, 8 bond, 24 commodity universe")
    universe = pd.read_csv(Path(__file__).with_name("universe.csv")).set_index("asset")
    observed = frame.groupby("asset").agg(asset_class=("asset_class", "first"),
                                           first_month=("month", "min"))
    observed["first_month"] = observed.first_month.astype(str)
    if not observed.sort_index().equals(universe.sort_index()):
        different = observed.index.symmetric_difference(universe.index).tolist()
        common = observed.index.intersection(universe.index)
        different += observed.loc[common].ne(universe.loc[common]).any(axis=1).loc[lambda x: x].index.tolist()
        raise ValueError(f"Appendix A identity, class or start mismatch: {different}")
    if not frame.groupby("asset").month.max().eq(pd.Period("2022-12", freq="M")).all():
        raise ValueError("Expected December 2022 endpoint")
    for asset, group in frame.groupby("asset"):
        dates = pd.PeriodIndex(group.month.sort_values(), freq="M")
        if not dates.equals(pd.period_range(dates[0], dates[-1], freq="M")):
            raise ValueError(f"Missing months for {asset}; reconcile with source")
    return frame.sort_values(["asset", "month"])


def equal_class(frame, value):
    by_class = frame.groupby(["month", "asset_class"])[value].mean()
    wide = by_class.unstack()
    return wide.reindex(columns=list(CLASSES)).dropna().mean(axis=1)


def reproduce(frame, output):
    ledgers, fits = [], []
    for asset, group in frame.groupby("asset"):
        returns = group.set_index("month").excess_return
        asset_class = group.asset_class.iloc[0]
        for fast, variant, state, weight, estimates in rows_for(returns):
            rows = pd.DataFrame({"state": state, "weight": weight, "strategy_return": weight * returns,
                                 "r": returns})
            rows = rows.loc["1990":"2022"].dropna().reset_index()
            ledgers.append(rows.assign(asset=asset, asset_class=asset_class, fast=fast, variant=variant))
            if estimates:
                fits.extend({"asset": asset, "fast": fast, "variant": variant, **row}
                            for row in estimates)
    monthly = pd.concat(ledgers, ignore_index=True)
    monthly["disagreement"] = monthly.state.isin(["correction", "rebound"])
    monthly["turning_return"] = monthly.strategy_return.where(monthly.disagreement, 0)
    monthly["agreeing_return"] = monthly.strategy_return.where(~monthly.disagreement, 0)
    metrics, portfolio_rows = [], []
    for (fast, variant), group in monthly.groupby(["fast", "variant"]):
        columns = ["strategy_return", "turning_return", "agreeing_return", "disagreement"]
        values = pd.concat([equal_class(group, key).rename(key) for key in columns], axis=1).dropna()
        if values.empty:
            continue
        std = values.strategy_return.std(ddof=1) * np.sqrt(12)
        for key in columns[:3]:
            values[key + "_full_sample_10pct"] = values[key] * .10 / std if std else np.nan
        # Gross target changes include universe entries/exits and class reweighting.
        # Initial formation and contract rolls are outside this monthly measure.
        active = group.groupby(["month", "asset_class"]).asset.transform("size")
        targets = group.assign(target=group.weight / (len(CLASSES) * active))
        weights = targets.pivot(index="month", columns="asset", values="target")
        weights = weights.reindex(values.index).fillna(0)
        values["target_turnover"] = weights.diff().abs().sum(axis=1, min_count=1)
        portfolio_rows.append(values.assign(fast=fast, variant=variant))
        for period, (start, end) in PERIODS.items():
            subset = values.loc[start:end]
            r = subset.strategy_return
            if len(r) < 2:
                continue
            annual = r.mean() * 12
            vol = r.std(ddof=1) * np.sqrt(12)
            wealth = (1 + r).cumprod()
            metrics.append(dict(fast=fast, variant=variant, period=period, months=len(r),
                                annual_excess=annual, volatility=vol, sharpe=annual / vol if vol else None,
                                target_turnover_annual=12 * subset.target_turnover.mean(),
                                drawdown=(1 - wealth / wealth.cummax().clip(lower=1)).max(),
                                turning_10pct_annual=12 * subset.turning_return_full_sample_10pct.mean(),
                                agreeing_10pct_annual=12 * subset.agreeing_return_full_sample_10pct.mean()))
    static = monthly.loc[(monthly.fast == 1) & (monthly.variant == "static12")].copy()
    static["year"] = static.month.dt.year
    years = []
    for (asset, year), group in static.groupby(["asset", "year"]):
        if len(group) == 12:
            group = group.copy()
            years.append(dict(asset=asset, year=year, asset_class=group.asset_class.iloc[0],
                              disagreements=group.disagreement.sum(), **summary(group)))
    portfolio = pd.concat(portfolio_rows)
    static_portfolio = portfolio.loc[(portfolio.fast == 1) & (portfolio.variant == "static12")]
    aggregate = pd.DataFrame({
        "disagreements": static_portfolio.disagreement.groupby(lambda m: m.year).sum(),
        "annual_return": (1 + static_portfolio.strategy_return_full_sample_10pct).groupby(
            lambda m: m.year).prod() - 1,
    })
    reg = aggregate.drop(index=2020, errors="ignore").dropna()
    regression = {}
    if len(reg) > 2 and reg.disagreements.nunique() > 1:
        slope, intercept = np.polyfit(reg.disagreements, reg.annual_return, 1)
        regression = dict(years=len(reg), slope=float(slope), intercept=float(intercept),
                          r_squared=float(reg.disagreements.corr(reg.annual_return)**2))
    output.mkdir(parents=True, exist_ok=True)
    monthly.to_csv(output / "assets-monthly.csv.gz", index=False, compression={"method": "gzip", "mtime": 0})
    portfolio.to_csv(output / "portfolio-monthly.csv", index_label="month")
    pd.DataFrame(fits).to_csv(output / "fit-weights.csv", index=False)
    pd.DataFrame(metrics).to_csv(output / "portfolio-metrics.csv", index=False)
    pd.DataFrame(years).to_csv(output / "asset-years.csv", index=False)
    aggregate.to_csv(output / "portfolio-years.csv", index_label="year")
    return regression


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("panel", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    frame = load_panel(args.panel)
    regression = reproduce(frame, args.output)
    meta = {"input_sha256": sha(args.panel), "records": len(frame), "asset_classes": CLASSES, "universe_sha256": sha(Path(__file__).with_name("universe.csv")),
            "input_provenance": "caller-supplied; independently verify Barchart source and vintages",
            "regression_ex_2020": regression}
    (args.output / "manifest.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
