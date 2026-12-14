"""Pinned, read-only BigQMT input for the first decision study.

The mandate is a closed list of three instruments named before this experiment.
Do not backfill a cross-sectional universe from the set of surviving funds.
"""
from __future__ import annotations

import csv
from datetime import date
from functools import lru_cache
import gzip
import hashlib
import io
import json
import math
from pathlib import Path
from typing import Iterable


INSTRUMENTS = {
    "510300.SH": "沪深300ETF",
    "510500.SH": "中证500ETF",
    "511010.SH": "国债ETF",
}
EQUITY = ("510300.SH", "510500.SH")
BOND = "511010.SH"
REGISTRY = [
    dict(id="rotation", name="宽基轮动", revision="monthly-20-v1",
         rule="每月首个交易日收盘比较沪深300与中证500过去20日总回报，强者占本策略80%，其余留现金。"),
    dict(id="trend", name="沪深300趋势", revision="monthly-ma-v1",
         rule="每月首个交易日收盘，沪深300的3日均线高于10日均线则持有本策略80%，否则退到现金。"),
    dict(id="bond", name="国债常持", revision="monthly-bond-v1",
         rule="每月首个交易日把本策略的全部预算分给国债ETF。债券也会有价格损失。"),
]
DEFAULT_BUDGETS = {"rotation": 0.7, "trend": 0.0, "bond": 0.3}
SNAPSHOT = Path("quantradar2/research/focus-20261213/inputs")
CALENDAR = Path("kit/2026-11-19-qmt/qmt-calendar.csv")
# Date and content identities, never returns, are pinned. Read only verified bytes.
FILES = {
    "calendar": (CALENDAR, "2e6527228ba0d07cdc2fd321f9692131850c58157c9608cc8e5684e985eb7f4c"),
    "prices": (SNAPSHOT / "prices.csv.gz", "c4fb2cf0775bd6f9f378ee4c60f371479ebad6e6606574c7ddf9f475d9bf6841"),
    "actions": (SNAPSHOT / "actions.json", "a89d0c9d5096eb96bb404b6f21a20806c7195c7fad1f8b5f4ea912160f37adc0"),
}


class SnapshotError(ValueError):
    """The study is unavailable. Never turn this state into an empty target."""


def _verified(root: Path, key: str) -> bytes:
    relative, expected = FILES[key]
    try:
        raw = (root / relative).read_bytes()
    except OSError as exc:
        raise SnapshotError(f"缺少可读取的冻结文件 {relative.name}，暂停模拟。") from exc
    if hashlib.sha256(raw).hexdigest() != expected:
        raise SnapshotError(f"冻结文件 {relative.name} 校验不符，暂停模拟。")
    return raw


def _csv(raw: bytes):
    return csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""))


def _bars(calendar: bytes, prices: bytes, actions: bytes) -> list[dict]:
    cal = _csv(calendar)
    if next(cal) != ["trade_date"]:
        raise SnapshotError("交易日历格式无效。")
    days = [date.fromisoformat(row[0]).isoformat() for row in cal]
    if len(days) < 22 or sorted(set(days)) != days:
        raise SnapshotError("交易日历缺失或无序。")
    valid = set(days)
    events = {}
    for day, items in json.loads(actions).items():
        if day not in valid:
            continue
        for symbol, dividend, ratio in items:
            if symbol not in INSTRUMENTS:
                continue
            if ratio != 1 or not math.isfinite(dividend) or dividend < 0 or (day, symbol) in events:
                raise SnapshotError(f"{day} {symbol} 存在未支持或重复的权益事件。")
            events[day, symbol] = dividend
    rows = _csv(gzip.decompress(prices))
    columns = list(zip(next(rows), next(rows), strict=True))
    if next(rows)[0] != "date":
        raise SnapshotError("必须提供原始行情日期。")
    fields = ("open", "close", "volume")
    indices = {(s, k): columns.index((k, s)) for s in INSTRUMENTS for k in fields}
    frames = []
    for row in rows:
        day = row[0]
        if day < days[0] or day > days[-1]:
            continue
        if len(frames) >= len(days) or day != days[len(frames)]:
            raise SnapshotError(f"{day} 与独立交易日历不符，暂停模拟。")
        bars = {}
        for s in INSTRUMENTS:
            values = {k: float(row[indices[s, k]]) for k in fields}
            if not all(math.isfinite(v) and v > 0 for v in values.values()):
                raise SnapshotError(f"{day} {s} 冻结行情缺失，暂停模拟。")
            bars[s] = {**values, "dividend": events.get((day, s), 0.0)}
        frames.append({"date": day, "bars": bars, "issues": []})
    if len(frames) != len(days):
        raise SnapshotError("冻结行情未覆盖交易日历，暂停模拟。")
    return frames


def generate_signals(rows: Iterable[dict]) -> list[dict]:
    """Walk forward only. Dividend reinvestment is for scores, not position accounting."""
    result = []
    levels = {s: [] for s in EQUITY}
    previous = {}
    previous_month = None
    for row in rows:
        series = row["bars"]
        month = row["date"][:7]
        for s in EQUITY:
            close = series[s]["close"]
            dividend = series[s].get("dividend", 0.0)
            level = levels[s][-1] * ((close + dividend) / previous[s]) if s in previous else 1.0
            levels[s].append(level)
            previous[s] = close
        signals = []
        if month != previous_month and len(result) >= 20:
            scores = {s: levels[s][-1] / levels[s][-21] - 1 for s in EQUITY}
            winner = max(EQUITY, key=scores.get)  # 510300 precedes 510500 on ties.
            quote = "，".join(f"{INSTRUMENTS[s]} {scores[s]:+.2%}" for s in EQUITY)
            values = levels[EQUITY[0]]
            above = sum(values[-3:]) / 3 > sum(values[-10:]) / 10
            signals = [
                dict(strategy="rotation", targets={winner: 0.8},
                     reason=f"近20日总回报，{quote}。选入{INSTRUMENTS[winner]}，预留两成现金。"),
                dict(strategy="trend", targets={EQUITY[0]: 0.8} if above else {},
                     reason="沪深300的3日均线" + ("高于10日均线，目标八成。" if above else "未超过10日均线，退到现金。")),
                dict(strategy="bond", targets={BOND: 1.0}, reason="月初按国债预算恢复目标仓位。"),
            ]
        result.append({**row, "signals": signals})
        previous_month = month
    return result


@lru_cache(maxsize=1)
def _parse(calendar: bytes, prices: bytes, actions: bytes):
    return generate_signals(_bars(calendar, prices, actions))


def load_snapshot(root: Path) -> tuple[list[dict], dict]:
    """Check bytes even on a cache hit so stale plans cannot survive an input change."""
    blobs = {key: _verified(root, key) for key in FILES}
    frames = _parse(**blobs)
    sha = hashlib.sha256("".join(h for _, h in FILES.values()).encode()).hexdigest()
    source = dict(
        label="大 QMT 日线 · 已核对交易日历",
        start=frames[0]["date"], end=frames[-1]["date"], hash=sha,
        warnings=[
            "历史模拟，未连接券商。只使用价格和已存交易日历交集，不能据此下今天的订单。",
            "固定三只境内 ETF，前 20 日预热。没有重建全市场历史成分，不能推广为全市场结果。",
            "开盘价模拟，单边成本 0.1%，以前 20 日均量的 1% 限量。未核实竞价深度、盘中回撤和实际可成交价格。",
            "20% 只作历史最大回撤筛选，不能保证未来最大损失。",
        ],
    )
    return frames, source
