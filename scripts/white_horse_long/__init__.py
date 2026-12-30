"""Offline White Horse portfolio research using QuantRadar Big QMT snapshots."""

import json
from pathlib import Path

BASE = Path(__file__).resolve().parents[2] / "var/quantradar2/research/white-horse-long-20261228"
MAIN_END = "2026-10-30"
SPLIT = "2021-10-15"
REF_END = "2026-10-08"


def read(file):
    return json.loads(Path(file).read_bytes())


def save(file, data):
    file = Path(file)
    file.parent.mkdir(exist_ok=True, parents=True)
    file.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf8")


def job(label):
    if label in ("early", "recent", "continuous"):
        return BASE / label
    return BASE.parents[1] / "runs" / read(BASE / (label + ".json"))["id"]
