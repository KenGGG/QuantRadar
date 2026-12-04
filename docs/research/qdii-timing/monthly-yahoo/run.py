"""Compare completed-month and daily bear:20 using frozen Yahoo and ETF prices."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import pandas as pd

STUDY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(STUDY))
from loop import account_inputs, frame, metrics, portfolio, simulate

STOP = pd.Timestamp("2026-11-06")
LAST_COMPLETE = pd.Timestamp("2026-10-31")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def yahoo(paths, ticker):
    pieces = []
    for path in paths:
        r = json.loads(path.read_bytes())["chart"]["result"][0]
        if r["meta"]["symbol"] != ticker or r["meta"]["dataGranularity"] != "1d":
            raise ValueError(f"Wrong ticker or frequency: {path}")
        date = pd.to_datetime(r["timestamp"], unit="s", utc=True)
        date = date.tz_convert("America/New_York").tz_localize(None).normalize()
        pieces.append(pd.Series(r["indicators"]["quote"][0]["close"], index=date))
    s = pd.concat(pieces).dropna().sort_index().loc[:STOP]
    if not s.index.is_unique or (s <= 0).any():
        raise ValueError(f"Invalid Yahoo prices: {ticker}")
    if not (s.groupby(s.index.to_period("M")).size().index
            .equals(pd.period_range(s.index.min(), s.index.max(), freq="M"))):
        raise ValueError(f"Missing months: {ticker}")
    return s.rename("close").to_frame()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, default=STUDY.parents[2] / "var")
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    assets, manifest, switches = {}, {}, []
    for code, slug, ticker in [("513500", "spx", "^GSPC"), ("513100", "ndx", "^NDX")]:
        paths = sorted(args.raw.glob(f"qdii-yahoo-{slug}-????.json"))
        daily = yahoo(paths, ticker)
        etf_path = STUDY / "data" / f"{code}.csv"
        etf = frame(etf_path).loc[:STOP]
        monthly = daily.loc[:LAST_COMPLETE].groupby(daily.loc[:LAST_COMPLETE].index.to_period("M")).tail(1)
        inputs = {
            "hold": account_inputs(daily, etf, "hold"),
            "daily20": account_inputs(daily, etf, "bear:20"),
            "monthly20": account_inputs(monthly, etf, "bear:20"),
        }
        for mode, x in inputs.items():
            if not (x.source < x.index).all():
                raise AssertionError(f"Noncausal mapping: {code}/{mode}")
            if mode == "hold":
                continue
            changes = x.target.ne(x.target.shift()).iloc[1:]
            for date, row in x.loc[changes[changes].index].iterrows():
                switches.append(dict(asset=code, rule=mode, session=date,
                                     us_confirmation=row.source, target=row.target))
        assets[code] = inputs
        manifest[code] = dict(ticker=ticker, yahoo_start=str(daily.index[0].date()),
                              yahoo_end=str(daily.index[-1].date()), yahoo_rows=len(daily),
                              etf_path=etf_path.name, etf_sha256=digest(etf_path),
                              source={p.name: digest(p) for p in paths})
        daily.to_csv(args.output / f"{slug}-yahoo.csv", index_label="date")
    rows, ledgers = [], []
    common_start = max(m["hold"].index[0] for m in assets.values())
    windows = {
        "full": (None, STOP),
        "common": (common_start, STOP),
        "2020+": (pd.Timestamp("2020-01-01"), STOP),
        "covid": (pd.Timestamp("2020-01-01"), pd.Timestamp("2020-12-31")),
        "rate_shock": (pd.Timestamp("2022-01-01"), pd.Timestamp("2022-12-31")),
        "2023+": (pd.Timestamp("2023-01-01"), STOP),
    }
    for year in range(2015, 2024):
        windows[f"roll_{year}_{year + 2}"] = (pd.Timestamp(year, 1, 1), pd.Timestamp(year + 2, 12, 31))
    for window, (start, end) in windows.items():
        for cost in (0, .001, .0025, .005):
            for rule in ("hold", "daily20", "monthly20"):
                pair = {}
                for code, inputs in assets.items():
                    x = inputs[rule].loc[start:end]
                    ledger = simulate(x, cost)
                    rows.append(dict(asset=code, rule=rule, window=window, cost=cost, **metrics(ledger)))
                    if window in ("full", "2020+") and cost == .001:
                        ledgers.append(ledger.assign(asset=code, rule=rule, window=window))
                    pair[code] = x
                boundary = max(x.index[0] for x in pair.values())
                a, b = (simulate(x.loc[boundary:], cost) for x in pair.values())
                result = portfolio(a, b)
                rows.append(dict(asset="portfolio", rule=rule, window=window, cost=cost, **metrics(result)))
                if window in ("full", "2020+") and cost == .001:
                    ledgers.append(result.assign(asset="portfolio", rule=rule, window=window))
    pd.DataFrame(rows).to_csv(args.output / "metrics.csv", index=False)
    pd.DataFrame(switches).to_csv(args.output / "switches.csv", index=False)
    pd.concat(ledgers).to_csv(args.output / "ledger.csv.gz", compression={"method": "gzip", "mtime": 0})
    (args.output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    main()
