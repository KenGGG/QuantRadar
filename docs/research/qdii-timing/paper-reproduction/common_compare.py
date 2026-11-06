"""Common-sample, common-cash comparison of paper mechanisms on price proxies."""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "common-metrics.csv")
    args = parser.parse_args()
    bbt = pd.read_csv(ROOT / "bbt/results/monthly.csv.gz", index_col=0, dtype={"asset": str})
    records = []
    for asset in ("spx", "ndx"):
        b = bbt[(bbt.asset == asset) & (bbt.fast == 2)]
        signals = b.pivot(columns="variant", values="weight")
        excess = b[b.variant == "static12"].r
        base = pd.read_csv(ROOT / f"baselines/{asset}_price_zero_cash.csv", index_col="month")
        account = signals.join(base[["market", "faber_weight"]]).join(excess.rename("excess"))
        account = account.dropna(subset=["printed", "rebound_sign", "static12", "faber_weight"])
        cash = account.market - account.excess
        weights = dict(hold=pd.Series(1.0, index=account.index), faber10=account.faber_weight,
                       slow12=account.static12, bbt_printed=account.printed,
                       bbt_rebound_sign=account.rebound_sign)
        for name, weight in weights.items():
            excess = account.excess * weight
            total = cash + excess
            wealth = (1 + total).cumprod()
            annualized_vol = excess.std(ddof=1) * np.sqrt(12)
            records.append(dict(asset=asset, method=name, first=total.index[0], last=total.index[-1],
                                months=len(total), cagr=wealth.iloc[-1]**(12/len(total))-1,
                                drawdown=(1-wealth/wealth.cummax().clip(lower=1)).max(),
                                excess_sharpe=12*excess.mean()/annualized_vol,
                                mean_exposure=weight.mean()))
    pd.DataFrame(records).to_csv(args.output, index=False)


if __name__ == "__main__":
    main()
