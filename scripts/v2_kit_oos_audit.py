"""Recompute the common post-availability window with fresh flat accounts and audit both windows."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
import v2_kit_comparison as experiment


def audit(directory, frames, dates):
    accounts = pd.read_csv(directory / "accounts.csv")
    details = pd.read_csv(directory / "paired.csv")
    ledgers = pd.read_csv(directory / "ledgers.csv")
    summary = pd.read_csv(directory / "summary.csv").set_index("model")
    expected = pd.MultiIndex.from_product([frames, dates[:-5]], names=["symbol", "signal_date"])
    for model in experiment.MODELS:
        scores = details[details.model == model].set_index(["symbol", "signal_date"])
        if not scores.index.is_unique or set(scores.index) != set(expected):
            raise ValueError("Unpaired evaluation dates")
        model_accounts = accounts[accounts.model == model]
        for symbol, frame in frames.items():
            prices = frame.set_index("date").loc[dates].close.to_numpy()
            pred = scores.loc[symbol].loc[dates[:-5]]
            np.testing.assert_array_equal(pred.target_date, dates[5:])
            np.testing.assert_allclose(pred.actual, prices[5:] / prices[:-5] - 1, atol=1e-14)
            np.testing.assert_allclose(pred.pred, pred.predicted_close / prices[:-5] - 1, atol=1e-14)
            trades = []
            i = 0
            while i < len(pred):
                if pred.pred.iloc[i] > .005:
                    trades.append(prices[i+5] / prices[i+1])
                    i += 5
                else:
                    i += 1
            for bps in (0,20):
                row = model_accounts.query("symbol == @symbol and cost_bps == @bps").iloc[0]
                ledger = ledgers.query("model == @model and symbol == @symbol and cost_bps == @bps")
                final = 100000 * np.prod(np.array(trades) * (1 - bps / 10000)**2)
                np.testing.assert_allclose([row.final_equity, ledger.equity_cny.iloc[-1]], final, rtol=1e-12)
                if row.entries != len(trades) or ledger.date.tolist() != dates:
                    raise ValueError("Incorrect account trades or periods")
        ranks = scores.groupby(level="signal_date")[["pred","actual"]].rank()
        ric = np.mean([np.corrcoef(g.pred,g.actual)[0,1] for _,g in ranks.groupby(level="signal_date")])
        row = summary.loc[model]
        np.testing.assert_allclose([row.mae,row.direction,row.rank_ic,row.net,row.gross],
            [(scores.pred-scores.actual).abs().mean(), (np.sign(scores.pred)==np.sign(scores.actual)).mean(),
             ric,model_accounts.query("cost_bps==20").total_return.mean(),model_accounts.query("cost_bps==0").total_return.mean()])
    (directory / "audit.json").write_text(json.dumps(dict(first=dates[0],last_anchor=dates[-6],
        last_target=dates[-1],pairs_per_model=len(expected),accounts=len(accounts),passed=True),indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    snapshot = parser.parse_args().snapshot
    frames, dates = experiment.inputs(snapshot)
    full = snapshot / "comparison"
    audit(full, frames, dates)
    short = snapshot / "weights-available"
    common = [d for d in dates if d >= "2026-10-27"]
    for model in experiment.MODELS:
        (short/model).mkdir(parents=True,exist_ok=True)
        for symbol in frames:
            rows = pd.read_csv(full/model/(symbol+".csv"))
            rows[rows.signal_date.isin(common[:-5])].to_csv(short/model/(symbol+".csv"),index=False)
    experiment.OUT = short
    experiment.evaluate(frames, common)
    audit(short,frames,common)


if __name__ == "__main__":
    main()
