"""Measure each documented rights issue against independently replayed v3 cash flows."""
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd


BASE = Path(__file__).resolve().parents[1] / "var/quantradar2/research/hmm-papers"
ISSUES = (
    ("000589.XSHE", "2011-01-10", "2011-01-11", "2011-01-17", "2011-01-19", "2011-01-31", 30, 686),
    ("600755.XSHG", "2014-06-26", "2014-06-27", "2014-07-03", "2014-07-07", "2014-07-16", 28, 419),
)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def verify(path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f"Changed frozen artifact: {path}")


def main():
    run = BASE / "native-run-v3"
    prepared = BASE / "native-prepared-v2"
    hashes = read_json(run / "DONE.json")["files"]
    for name in ("request.json", "daily_records.csv", "daily_positions.csv", "trades.csv", "dividend_split_events.csv"):
        verify(run / name, hashes[name])
    manifest = prepared / "manifest.json"
    verify(manifest, read_json(run / "request.json")["snapshot_sha256"])
    market_hashes = read_json(manifest)["files"]
    for name in ("dataset.json", "corporate-actions.json"):
        verify(prepared / name, market_hashes[name])
    calendar = read_json(prepared / "dataset.json")["calendar"]
    actions = {row["symbol"]: row["events"] for row in read_json(prepared / "corporate-actions.json")["rows"]}
    daily = pd.read_csv(run / "daily_records.csv").set_index("date")
    daily.index = daily.index.str[:10]
    positions = pd.read_csv(run / "daily_positions.csv")
    fills = pd.read_csv(run / "trades.csv")
    dividends = pd.read_csv(run / "dividend_split_events.csv")
    summaries = []
    ledger = []
    for symbol, record, payment, deadline, ex_date, listing, percent, price_cents in ISSUES:
        qmt_symbol = symbol.replace(".XSHE", ".SZ").replace(".XSHG", ".SH")
        action, = [event for event in actions[qmt_symbol] if event["date"] == ex_date and event["allot_num"]]
        if round(action["allot_num"] * 100) != percent or round(action["allot_price"] * 100) != price_cents:
            raise ValueError(f"Conflicting QMT rights terms for {symbol}")
        held, = positions.loc[(positions.code == symbol) & positions.date.str.startswith(record), "amount"]
        shares, remainder = divmod(int(held) * percent, 100)
        if remainder or not shares or not record < payment <= deadline < ex_date <= listing:
            raise ValueError(f"Unsupported entitlement for {symbol}")
        debit = shares * price_cents / 100
        quote_path = f"market/{symbol}.npz"
        verify(prepared / quote_path, market_hashes[quote_path])
        with np.load(prepared / quote_path) as archive:
            quotes = archive["values"]
        cash = float(daily.at[record, "cash"]) - debit
        minimum_cash = cash
        first_cash_shortfall = payment if cash < 0 else None
        for day in daily.loc[payment:listing].index:
            day_dividends = dividends.loc[dividends.strategy_time.str.startswith(day), "cash_in"]
            cash += float(day_dividends.sum())
            for _, fill in fills[fills["时间"].str.startswith(day)].iterrows():
                amount = float(fill["金额"])
                cash += (amount if fill["方向"] == "卖出" else -amount) - float(fill["cost"])
                minimum_cash = min(minimum_cash, cash)
            if abs(cash + debit - daily.at[day, "cash"]) > 0.00001:
                raise ValueError(f"Cash reconciliation failed for {symbol} on {day}")
            if first_cash_shortfall is None and minimum_cash < 0:
                first_cash_shortfall = day
            close = float(quotes[calendar.index(day), 3])
            subscribed_value = debit if day < ex_date else shares * close
            nav_delta = subscribed_value - debit
            ledger.append({
                "symbol": symbol, "date": day, "cash": cash,
                "pending_shares": shares if day < listing else 0,
                "listed_shares": shares if day == listing else 0,
                "subscription_value": subscribed_value,
                "baseline_nav": float(daily.at[day, "total_value"]),
                "nav_delta": nav_delta,
            })
        summaries.append({"symbol": symbol, "record_holding": int(held), "subscription_shares": shares,
                          "payment_cny": debit, "minimum_replayed_cash": minimum_cash,
                          "first_cash_shortfall": first_cash_shortfall,
                          "listing_close_nav_delta": ledger[-1]["nav_delta"]})
    result = {
        "baseline": "native-run-v3",
        "scope": "Independent per-issue sensitivity, first payment day before open, frozen fills through listing close",
        "valuation": "Pending shares at cost before ex-date, then raw QMT closing price",
        "strict_reproduction_accepted": False,
        "issues": summaries,
    }
    out = BASE / "h05-rights-diagnostic-v1"
    out.mkdir(exist_ok=True)
    pd.DataFrame(ledger).to_csv(out / "daily.csv", index=False)
    (out / "result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
