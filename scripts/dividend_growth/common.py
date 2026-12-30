"""Shared paths for an offline QuantRadar study. No brokerage access."""

import hashlib
import json
import os
import pickle
import sys
from datetime import timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parents[2]
QR = Path(
    os.environ.get("QR_ROOT", BASE.parents[1] if BASE.parent.name == "var" else BASE)
).resolve()
sys.path.insert(0, str(QR / "backend"))
OUT = Path(os.environ.get("QR_DIV_CASE", BASE / "var/dividend-growth-20261228")).resolve()
OUT.mkdir(parents=True, exist_ok=True)
R = OUT / "results"
R.mkdir(exist_ok=True)
START = "2021-10-15"
END = "2026-12-28"
PRE = "2016-01-04"
CASH = 1_000_000.0
INDICES = [
    "000300.SH",
    "399300.SZ",
    "000905.SH",
    "000922.SH",
    "000015.SH",
    "000985.SH",
    "510300.SH",
    "510880.SH",
    "515180.SH",
]
CN = timezone(timedelta(hours=8))


def write_json(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, default=str, allow_nan=False),
        encoding="utf8",
    )


def read_json(path):
    return json.loads(path.read_text(encoding="utf8"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, obj):
    with path.open("wb") as f:
        pickle.dump(obj, f, protocol=5)


def load(path):
    with path.open("rb") as f:
        return pickle.load(f)


def reference_file():
    if os.environ.get("QR_REFERENCE"):
        return Path(os.environ["QR_REFERENCE"]).resolve()
    directory = Path.home() / "Downloads"
    if os.name == "nt":
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
            ) as key:
                directory = Path(
                    os.path.expandvars(
                        winreg.QueryValueEx(key, "{374DE290-123F-4565-9164-39C4925E467B}")[0]
                    )
                )
        except OSError:
            pass
    return directory / "高息低估成长-交易记录.csv"


def reference(raw=False):
    file = reference_file()
    x = pd.read_csv(file, encoding="utf-8-sig")
    x.columns = [
        "date",
        "sym",
        "name",
        "side",
        "oc",
        "tax",
        "fee",
        "qty",
        "px",
        "cost",
        "amt",
        "pnl",
        "id",
        "pct",
    ]
    x["d"] = x.date.str[:10]
    x["raw"] = x.px / np.where(x.side == "BUY", 1.001, 0.999)
    x["seq"] = np.arange(len(x), 0, -1)
    if not raw:
        x = x.drop_duplicates(subset=[c for c in x.columns if c != "seq"])
        assert not x.id.duplicated().any() and x.duplicated(["date", "sym", "side"]).sum() == 0
    return x.sort_values(["date", "side", "seq"], ascending=[True, False, True]).reset_index(
        drop=True
    )


def export(x, name):
    x.to_csv(R / (name + ".csv"), encoding="utf-8-sig", index=False, float_format="%.10g")
