"""Verify the stable paper 1 full run against frozen legacy identities."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

import numpy as np


BASE = Path(__file__).resolve().parents[1] / "var/quantradar2/research/hmm-papers"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def verify(base, *, partial=False):
    legacy = base / "stock-model-v2"
    stable = base / "stock-model-label-stable-v1"
    panel = base / "stock-panel-v2"
    plan = json.loads((stable / "plan.json").read_bytes())
    assert plan["label_rule"] == "relative-32eps-v1"
    assert plan["panel_manifest_sha256"] == digest(panel / "manifest.json")
    prices = np.load(panel / "economic_close.npy", mmap_mode="r")
    bound = 32 * np.finfo(np.float64).eps
    records = []
    for day in plan["dates"]:
        record_path = stable / "models" / f"{day}.json"
        if partial and not record_path.is_file():
            break
        record = json.loads(record_path.read_bytes())
        assert record["label_rule"] == plan["label_rule"]
        for folder, key in (("training", "training_identity_sha256"),
                            ("models", "model_sha256"), ("scores", "score_sha256")):
            assert digest(stable / folder / f"{day}.npz") == record[key], (day, key)
        assert digest(stable / "factors" / f"{day}.csv") == record["factor_sha256"]

        with np.load(legacy / "training" / f"{day}.npz") as old, np.load(stable / "training" / f"{day}.npz") as new:
            ids = old["identities"]
            security, _, start, end = ids.T
            start_price = prices[start, security]
            keep = prices[end, security] - start_price > bound * start_price
            np.testing.assert_array_equal(new["identities"], ids[keep], err_msg=day)
            assert record["training_samples"] == int(keep.sum()), day

        with np.load(legacy / "scores" / f"{day}.npz") as old, np.load(stable / "scores" / f"{day}.npz") as new:
            np.testing.assert_array_equal(new["indices"], old["indices"], err_msg=day)
            assert np.isfinite(new["scores"]).all(), day
            score_error = float(np.max(np.abs(new["scores"] - old["scores"])))
        with np.load(stable / "models" / f"{day}.npz") as model:
            history = model["history"]
            assert len(history) == record["iterations"] and np.isfinite(history).all(), day
            improvement = float(history[-1] - history[-2])
        converged = 0 <= improvement < plan["tolerance"]
        assert record["positive_improvement_within_tolerance"] == converged, day
        records.append({"date": day, "removed": int((~keep).sum()), "converged": converged,
                        "last_improvement": improvement, "max_score_delta": score_error})

    complete = len(records) == len(plan["dates"])
    if complete and not partial:
        assert len(records) == 562 and (stable / "result.json").is_file()
        assert sum(r["removed"] for r in records) == 6541
    return {"complete": complete, "label_rule": plan["label_rule"], "checked_dates": len(records),
            "removed_labels": sum(r["removed"] for r in records),
            "converged_dates": sum(r["converged"] for r in records), "decisions": records}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--partial", action="store_true")
    args = parser.parse_args()
    report = verify(BASE, partial=args.partial)
    if not args.partial:
        output = BASE / "stock-model-label-stable-v1/stable-label-verification.json"
        output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "decisions"}))
