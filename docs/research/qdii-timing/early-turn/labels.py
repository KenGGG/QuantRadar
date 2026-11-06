"""Reconstruct chart-style bull intervals and summarize retrospective snapshots."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "monthly-yahoo"
LAST_MONTH = "2026-10-31"
FINAL = "2020-01-01"
PHASES = {
    "pre_start_3m": ("trough", -3),
    "pre_start_1m": ("trough", -1),
    "early_1m": ("trough", 1),
    "early_3m": ("trough", 3),
    "pre_end_3m": ("peak", -3),
    "pre_end_1m": ("peak", -1),
}


def month_close(daily):
    daily = daily.loc[:LAST_MONTH]
    return daily.groupby(daily.index.to_period("M")).tail(1)


def intervals(index, close):
    """Return bull intervals and the as-of monthly state before visual merges."""
    bull = True
    pivot = extreme = close.index[0]
    confirmed = pd.NaT
    rows, states = [], []
    for day, price in close.items():
        relative = (price - close[extreme]) / close[extreme]
        if (bull and relative > 0) or (not bull and relative < 0):
            extreme = day
        elif bull and relative <= -.20:
            rows.append(bull_row(index, close, pivot, confirmed, extreme, day))
            bull, pivot, extreme = False, extreme, day
        elif not bull and relative >= .20:
            bull, pivot, confirmed, extreme = True, extreme, day, day
        states.append("bull" if bull else "bear")
    if bull:
        rows.append(bull_row(index, close, pivot, confirmed, extreme, pd.NaT))
    return rows, pd.Series(states, index=close.index, name="causal_state")


def bull_row(index, close, trough, bull_confirm, high, bear_confirm):
    ongoing = pd.isna(bear_confirm)
    left = pd.isna(bull_confirm)
    end = close.index[-1] if ongoing else high
    months = max(1, int(np.floor((end - trough).days / 30.4375 + .5)))
    merged = not ongoing and not left and months < 6
    return dict(
        index=index, episode=f"{index}:{trough.date()}",
        trough=trough, bull_confirm=bull_confirm,
        peak=pd.NaT if ongoing else high,
        high_so_far=high, bear_confirm=bear_confirm,
        trough_label_maturity=bull_confirm, peak_label_maturity=bear_confirm,
        episode_label_maturity=bear_confirm, chart_end=end,
        left_censored=left, ongoing=ongoing,
        chart_kept=not merged, merged_short_bull=merged,
        chart_months=months, chart_simple_return=close[end] / close[trough] - 1,
        high_return=close[high] / close[trough] - 1,
    )


def feature_frame(daily, monthly):
    """All values use only observations through the row date."""
    out = pd.DataFrame(index=monthly.index)
    for months in (1, 3, 6, 12):
        out[f"return_{months}m"] = monthly.pct_change(months)
    out["drawdown_12m"] = monthly / monthly.rolling(12).max() - 1
    out["rebound_3m"] = monthly / monthly.rolling(3).min() - 1
    out["ma200_distance"] = (daily / daily.rolling(200).mean() - 1).reindex(monthly.index)
    out["volatility_63d"] = (daily.pct_change().rolling(63).std() * np.sqrt(252)).reindex(monthly.index)
    return out


def snapshots(labels, features, state):
    dates = features.index
    forbidden = {"development": set(), "sealed_description": set()}
    for row in labels:
        for col in ("trough", "peak"):
            p = row[col]
            if pd.notna(p):
                loc = dates.get_loc(p)
                around = dates[max(0, loc - 3):loc + 4]
                forbidden["sealed_description"].update(around)
                maturity = row[f"{col}_label_maturity"]
                if pd.notna(maturity) and maturity < pd.Timestamp(FINAL):
                    forbidden["development"].update(around)
    background = features.dropna()
    rows = []
    for episode in labels:
        if episode["ongoing"] or episode["left_censored"]:
            continue
        maturity = episode["episode_label_maturity"]
        partition = "development" if maturity < pd.Timestamp(FINAL) else "sealed_description"
        for phase, (field, offset) in PHASES.items():
            anchor = episode[field]
            loc = dates.get_loc(anchor) + offset
            if not 0 <= loc < len(dates):
                continue
            day = dates[loc]
            if phase.startswith("early") and day >= episode["peak"]:
                continue
            if phase.startswith("pre_end") and day <= episode["trough"]:
                continue
            if features.loc[day].isna().any():
                continue
            # A control is descriptive only. It uses the same causal state,
            # same partition, and a nearby date away from known pivots.
            month_gap = ((background.index.year - day.year) * 12
                         + background.index.month - day.month)
            eligible = background.loc[
                (state.reindex(background.index) == state[day])
                & (np.abs(month_gap) <= 60)
                & ~background.index.isin(forbidden[partition])
                & ((background.index < pd.Timestamp(FINAL)) == (partition == "development"))
            ]
            control = min(eligible.index, key=lambda x: (abs(x - day), x)) if len(eligible) else pd.NaT
            common = dict(index=episode["index"], episode=episode["episode"], phase=phase,
                          chart_kept=episode["chart_kept"], partition=partition,
                          maturity=maturity, causal_state=state[day], event_date=day, control_date=control)
            rows.append(dict(**common, kind="event", date=day, **features.loc[day].to_dict()))
            if pd.notna(control):
                rows.append(dict(**common, kind="control", date=control, **features.loc[control].to_dict()))
    return rows


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--data", type=Path, default=DATA)
    cli.add_argument("--output", type=Path, default=HERE)
    args = cli.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    labels, observations, states, inputs = [], [], [], {}
    for index in ("spx", "ndx"):
        path = args.data / f"{index}-yahoo.csv"
        daily = pd.read_csv(path, parse_dates=["date"]).set_index("date").close
        if not daily.index.is_monotonic_increasing or not daily.index.is_unique or not (daily > 0).all():
            raise ValueError(f"Invalid frozen close data: {path}")
        monthly = month_close(daily)
        expected = pd.period_range(monthly.index.min(), monthly.index.max(), freq="M")
        if not monthly.index.to_period("M").equals(expected) or expected[-1] != pd.Period(LAST_MONTH, "M"):
            raise ValueError(f"Missing frozen monthly data: {path}")
        intervals_, state = intervals(index, monthly)
        features = feature_frame(daily, monthly)
        labels.extend(intervals_)
        observations.extend(snapshots(intervals_, features, state))
        states.append(features.assign(index=index, close=monthly, causal_state=state))
        inputs[index] = dict(file=path.name, sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                             days=len(daily), completed_months=len(monthly))
    pd.DataFrame(labels).to_csv(args.output / "bull_labels.csv", index=False)
    detail = pd.DataFrame(observations)
    detail.to_csv(args.output / "phase_features.csv", index=False)
    pd.concat(states).to_csv(args.output / "monthly_features.csv", index_label="date")
    paired = detail.loc[detail.control_date.notna() & detail.chart_kept]
    keys = ["index", "partition", "phase", "kind"]
    columns = [c for c in states[0].columns if c not in ("index", "close", "causal_state")]
    grouped = paired.groupby(keys)
    summary = grouped[columns].median().join(grouped.size().rename("count"))
    summary.to_csv(args.output / "phase_summary.csv")
    (args.output / "label_manifest.json").write_text(
        json.dumps(dict(last_complete=LAST_MONTH, cutoff=FINAL, inputs=inputs), indent=2) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
