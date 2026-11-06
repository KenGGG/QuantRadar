"""Descriptive QDII cross-section. Same-label NAV comparisons are hindsight."""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from decision import FUNDS
from loop import frame


def screen(data):
    fx = frame(data / "usdcny.csv").close
    indices = {name: frame(data / f"{name}.csv").close for name in set(FUNDS.values())}
    rows = []
    for code, index in FUNDS.items():
        path = data / f"{code}.csv"
        if not path.exists():
            continue
        etf = frame(path)
        paired = etf[["close", "nav"]].dropna().loc[lambda x: x.nav > 0]
        premium = (paired.close / paired.nav - 1).tail(250)
        # Match valuation dates and compare returns between common observations.
        # This is not the fund contract's timestamp-aligned total-return index.
        benchmark = indices[index].mul(fx).rename("index_price_rmb")
        common = pd.concat([etf.cumulative_nav, benchmark], axis=1).dropna()
        delta = common.pct_change().dropna().tail(250).eval("cumulative_nav - index_price_rmb")
        rows.append({
            "fund": code, "index": index, "first_trade": etf.index[0].date(),
            "last_trade": etf.index[-1].date(),
            "median_turnover_cny_20d": etf.amount.tail(20).median(),
            "hindsight_premium_samples": len(premium),
            "hindsight_premium_through": premium.index[-1].date() if len(premium) else None,
            "hindsight_premium_median": premium.median() if len(premium) else None,
            "hindsight_premium_p90": premium.quantile(.90) if len(premium) else None,
            "hindsight_premium_above_2pct_fraction": (premium > .02).mean() if len(premium) else None,
            "noncontract_tracking_samples": len(delta),
            "noncontract_tracking_through": delta.index[-1].date() if len(delta) else None,
            "noncontract_tracking_volatility_proxy": delta.std(ddof=1) * np.sqrt(252) if len(delta) >= 30 else None,
        })
    return pd.DataFrame(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path(__file__).parent / "data")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    screen(args.data).to_csv(args.output, index=False)


if __name__ == "__main__":
    main()
