"""Independent monthly pivot/confirmation oracle for retrospective review."""
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
FINAL = "2020-01-01"
LAST_COMPLETE = "2026-10-31"


def monthly_reversals(closes):
    closed = closes.loc[:LAST_COMPLETE]
    monthly = closed.groupby(closed.index.to_period("M")).last()
    dates = closed.groupby(closed.index.to_period("M")).apply(lambda x: x.index[-1])
    anchor, extreme = dates.iloc[0], monthly.iloc[0]
    bull = True
    for month, value in monthly.iloc[1:].items():
        date = dates.loc[month]
        if (bull and value > extreme) or (not bull and value < extreme):
            anchor, extreme = date, value
            continue
        change = (value - extreme) / extreme
        if (bull and change <= -.20) or (not bull and change >= .20):
            yield {"event": "peak" if bull else "trough", "pivot": anchor,
                   "confirmed": date, "pivot_close": extreme, "confirmation_close": value}
            bull = not bull
            anchor, extreme = date, value


def main():
    rows = []
    for name in ("spx", "ndx"):
        src = ROOT.parent / "monthly-yahoo" / f"{name}-yahoo.csv"
        closes = pd.read_csv(src, parse_dates=["date"]).set_index("date").close
        events = list(monthly_reversals(closes))
        assert all(row["pivot"] < row["confirmed"] for row in events)
        print(name, len(events), "raw reversals")
        rows.extend({"index": name, **row} for row in events)
    pd.DataFrame(rows).to_csv(ROOT / "oracle-events.csv", index=False)


if __name__ == "__main__":
    main()
