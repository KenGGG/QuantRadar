"""Read-only sources for the strategy allocation study."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, datetime
import hashlib
import io
import math
from pathlib import Path
import re

from . import decision_market


DAILY = "daily_records.csv"
POSITIONS = "daily_positions.csv"
RUN_ID = re.compile(r"[0-9a-f]{32}")
DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:[ T][0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?)?")
CODE = re.compile(r"([0-9]{6})\.(SH|SZ|BJ|XSHG|XSHE|XBSE|XBJE)")
EXCHANGE = {"XSHG": "SH", "XSHE": "SZ", "XBSE": "BJ", "XBJE": "BJ"}
BUILTINS = {f"fixed-etf:{entry['id']}": entry for entry in decision_market.REGISTRY}


class BookError(ValueError):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Observation:
    equity: float
    cash: float | None
    position_value: float | None


@dataclass(frozen=True)
class Sleeve:
    id: str
    name: str
    rows: dict[date, Observation]
    positions: dict[date, dict[str, float]]
    evidence: dict


def _calendar_date(raw: str) -> date:
    if not DAY.fullmatch(raw):
        raise ValueError("日期必须是有效的 ISO 日期或本地日账时间戳")
    return datetime.fromisoformat(raw).date()


def _rows(raw: bytes, required: set[str]):
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    fields = reader.fieldnames or []
    if not required.issubset(fields) or len(set(fields)) != len(fields):
        raise ValueError("CSV 表头缺失或重复")
    for row in reader:
        if None in row or any(value is None for value in row.values()):
            raise ValueError(f"CSV 第 {reader.line_num} 行列数不符")
        yield _calendar_date(row["date"]), row


def _number(raw: str | None) -> float | None:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _daily(raw: bytes) -> dict[date, Observation]:
    result: dict[date, Observation] = {}
    previous = None
    for day, row in _rows(raw, {"date", "total_value"}):
        if previous is not None and day <= previous:
            raise ValueError(f"日账日期重复或未按日递增（{day}）")
        equity = _number(row["total_value"])
        if equity is None or equity <= 0:
            raise ValueError(f"账户权益须为有限正值（{day}）")
        cash, position_value = _number(row.get("cash")), _number(row.get("positions_value"))
        if cash is not None and not 0 <= cash <= equity:
            cash = None
        if position_value is not None and not 0 <= position_value <= equity:
            position_value = None
        if cash is not None and position_value is not None and not math.isclose(
            cash / equity + position_value / equity, 1, rel_tol=1e-8, abs_tol=1e-8,
        ):
            cash = position_value = None
        result[day] = Observation(equity, cash, position_value)
        previous = day
    if not result:
        raise ValueError("日账没有观测记录")
    return result


def _verified(runtime, run_id: str, name: str, entry: dict | None) -> bytes:
    if entry is None:
        raise BookError(f"回测 {run_id} 未登记 {name}。", 409)
    # Only a validated run ID and a call-site constant can reach the filesystem.
    path = runtime.run_dir(run_id) / name
    try:
        if path.resolve(strict=True) != runtime.root.resolve() / "runs" / run_id / name or not path.is_file():
            raise BookError(f"回测 {run_id} 的 {name} 不在登记目录。", 409)
        raw = path.read_bytes()
    except (OSError, RuntimeError) as exc:
        raise BookError(f"回测 {run_id} 的 {name} 无法读取。", 409) from exc
    if len(raw) != entry["bytes"] or hashlib.sha256(raw).hexdigest() != entry["sha256"]:
        raise BookError(f"回测 {run_id} 的 {name} 哈希或字节数不符。", 409)
    return raw


def _positions(raw: bytes, daily: dict[date, Observation]) -> dict[date, dict[str, float]]:
    # A missing row means no positions only where the verified daily value is zero.
    grouped: dict[date, dict[str, float]] = {}
    invalid = set()
    for day, row in _rows(raw, {"date", "code", "amount", "value"}):
        if day not in daily:
            continue
        match = CODE.fullmatch(row["code"])
        shares, value = _number(row["amount"]), _number(row["value"])
        if match is None or shares is None or value is None or (shares == 0) != (value == 0) or min(shares, value) < 0:
            invalid.add(day)
            continue
        if shares:
            code, exchange = match.groups()
            symbol = f"{code}.{EXCHANGE.get(exchange, exchange)}"
            weights = grouped.setdefault(day, {})
            weights[symbol] = weights.get(symbol, 0) + value / daily[day].equity
    verified = {}
    for day, obs in daily.items():
        positions = grouped.get(day, {})
        if obs.position_value is not None and day not in invalid and math.isclose(
            sum(positions.values()), obs.position_value / obs.equity, rel_tol=1e-8, abs_tol=1e-8,
        ):
            verified[day] = positions
    return verified


def load_run(runtime, store, run_id: str) -> Sleeve:
    if RUN_ID.fullmatch(run_id) is None:
        raise BookError("回测 ID 必须为 32 位小写十六进制。")
    # Project metadata only. Store.run would also unpack a run's external schedule.
    with store.connection() as db:
        run = db.execute(
            """SELECT r.status, r.revision_id,
                      COALESCE(json_extract(r.request_json, '$.strategy_name'),
                               json_extract(r.request_json, '$[0].strategy_name'), s.name) AS name
               FROM runs r JOIN revisions v ON v.id=r.revision_id
               JOIN strategies s ON s.id=v.strategy_id WHERE r.id=?""", (run_id,),
        ).fetchone()
    if not run:
        raise BookError(f"未登记回测 {run_id}。", 404)
    if run["status"] != "SUCCEEDED":
        raise BookError(f"回测 {run_id} 未成功结束。", 409)
    entries = {item["name"]: item for item in store.artifacts(run_id)}
    raw = _verified(runtime, run_id, DAILY, entries.get(DAILY))
    try:
        rows = _daily(raw)
    except (ValueError, csv.Error) as exc:
        raise BookError(f"回测 {run_id} 的日账无效。{exc}。", 409) from exc
    verified = [entries[DAILY]]
    try:
        positions = _positions(_verified(runtime, run_id, POSITIONS, entries.get(POSITIONS)), rows)
        verified.append(entries[POSITIONS])
        note = "以已登记持仓汇总对照日账市值，缺项或不符的日期不显示重叠。"
    except (ValueError, csv.Error) as exc:
        positions = {}
        note = str(exc) if isinstance(exc, BookError) else "已登记持仓文件格式无效。"
    return Sleeve(
        run_id, run["name"], rows, positions,
        dict(kind="run", run_id=run_id, revision_id=run["revision_id"], artifacts=verified,
             positions_note=note),
    )


def registered_runs(store) -> list[dict]:
    # Filter before listing so older successful runs are selectable, including archived strategies.
    with store.connection() as db:
        return [dict(row) for row in db.execute(
            """SELECT r.id, s.name, v.revision, r.finished_at,
                      COALESCE(json_extract(r.request_json, '$.start_date'),
                               json_extract(r.request_json, '$[0].start_date')) AS start,
                      COALESCE(json_extract(r.request_json, '$.end_date'),
                               json_extract(r.request_json, '$[0].end_date')) AS end
               FROM runs r JOIN artifacts a ON a.run_id=r.id AND a.name=?
               JOIN revisions v ON v.id=r.revision_id JOIN strategies s ON s.id=v.strategy_id
               WHERE r.status='SUCCEEDED' ORDER BY r.created_at DESC, r.id""", (DAILY,),
        )]


def snapshot(data_root: Path):
    try:
        return decision_market.load_snapshot(data_root)
    except (ValueError, OSError) as exc:
        message = str(exc) if isinstance(exc, decision_market.SnapshotError) else "固定 ETF 冻结文件格式无效。"
        raise BookError(message, 503) from exc


def load_builtin(frames: list[dict], source: dict, source_id: str, standalone_cash: float) -> Sleeve:
    from .decision_book import simulate

    entry = BUILTINS[source_id]
    try:
        ledger = simulate(frames, {entry["id"]: 1.0}, standalone_cash)["days"]
    except (ValueError, ArithmeticError) as exc:
        raise BookError(f"{entry['name']} 无法按分配的参考资金完成独立模拟。") from exc
    rows, positions = {}, {}
    fees = []
    fills = {"filled": 0, "partial": 0, "rejected": 0}
    if len(ledger) != len(frames):
        raise BookError("固定 ETF 账本未覆盖冻结交易日历。", 503)
    for row, frame in zip(ledger, frames, strict=True):
        day = _calendar_date(row["date"])
        equity, cash = row["equity"], row["cash"]
        if row["date"] != frame["date"] or not math.isfinite(equity) or equity <= 0:
            raise BookError(f"{entry['name']} 独立账本日期或权益无效（{day}）。")
        rows[day] = Observation(equity, cash, equity - cash)
        positions[day] = {
            pos["symbol"]: pos["shares"] * frame["bars"][pos["symbol"]]["close"] / equity
            for pos in row["positions"] if pos["shares"] > 0
        }
        for fill in row["fills"]:
            fills[fill["status"]] += 1
            fees.append(fill["fee"])
    return Sleeve(
        source_id, entry["name"], rows, positions,
        dict(kind="fixed_etf", rule=entry, snapshot=source,
             artifacts=[{"name": path.name, "sha256": sha} for path, sha in decision_market.FILES.values()],
             standalone_initial_cash=standalone_cash, reference_fill_counts=fills, reference_fees=math.fsum(fees),
             positions_note="以冻结行情和独立模拟的实际成交后持仓计算。"),
    )
