"""Check exported historical output identities without using the simulator."""

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd


def main():
    root = Path(__file__).resolve().parent
    seal = json.loads((root / "selection.json").read_text(encoding="utf-8"))
    validation = pd.read_csv(root / "validation.csv", dtype={"asset": str})
    daily = pd.read_csv(root / "daily.csv.gz", dtype={"asset": str}, low_memory=False,
                        float_precision="round_trip")
    dated = daily[daily.source.notna()]
    assert (pd.to_datetime(dated.source) < pd.to_datetime(dated.date)).all()
    accounts = daily[daily.shares.notna()]
    assert np.allclose(accounts.nav, accounts.cash + accounts.shares * accounts.adjusted_close,
                       rtol=0, atol=1e-12)
    assert accounts.cash.min() > -1e-12 and accounts.shares.min() > -1e-12
    for asset, rows in accounts[accounts.spec == "hold"].groupby("asset"):
        assert rows.trade.sum() == 1, asset
        buy = rows[rows.trade == 1].iloc[0]
        expected = rows.iloc[-1].adjusted_close / buy.adjusted_open / 1.001
        assert np.isclose(rows.iloc[-1].nav, expected), asset
    for code, record in seal["etfs"].items():
        assert set(validation[validation.asset == code]["index"]) == {record["index"]}
    assert len(validation) == 763 and (validation.max_drawdown >= 0).all()
    development = json.loads((root / "development.json").read_text(encoding="utf-8"))
    folds = development["expanding"]
    assert len(folds) == 16
    for fold in folds:
        year = str(fold["year"])
        assert fold["selection"]["cutoff"] == f"{year}-01-01"
        assert fold["oos"][fold["selection"]["selected"]]["start"].startswith(year)
    files = ["daily.csv.gz", "development.json", "expanding.csv", "selection.json",
             "validation.csv", "qualification.json"]
    evidence = dict(
        validation_rows=len(validation), daily_ledger_rows=len(daily),
        daily_asset_rule_pairs=daily.groupby(["asset", "spec"]).ngroups,
        nested_oos_folds=len(folds),
        full_development_hypotheses={k: len(v["hypotheses"]) for k, v in development["full"].items()},
        source_strictly_before_trade_date=True, cash_plus_shares_nav_match=True,
        nonnegative_cash_and_shares_to_1e_12=True, buy_and_hold_direct_ratio_parity=True,
        all_nine_etf_index_mappings_match_selection=True,
        artifact_sha256={name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in files},
    )
    (root / "loop-audit.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    main()
