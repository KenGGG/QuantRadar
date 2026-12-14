"""Offline research replay of a pinned daily market-data version."""

from __future__ import annotations

import math
import re
from collections import deque
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from .decision_book import HISTORY, LOT, PRICE_LIMIT, simulate
from .hub_store import BarStore

_SYMBOL = re.compile(r"[0-9]{6}\.(SH|SZ)")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_STOCK_PREFIXES = {"SH": ("600", "601", "603", "605"), "SZ": ("000", "001", "002", "003")}
_ETF_PREFIXES = {"SH": ("5",), "SZ": ("15",)}
_STRATEGY = "ma20"
_NOTES = (
    "离线研究验收，不构成投资建议。调用者核实交易日历、标的类别和区间内无权益事件，使用未复权日线。",
    "初始资金 10 万元。收盘价高于含当日在内的 20 日均线时目标仓位为 50%，"
    "其余退回现金，次交易日开盘模拟撮合。前 20 个完整交易日均量的 1% 为成交量上限。",
    "沿用引擎的整手、10% 开盘价格限制及买卖各千分之一的成本代理。"
    "实盘佣金、最低佣金、印花税、过户费、滑点及排队成交未逐项建模。",
)


def _check_symbol(symbol: str, kind: str) -> None:
    if not isinstance(symbol, str) or not _SYMBOL.fullmatch(symbol):
        raise ValueError("symbol must be six digits followed by .SH or .SZ")
    if kind not in ("stock", "etf"):
        raise ValueError("kind must be stock or etf")
    prefixes = _STOCK_PREFIXES if kind == "stock" else _ETF_PREFIXES
    code, exchange = symbol.split(".")
    if not code.startswith(prefixes[exchange]):
        raise ValueError(f"symbol is outside the supported {kind} code range")


def _check_sessions(sessions: list[str]) -> None:
    if not isinstance(sessions, list) or not sessions:
        raise ValueError("sessions must be a nonempty list of verified trading dates")
    previous = ""
    for day in sessions:
        if not isinstance(day, str) or not _DATE.fullmatch(day):
            raise ValueError("sessions must contain YYYY-MM-DD dates")
        date.fromisoformat(day)
        if day <= previous:
            raise ValueError("sessions must be strictly increasing")
        previous = day


def _positive(value: int | float, field: str, day: str) -> float:
    try:
        if type(value) in (int, float) and value > 0 and math.isfinite(value):
            return float(value)
    except OverflowError:
        pass
    raise ValueError(f"{day}: {field} must be positive and finite for replay")


def _check_price_band(row: dict, previous_close: Decimal, tick: Decimal) -> None:
    limit = Decimal(str(PRICE_LIMIT))
    try:
        previous_close = previous_close.quantize(tick, rounding=ROUND_HALF_UP)
        lower = (previous_close * (1 - limit)).quantize(tick, rounding=ROUND_HALF_UP)
        upper = (previous_close * (1 + limit)).quantize(tick, rounding=ROUND_HALF_UP)
        low = Decimal(str(row["low"])).quantize(tick, rounding=ROUND_HALF_UP)
        high = Decimal(str(row["high"])).quantize(tick, rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise ValueError(f"{row['date']}: invalid price band for replay") from exc
    if low < lower or high > upper:
        raise ValueError(f"{row['date']}: bar is outside the regular 10% price band")


def replay(
    store: BarStore,
    symbol: str,
    source: str,
    version: int,
    sessions: list[str],
    *,
    kind: str,
    actions: list[dict] | None,
) -> dict:
    """Replay verified non-ST main-board stock or ordinary broad-market ETF bars.

    The caller confirms instrument eligibility, the complete trading calendar,
    and corporate actions. An explicitly checked empty action list is required.
    """
    _check_symbol(symbol, kind)
    if source not in ("qmt_online", "qmt_file"):
        raise ValueError("replay requires a QMT daily source")
    if type(version) is not int or version <= 0:
        raise ValueError("replay requires a positive integer version")
    if not isinstance(actions, list) or actions:
        raise ValueError("replay requires a verified empty corporate actions list")
    _check_sessions(sessions)

    rows = store.history(symbol, "daily", source, sessions[0], sessions[-1], version=version)
    if [row["date"] for row in rows] != sessions:
        raise ValueError("daily bars must match the verified sessions exactly")

    tick = Decimal("0.01" if kind == "stock" else "0.001")
    closes = deque(maxlen=HISTORY)
    previous_close = None
    frames = []
    for row in rows:
        day = row["date"]
        if (
            any(row.get(flag, False) is not False for flag in ("suspended", "paused", "is_st"))
            or row.get("tradable", True) is not True
        ):
            raise ValueError(f"{day}: bar indicates an ineligible or untradeable session")
        if row.get("dividend", 0) != 0:
            raise ValueError(f"{day}: bar indicates a dividend despite empty corporate actions")
        volume = _positive(row["volume"], "volume", day)
        if source == "qmt_online":
            volume = _positive(volume / LOT, "volume in lots", day)
        opening = _positive(row["open"], "open", day)
        close = _positive(row["close"], "close", day)
        if previous_close is not None:
            _check_price_band(row, previous_close, tick)
        previous_close = Decimal(str(row["close"]))

        closes.append(previous_close)
        above_average = len(closes) == HISTORY and previous_close * HISTORY > sum(closes)
        frames.append({
            "date": day,
            "bars": {symbol: {"open": opening, "close": close, "volume": volume}},
            "signals": [{"strategy": _STRATEGY, "targets": {symbol: 0.5} if above_average else {}}],
        })

    result = simulate(frames, {_STRATEGY: 1.0}, initial_cash=100_000)
    volume_note = "QMT 在线成交量由股或份按每手 100 折算。" if source == "qmt_online" else "QMT 文件成交量沿用原始手数。"
    return {
        "symbol": symbol,
        "source": source,
        "version": version,
        "kind": kind,
        **result,
        "notes": [*_NOTES, volume_note],
    }
