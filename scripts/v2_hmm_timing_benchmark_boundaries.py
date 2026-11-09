"""Scan candidate opening benchmarks against the frozen 2016 year-end close.

Matching a rounded return after scanning many dates and fields does not
identify the authors' inputs. Candidate starts outside the stated validation
boundary are diagnostic and do not change any strategy windows.
"""

import json
from pathlib import Path

import pandas as pd

EVIDENCE = Path(__file__).resolve().parents[1] / "var/quantradar2/research/hmm-papers"
END_DATE = "2016-12-30"
PRICE_FIELDS = ["open", "high", "low", "close"]
MARKETS = (("CSI300", "2005-01-04", "2014-01-01", 43.95),
           ("SP500", "2000-01-03", "2007-01-01", 140.27))


def scan_window(bars, end_close, target):
    returns = ((end_close / bars[PRICE_FIELDS] - 1) * 100).stack()
    gap = (returns - target).abs()
    return {
        "first_date": bars.index[0],
        "last_date": bars.index[-1],
        "candidates_tested": len(gap),
        "display_matches": int((gap < 0.005).sum()),
        "within_half_point": int((gap <= 0.5).sum()),
        "nearest": [
            {"date": date, "field": field, "price": bars.loc[date, field],
             "return_pct": returns.loc[(date, field)]}
            for date, field in gap.nsmallest(3).index
        ],
    }


def market_result(market, scan_start, validation_start, target):
    bars = pd.read_csv(EVIDENCE / "timing-inputs-v1" / f"{market}.csv", index_col="date")
    bars = bars.loc[scan_start:END_DATE]
    end_close = bars.loc[END_DATE, "close"]
    training = bars.loc[bars.index < validation_start]
    validation = bars.loc[bars.index >= validation_start]
    result = {
        "end_date": END_DATE,
        "end_close": end_close,
        "target_pct": target,
        "implied_start": end_close / (1 + target / 100),
        "training": scan_window(training, end_close, target),
        "validation": scan_window(validation, end_close, target),
    }
    if market == "CSI300":
        row = bars.iloc[-782]
        result["782_session_start"] = {
            "date": row.name,
            "returns": {field: (end_close / row[field] - 1) * 100 for field in PRICE_FIELDS},
        }
    return result


def main():
    result = {market: market_result(market, first, start, target)
              for market, first, start, target in MARKETS}
    output = EVIDENCE / "TIMING_BENCHMARK_BOUNDARY_CANDIDATES.json"
    output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
