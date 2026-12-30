"""Reconcile native QuantRadar runs to the separate ledger, trades and every valuation."""

import hashlib
import json
import sys

import numpy as np
import pandas as pd
from audit_stats import trial
from common import (
    END,
    OUT,
    PRE,
    START,
    R,
    export,
    read_json,
    reference_file,
    sha,
    write_json,
)
from market import Market
from quantradar2.dynamic_prepared import qmt
from reconcile import repair
from rules import CASES


def read_orders(folder):
    t = pd.read_csv(folder / "trades.csv")
    return pd.DataFrame(
        {
            "d": t["时间"].str[:10],
            "sym": t["标的"].map(qmt),
            "side": np.where(t["数量"] > 0, "BUY", "SALE"),
            "qty": t["数量"].abs(),
            "px": t["价格"],
            "commission": t.commission,
            "stamp": t.tax,
        }
    )


def compare_orders(left, right):
    key = ["d", "sym", "side"]
    u = left.merge(
        right, on=key, how="outer", validate="1:1", indicator=True, suffixes=("_l", "_r")
    )
    return {
        **{
            c + "_delta": float((u[c + "_l"] - u[c + "_r"]).abs().max())
            for c in ["qty", "px", "commission", "stamp"]
        },
        "common_trades": int(u._merge.eq("both").sum()),
        "different_trades": int(u._merge.ne("both").sum()),
    }


def check_snapshot(m):
    """Check the frozen inputs and publication cutoff without refetching current data."""
    prepared = OUT / "prepared"
    snapshot = read_json(prepared / "dynamic-manifest.json")
    meta = read_json(prepared / "dataset.json")
    files = snapshot["files"]
    for name, digest in files.items():
        assert sha(prepared / name) == digest, name
    identity = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    assert identity == snapshot["dataset_key"]
    assert sha(OUT / "panel.pkl") == meta["panel_sha256"]
    assert sha(OUT / "frozen/source.json") == meta["source_sha256"]
    panel = pd.read_pickle(OUT / "panel.pkl")
    assert not panel.duplicated(["d", "sym"]).any()
    assert (panel.age >= 300).all()
    previous = {d: m.days[m.dmap[d] - 1] for d in panel.d.unique()}
    assert panel.d.map(previous).eq(panel["asof"]).all()
    dates = panel["asof"].str.replace("-", "").astype(int)
    known = panel.publication.notna()
    assert (panel.loc[known, "publication"] <= dates[known]).all()
    assert (panel.loc[known, "report"] <= panel.loc[known, "publication"]).all()
    assert not m.st[panel.idx.to_numpy(dtype=int), panel.d.map(m.dmap)].any()
    assert not m.halt[panel.idx.to_numpy(dtype=int), panel.d.map(m.dmap)].any()
    return {
        "key": identity,
        "files": len(files),
        "rows": len(panel),
        "dates": panel.d.nunique(),
        "original_sha256": sha(reference_file()),
    }


def native_paths():
    paths = {}
    for h in sorted((OUT / "native").glob("*/hashes.json")):
        folder = h.parent
        rec = read_json(folder / "case.json")
        if (rec["start"], rec["end"]) not in ((START, END), (PRE, "2021-10-14")):
            continue
        period = "main" if rec["start"] == START else "earlier"
        if (period == "earlier" or rec["case"] == "div_only") and not folder.name.endswith(
            "_events"
        ):
            continue
        paths.setdefault((period, rec["case"]), []).append(folder)
    return paths


def verify(fast=False):
    folders = native_paths()
    if not fast:
        assert set(folders) == {(p, c) for p in ("main", "earlier") for c in CASES} | {
            ("main", "replay")
        }
    m = Market()
    checks = []
    bad = []
    inputs = set()
    for (period, case), runs in folders.items():
        test = trial("roster_reference" if case == "replay" else period + "_" + case)
        a = test["account"]
        for folder in runs:
            name = folder.name
            h = read_json(folder / "hashes.json")
            if not fast:
                for file, digest in h.items():
                    assert sha(folder / file) == digest, (name, file)
            rec = read_json(folder / "case.json")
            inputs.add(rec["input_key"])
            assert rec["source_sha256"] == h["strategy.py"]
            q = pd.read_csv(folder / "daily_records.csv")
            assert a.d.tolist() == q.date.str[:10].tolist()
            o = read_orders(folder)
            diff = compare_orders(o, test["orders"])
            eqgap = (q.total_value - a["eq"]).abs()
            cashgap = (q.cash - a.cash).abs()
            detail = dict(
                period=period,
                case=case,
                run=name,
                days=len(q),
                trades=len(o),
                **diff,
                max_nav_delta=eqgap.max(),
                max_cash_delta=cashgap.max(),
                final_nav=q.total_value.iloc[-1],
                bad_days=int((eqgap > 0.01).sum()),
                first_gap=next(iter(a.d[eqgap > 0.01]), ""),
                nav_hash=h["daily_records.csv"],
                trade_hash=h["trades.csv"],
                strategy_hash=h["strategy.py"],
            )
            ok = (
                diff["different_trades"] == 0
                and diff["qty_delta"] == 0
                and max(diff["commission_delta"], diff["stamp_delta"], diff["px_delta"]) < 0.00001
                and eqgap.max() < 0.01
                and cashgap.max() < 0.01
            )
            detail["passed"] = ok
            if not ok:
                bad.append(name)
            checks.append(detail)
    assert len(inputs) == 1
    snapshot = {} if fast else check_snapshot(m)
    if not fast:
        assert snapshot["key"] in inputs
    original = OUT / "native/original"
    x = repair(m).rename(columns={"fee": "commission"})
    x["stamp"] = np.where(x.side == "SALE", x.amt.abs() * 0.001, 0.0)
    rebuilt = read_orders(OUT / "native/base")
    primary = read_orders(original)
    correction = compare_orders(primary, x)
    independent = compare_orders(primary, rebuilt)
    assert correction["different_trades"] == correction["qty_delta"] == 0
    assert max(correction[k] for k in ("stamp_delta", "px_delta", "commission_delta")) < 1e-6
    hash_a = read_json(original / "hashes.json")
    hash_b = read_json(OUT / "native/original_check/hashes.json")
    identical = [k for k in hash_a if k.endswith(".csv") and hash_a[k] == hash_b[k]]
    assert len(identical) == 9
    for period in ("main", "earlier"):
        pairs = [
            ("base", "no_peg_ceiling"),
            ("no_peg", "no_peg_floor"),
            ("yield15", "dy_20"),
            ("dy_20", "no_dy_cut"),
        ]
        if period == "earlier":
            pairs.append(("base", "yield15"))
        for c1, c2 in pairs:
            left, right = [trial(period + "_" + c)["orders"] for c in [c1, c2]]
            pd.testing.assert_frame_equal(left, right)
    match = primary.merge(
        rebuilt,
        on=["d", "sym", "side"],
        how="outer",
        indicator=True,
        suffixes=("_reference", "_independent"),
        validate="1:1",
    )
    export(match, "orders_compared")
    ck = pd.DataFrame(checks)
    export(ck, "native_checks")
    overview = {
        "dataset_key": next(iter(inputs)),
        "runs": len(ck),
        "unique_comparisons": len(folders) - 1,
        "repeats_matching": identical,
        "native_vs_repaired": correction,
        "native_vs_independent": independent,
        "failed": bad,
        "max_nav_delta": ck.max_nav_delta.max(),
        "max_cash_delta": ck.max_cash_delta.max(),
        "checked_hashes": not fast,
    }
    print(len(checks), "runs", len(folders) - 1, "case/periods", len(bad), "failed", flush=True)
    if bad:
        print(
            ck.loc[
                ~ck.passed,
                [
                    "run",
                    "max_nav_delta",
                    "max_cash_delta",
                    "bad_days",
                    "first_gap",
                    "different_trades",
                    "qty_delta",
                ],
            ]
            .round(3)
            .to_string(index=False)
        )
    if not fast:
        assert not bad
        overview["snapshot"] = snapshot
        write_json(R / "checks.json", overview)
    print(overview["native_vs_independent"])


if __name__ == "__main__":
    verify("--fast" in sys.argv)
