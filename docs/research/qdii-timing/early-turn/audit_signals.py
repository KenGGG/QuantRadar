"""Post-seal audit of event detection and future-tail independence."""
import json
from pathlib import Path

import pandas as pd

import study

ROOT = Path(__file__).resolve().parent
HORIZON = 63


def audit():
    seal = json.loads((study.OUTPUT / "seal.json").read_text(encoding="utf-8"))
    assert seal["inputs"] == study.signatures()
    oracle = pd.read_csv(ROOT / "oracle-events.csv", parse_dates=["pivot", "confirmed"])
    rows, totals = [], []
    cases = 0
    for name in study.SYMBOLS:
        prices = study.frame(study.price_path(name))
        events = oracle[(oracle["index"] == name) & (oracle["pivot"] >= pd.Timestamp(study.FINAL))]
        dates = prices.index
        for rule in dict.fromkeys((seal["diagnostic"], seal["selected"], "daily20", "monthly20")):
            prepared = study.prepare(prices, prices, rule, proxy=True)
            for cutoff in ("2000-09-29", "2008-10-31", "2019-12-31", "2020-03-31", "2022-06-30", "2023-04-28"):
                past = prices.loc[:cutoff]
                prefix = study.prepare(past, past, rule, proxy=True)
                pd.testing.assert_series_equal(prepared.target.loc[:cutoff], prefix.target)
                altered = prices.copy()
                altered.loc[altered.index > cutoff, "close"] *= 0.61
                rerun = study.prepare(altered, altered, rule, proxy=True)
                pd.testing.assert_series_equal(prepared.target.loc[:cutoff], rerun.target.loc[:cutoff])
                cases += 2
            changed = prepared.target.diff().fillna(0)
            transitions = prepared.loc[(changed != 0) & (prepared.source >= study.FINAL), ["source"]].copy()
            transitions["event"] = changed.loc[transitions.index].map(lambda x: "trough" if x > 0 else "peak")
            unused = set(transitions.index)
            for event in events.itertuples():
                pivot_pos = dates.get_loc(event.pivot)
                eligible = [(abs(dates.get_loc(s) - pivot_pos), s, exec_day)
                            for exec_day, s, kind in transitions.itertuples()
                            if exec_day in unused and kind == event.event
                            and abs(dates.get_loc(s) - pivot_pos) <= HORIZON]
                signal, lead_pivot, lead_confirm = None, None, None
                if eligible:
                    _, signal, exec_day = min(eligible)
                    unused.remove(exec_day)
                    lead_pivot = int(pivot_pos - dates.get_loc(signal))
                    lead_confirm = int(dates.get_loc(event.confirmed) - dates.get_loc(signal))
                rows.append(dict(index=name, rule=rule, event=event.event, pivot=event.pivot,
                                 confirmation=event.confirmed, signal=signal,
                                 lead_vs_pivot_sessions=lead_pivot, lead_vs_confirm_sessions=lead_confirm))
            totals.append(dict(index=name, rule=rule, events=len(events), transitions=len(transitions),
                               matched=len(transitions) - len(unused), unmatched=len(unused)))
    pd.DataFrame(rows).to_csv(study.OUTPUT / "event-matches.csv", index=False)
    pd.DataFrame(totals).to_csv(study.OUTPUT / "event-counts.csv", index=False)
    print(f"{cases} prefix/future-tail checks passed")


if __name__ == "__main__":
    audit()

