"""Post-selection regime and trading diagnostics. These outputs never select rules."""
from collections import deque
from pathlib import Path

import numpy as np
import pandas as pd

from data import load_index

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results"
MATCH_SESSIONS = 63


def realized_losses(account):
    """Classify each reduction by realized FIFO cash P&L net of allocated fees."""
    lots = deque()
    previous = 0.0
    realized = []
    for date, row in account.iterrows():
        delta = row.shares - previous
        previous = row.shares
        if delta > 1e-10:
            lots.append([delta, row.adjusted_open + row.fee / delta])
        elif delta < -1e-10:
            sold, remaining, basis = -delta, -delta, 0.0
            while remaining > 1e-10:
                if not lots:
                    raise AssertionError("Sale without prior inventory")
                lot = lots[0]
                matched = min(remaining, lot[0])
                basis += matched * lot[1]
                remaining -= matched
                lot[0] -= matched
                if lot[0] <= 1e-10:
                    lots.popleft()
            net = sold * row.adjusted_open - row.fee
            realized.append((date, net / basis - 1))
    return realized


def diagnose():
    book = pd.read_csv(OUT / "daily.csv.gz", parse_dates=["date", "source"], low_memory=False)
    events = pd.read_csv(ROOT / "event-library.csv", parse_dates=["start", "end", "maturity"])
    indexes = {name: load_index(name).index for name in book["index"].unique()}
    metrics, matches, sales = [], [], []
    for (name, stage), cohort in book.groupby(["index", "stage"]):
        hold = cohort[cohort.rule == "hold"].set_index("date").nav
        eligible = events[
            (events["index"] == name) & (~events.ongoing) & events.maturity.notna()
            & (events.start >= hold.index.min()) & (events.end <= hold.index.max())
            & (events.maturity <= hold.index.max())
        ]
        pivots = events[(events["index"] == name) & events.end_confirm.notna()].copy()
        pivots = pivots[(pivots.end >= hold.index.min()) & (pivots.end <= hold.index.max())
                        & (pd.to_datetime(pivots.end_confirm) <= hold.index.max())]
        index = indexes[name]
        for rule, group in cohort.groupby("rule"):
            account = group.set_index("date").sort_index()
            assert account.index.equals(hold.index)
            trades = realized_losses(account)
            sales.extend(dict(index=name, stage=stage, rule=rule, date=d, net_return=r)
                         for d, r in trades)
            row = dict(index=name, stage=stage, rule=rule, reductions=len(trades),
                       losing_reductions=sum(r < -1e-10 for _, r in trades),
                       losing_reduction_rate=sum(r < -1e-10 for _, r in trades) / len(trades) if trades else None)
            for direction in ("bull", "bear"):
                segments = eligible[eligible.direction == direction]
                base = sum(np.log(hold[e.end] / hold[e.start]) for e in segments.itertuples())
                actual = sum(np.log(account.nav[e.end] / account.nav[e.start]) for e in segments.itertuples())
                row[f"{direction}_count"] = len(segments)
                rate = actual / base if abs(base) > 1e-12 else None
                row["bull_capture" if direction == "bull" else "bear_loss_avoided"] = (
                    rate if direction == "bull" or rate is None else 1 - rate
                )
            # Separately describe observed slices of retrospectively labelled regimes,
            # including a continuing bull whose final peak is not yet available.
            library = events[(events["index"] == name) & events.end.notna()]
            for direction in ("bull", "bear"):
                slices = [(max(e.start, hold.index.min()), min(e.end, hold.index.max()))
                          for e in library[library.direction == direction].itertuples()]
                slices = [(start, end) for start, end in slices if start < end]
                base = sum(np.log(hold[end] / hold[start]) for start, end in slices)
                actual = sum(np.log(account.nav[end] / account.nav[start]) for start, end in slices)
                row[f"{direction}_observed_slices"] = len(slices)
                rate = actual / base if abs(base) > 1e-12 else None
                row["bull_observed_capture" if direction == "bull" else "bear_observed_loss_avoided"] = (
                    rate if direction == "bull" or rate is None else 1 - rate
                )
            # Compare actual executed exposure changes except the stage-opening allocation.
            delta = account.executed_target.diff().fillna(0)
            changes = account.loc[account.trade & delta.ne(0), ["source"]].dropna().copy()
            changes["kind"] = np.where(delta.loc[changes.index] > 0, "trough", "peak")
            remaining = set(changes.index)
            for event in pivots.sort_values("end").itertuples():
                kind = "peak" if event.direction == "bull" else "trough"
                event_position = index.get_loc(event.end)
                candidates = [(abs(index.get_loc(s) - event_position), d, s)
                              for d, s, k in changes.itertuples()
                              if d in remaining and k == kind
                              and abs(index.get_loc(s) - event_position) <= MATCH_SESSIONS]
                signal = execution = lead = None
                if candidates:
                    _, execution, signal = min(candidates)
                    remaining.remove(execution)
                    lead = event_position - index.get_loc(signal)
                matches.append(dict(index=name, stage=stage, rule=rule, kind=kind, pivot=event.end,
                                    signal=signal, execution=execution, lead_sessions=lead))
            row.update(pivots=len(pivots), subsequent_changes=len(changes),
                       unmatched_changes=len(remaining), matched_changes=len(changes) - len(remaining))
            metrics.append(row)
    pd.DataFrame(metrics).to_csv(OUT / "regime-metrics.csv", index=False)
    pd.DataFrame(matches).to_csv(OUT / "pivot-matches.csv", index=False)
    pd.DataFrame(sales).to_csv(OUT / "realized-reductions.csv", index=False)
    print(len(metrics), "account diagnostics;", len(matches), "pivot comparisons;", len(sales), "reductions")


if __name__ == "__main__":
    diagnose()
