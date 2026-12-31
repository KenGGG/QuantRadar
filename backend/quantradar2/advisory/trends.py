"""Read one calendar month of unadjusted closes from the signal's own frozen run."""

from bisect import bisect_left
from datetime import date, timedelta
from hashlib import sha256
from io import BytesIO
import json
from math import isclose, isfinite
import re
from zipfile import BadZipFile
from zlib import error as CompressionError

import numpy as np

from . import Conflict


def _month_ago(end):
    previous = end.replace(day=1) - timedelta(days=1)
    return previous.replace(day=min(end.day, previous.day))


def _read(root, name, digest):
    path = (root / name).resolve()
    if not path.is_relative_to(root):
        raise ValueError
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError
    return raw


def _archive(runtime, paper):
    # The verified workpaper pins the manifest and identity. Only load the
    # required entries, never instantiate the full backtest provider here.
    root = (runtime.run_dir(paper["run_id"]) / "prepared").resolve()
    if not root.is_relative_to((runtime.root / "runs").resolve()):
        raise ValueError
    manifest = json.loads(_read(root, "dynamic-manifest.json", paper["manifest_sha256"]))
    _read(root, "task-identity.json", paper["task_identity_sha256"])
    if manifest["version"] != 2 or manifest["dataset_key"] != paper["dataset_key"]:
        raise ValueError
    # The writer uses the host OS's path separator. Do not use manifest
    # paths themselves for file access.
    files = {k.replace("\\", "/"): v for k, v in manifest["files"].items()}
    if len(files) != len(manifest["files"]):
        raise ValueError
    data = json.loads(_read(root, "dataset.json", files["dataset.json"]))
    days = data["calendar"]
    end = paper["trade_date"]
    sessions = [row["day"] for row in paper["closes"]]
    if (data["kind"] != "historical_equity" or data["version"] != 2 or data["run_end"] != end
            or len(sessions) != 220 or days[-220:] != sessions or sessions[-1] != end
            or sessions != sorted(set(sessions)) or any(date.fromisoformat(d).isoformat() != d for d in sessions)):
        raise ValueError
    start = _month_ago(date.fromisoformat(end)).isoformat()
    window = sessions[bisect_left(sessions, start):]
    if sessions[0] > start or len(window) < 2:
        raise ValueError
    return root, files, len(days), window


def _closes(root, files, count, size, symbol, mark):
    if not re.fullmatch(r"[0-9]{6}\.(SH|SZ|BJ)", symbol):
        raise ValueError
    code, exchange = symbol.split(".")
    suffix = {"SH": "XSHG", "SZ": "XSHE", "BJ": "XBJE"}[exchange]
    name = f"market/{code}.{suffix}.npz"
    raw = _read(root, name, files[name])
    with np.load(BytesIO(raw), allow_pickle=False) as archive:
        values = archive["values"]
    # dynamic_prepared._daily v2 stores OHLC, volume, money, paused, pre_close.
    # A forward-filled close on a day without trades is not a quote.
    if values.shape != (count, 8) or values.dtype.kind != "f":
        raise ValueError
    closes = [
        float(price) if paused == 0 and isfinite(volume) and volume > 0 and isfinite(price) and price > 0 else None
        for price, volume, paused in values[-size:, [3, 4, 6]]
    ]
    first, last = closes[0], closes[-1]
    if last is not None and not isclose(last, mark, abs_tol=0.0051):
        raise ValueError
    change = (last / first - 1) * 100 if first and last else None
    return {"closes": closes, "change_pct": change if change is not None and isfinite(change) else None}


def monthly_trends(runtime, signal_id, paper):
    try:
        root, files, count, days = _archive(runtime, paper)
        # A holding can be outside today's index and absent from all 300 rows.
        marks = {r["symbol"]: r["price"] for r in paper["holdings"]}
        marks.update({r["symbol"]: r["close"] for r in paper["rows"] if r["status"] == "ranked"})
    except (OSError, ValueError, TypeError, LookupError, AttributeError, RuntimeError, OverflowError):
        raise Conflict("该日行情快照缺失或校验失败，暂时无法显示走势") from None

    series = {}
    for symbol, mark in marks.items():
        try:
            series[symbol] = _closes(root, files, count, len(days), symbol, mark)
        except (OSError, ValueError, TypeError, LookupError, EOFError, BadZipFile, CompressionError, RuntimeError):
            # A missing or damaged single archive must not hide the other stocks.
            series[symbol] = None
    return dict(signal_id=signal_id, portfolio_id=paper["portfolio_id"], workpaper_digest=paper["digest"],
                trade_date=paper["trade_date"], price_basis="unadjusted", dates=days, series=series)
