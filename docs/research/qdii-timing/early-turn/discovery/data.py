"""Frozen price features, horizon labels and retrospective event-phase library."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
FROZEN = ROOT.parents[1] / "monthly-yahoo"
EVENTS = ROOT.parent / "bull_labels.csv"
PHASES = ROOT.parent / "phase_features.csv"
DEV_CUTOFF = pd.Timestamp("2020-01-01")
HORIZONS = {"3m": 63, "6m": 126, "12m": 252}
INDEXES = ("spx", "ndx")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def close_path(index):
    if index not in INDEXES:
        raise ValueError(f"Unsupported index {index}")
    return FROZEN / f"{index}-yahoo.csv"


def causal_features(close):
    """Features at t use t and earlier US closes only."""
    out = close.rename("close").to_frame()
    returns = close.pct_change(fill_method=None)
    for n in (5, 10, 21, 42, 63, 126, 252):
        out[f"ret_{n}"] = close.pct_change(n, fill_method=None)
    for n in (21, 63, 126, 252):
        window = close.rolling(n)
        high, low = window.max(), window.min()
        out[f"drawdown_{n}"] = close / high - 1
        out[f"rebound_{n}"] = close / low - 1
        out[f"range_pos_{n}"] = (close - low) / (high - low).replace(0, np.nan)
    for n in (20, 50, 100, 200):
        ma = close.rolling(n).mean()
        out[f"ma{n}_distance"] = close / ma - 1
        out[f"ma{n}_slope_10"] = ma.pct_change(10, fill_method=None)
    for n in (10, 21, 63):
        out[f"vol_{n}"] = returns.rolling(n).std() * np.sqrt(252)
    out["vol_ratio_10_63"] = out.vol_10 / out.vol_63.replace(0, np.nan)
    out["vol_ratio_21_63"] = out.vol_21 / out.vol_63.replace(0, np.nan)
    out["positive_share_21"] = returns.gt(0).where(returns.notna()).rolling(21).mean()
    out["tail_loss_63"] = returns.rolling(63).min()
    out["efficiency_21"] = out.ret_21.abs() / returns.abs().rolling(21).sum().replace(0, np.nan)
    out["acceleration_21"] = out.ret_21 - out.ret_21.shift(21)
    return out


def horizon_labels(close):
    """Use the next 63/126/252 observed sessions. Unmatured tails remain missing."""
    out = pd.DataFrame(index=close.index)
    sessions = close.index.to_series()
    for tag, n in HORIZONS.items():
        out[f"ret_fwd_{tag}"] = close.shift(-n) / close - 1
        out[f"down_fwd_{tag}"] = (close.rolling(n).min().shift(-n) / close - 1).clip(upper=0)
        out[f"mature_{tag}"] = sessions.shift(-n)
    return out


def load_index(index):
    raw = pd.read_csv(close_path(index), parse_dates=["date"]).set_index("date").close
    if not raw.index.is_unique or not raw.index.is_monotonic_increasing:
        raise ValueError(f"Invalid date order for {index}")
    if not np.isfinite(raw).all() or not raw.gt(0).all():
        raise ValueError(f"Invalid prices for {index}")
    return causal_features(raw).join(horizon_labels(raw))


def bear_rows(bulls, panel):
    """Bear gaps between the frozen original ±20% bull intervals."""
    rows = []
    for old, new in zip(bulls.itertuples(), bulls.iloc[1:].itertuples(), strict=False):
        if pd.isna(old.peak) or pd.isna(new.bull_confirm):
            continue
        rows.append(dict(index=old.index, direction="bear", start=old.peak, end=new.trough,
                         start_confirm=old.bear_confirm, end_confirm=new.bull_confirm,
                         maturity=new.bull_confirm, ongoing=False, chart_kept=pd.NA,
                         interval_return=panel.loc[new.trough, "close"] / panel.loc[old.peak, "close"] - 1))
    last = bulls.iloc[-1]
    if pd.notna(last.peak):
        rows.append(dict(index=last["index"], direction="bear", start=last.peak,
                         start_confirm=last.bear_confirm, ongoing=True, chart_kept=pd.NA))
    return rows


def event_library(panel, index):
    columns = ["trough", "peak", "bull_confirm", "bear_confirm", "episode_label_maturity"]
    bulls = pd.read_csv(EVENTS, parse_dates=columns)
    bulls = bulls.loc[bulls["index"].eq(index)]
    rows = [
        dict(index=index, direction="bull", start=row.trough, end=row.peak,
             start_confirm=row.bull_confirm, end_confirm=row.bear_confirm,
             maturity=row.episode_label_maturity, ongoing=row.ongoing,
             chart_kept=row.chart_kept, interval_return=row.high_return if not row.ongoing else np.nan)
        for row in bulls.itertuples()
    ]
    return pd.DataFrame(rows + bear_rows(bulls, panel)).sort_values("start")


def phase_objectives(panel, index):
    """Enrich prior event/control pairs with future objectives for description."""
    phases = pd.read_csv(PHASES, parse_dates=["date", "maturity"])
    pairs = phases.loc[phases["index"].eq(index) & phases.chart_kept
                       & phases.control_date.notna(),
                       ["episode", "phase", "kind", "date", "partition", "maturity"]]
    joined = pairs.join(panel.drop(columns="close"), on="date")
    joined.insert(0, "index", index)
    for tag in HORIZONS:
        horizon = f"mature_{tag}"
        crossed = joined.partition.eq("development") & joined[horizon].ge(DEV_CUTOFF)
        joined.loc[crossed, [horizon, f"ret_fwd_{tag}", f"down_fwd_{tag}"]] = None
    return joined


def summarize_phases(phases):
    rows = []
    metrics = ["ret_21", "drawdown_252", "rebound_63", "ma50_slope_10",
               "vol_ratio_10_63", "range_pos_63", "acceleration_21"]
    for (index, partition, phase), group in phases.groupby(["index", "partition", "phase"]):
        for tag in HORIZONS:
            names = [f"ret_fwd_{tag}", f"down_fwd_{tag}"]
            complete = group.dropna(subset=names)
            sizes = complete.groupby("episode").kind.transform("nunique")
            paired = complete.loc[sizes.eq(2)]
            for kind, matches in paired.groupby("kind"):
                rows.append(dict(index=index, partition=partition, phase=phase, kind=kind,
                                 horizon=tag, count=len(matches),
                                 future_return_median=matches[names[0]].median(),
                                 future_downside_median=matches[names[1]].median(),
                                 **matches[metrics].median().to_dict()))
    return pd.DataFrame(rows)


def audit(panel):
    close = panel.close
    checks = 0
    for cutoff in ("2000-08-31", "2008-10-31", "2019-12-31", "2023-03-31"):
        prefix = close.loc[:cutoff]
        expected = causal_features(prefix)
        pd.testing.assert_frame_equal(causal_features(close).loc[:cutoff], expected)
        altered = close.copy()
        altered.loc[altered.index > cutoff] *= 0.61
        pd.testing.assert_frame_equal(causal_features(altered).loc[:cutoff], expected)
        checks += 2
    for tag, n in HORIZONS.items():
        assert panel[f"mature_{tag}"].tail(n).isna().all()
        assert panel[f"ret_fwd_{tag}"].tail(n).isna().all()
        assert panel[f"down_fwd_{tag}"].tail(n).isna().all()
        for i in np.linspace(0, len(close) - n - 1, 73, dtype=int):
            sample = close.iloc[i + 1:i + n + 1]
            row = panel.iloc[i]
            assert row[f"mature_{tag}"] == sample.index[-1]
            assert np.isclose(row[f"ret_fwd_{tag}"], sample.iloc[-1] / row.close - 1)
            assert np.isclose(row[f"down_fwd_{tag}"], min(0.0, sample.min() / row.close - 1))
            checks += 1
    return checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT)
    parser.add_argument("--write-panels", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    library, phase_records, manifest = [], [], {}
    for index in INDEXES:
        panel = load_index(index)
        events = event_library(panel, index)
        library.append(events)
        phase_records.append(phase_objectives(panel, index))
        manifest[index] = {
            "source": str(close_path(index).relative_to(ROOT.parents[1])),
            "source_sha256": digest(close_path(index)),
            "rows": len(panel),
            "start": str(panel.index[0].date()),
            "end": str(panel.index[-1].date()),
            "feature_columns": list(causal_features(panel.close).columns[1:]),
            "mature_counts": {tag: int(panel[f"mature_{tag}"].notna().sum()) for tag in HORIZONS},
            "audit_checks": audit(panel),
            "bulls": int(events.direction.eq("bull").sum()),
            "bears": int(events.direction.eq("bear").sum()),
        }
        if args.write_panels:
            panel.to_csv(args.output / f"{index}-panel.csv.gz", index_label="date",
                         compression={"method": "gzip", "mtime": 0})
    pd.concat(library).to_csv(args.output / "event-library.csv", index=False)
    phases = pd.concat(phase_records)
    phases.to_csv(args.output / "phase-objectives.csv", index=False)
    summarize_phases(phases).to_csv(args.output / "phase-objectives-summary.csv", index=False)
    manifest["prior_phase_sha256"] = digest(PHASES)
    manifest["prior_bull_label_sha256"] = digest(EVENTS)
    manifest["event_library_sha256"] = digest(args.output / "event-library.csv")
    (args.output / "data-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
