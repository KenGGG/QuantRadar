"""Local-only decision replay. No broker clients, task queues, or arbitrary source execution."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sqlite3
from typing import Annotated
import zlib

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..decision_market import (
    DEFAULT_BUDGETS, INSTRUMENTS, REGISTRY, SnapshotError, load_snapshot,
)

INITIAL = 100_000
THRESHOLD = 0.20
Fraction = Annotated[float, Field(strict=True, ge=0, le=1, allow_inf_nan=False)]


class Budgets(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rotation: Fraction
    trend: Fraction
    bond: Fraction

    @model_validator(mode="after")
    def validate_total(self):
        if math.fsum((self.rotation, self.trend, self.bond)) > 1:
            raise ValueError("三条策略的总预算不能超过 100%")
        return self


class ReplayRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    budgets: Budgets


def _encoded(item) -> bytes:
    return json.dumps(item, ensure_ascii=False, sort_keys=True, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")


def _cash_comparisons(frames, active_budgets, active_metrics):
    from ..decision_book import simulate

    profiles = [
        ("全部宽基轮动", dict(rotation=1.0, trend=0.0, bond=0.0)),
        ("七成轮动预算，三成留现金", dict(rotation=0.7, trend=0.0, bond=0.0)),
        ("七成轮动预算，三成国债", DEFAULT_BUDGETS),
    ]
    rows = []
    for label, budgets in profiles:
        metrics = (active_metrics if budgets == active_budgets
                   else simulate(frames, budgets, INITIAL)["metrics"])
        rows.append(dict(label=label, **metrics))
    return rows


def calculate(data_root: Path, budgets: dict) -> dict:
    from ..decision_book import simulate

    frames, source = load_snapshot(data_root)
    result = simulate(frames, budgets, INITIAL)
    if len(result["days"]) != len(frames):
        raise SnapshotError("模拟账本与交易日历不符。")
    result.update(
        version=1, mode="historical_simulation", initial_cash=INITIAL, threshold=THRESHOLD,
        budgets=budgets, registry=REGISTRY, instruments=INSTRUMENTS, source=source,
        comparisons=_cash_comparisons(frames, budgets, result["metrics"]),
    )
    max_dd = result["metrics"]["max_drawdown"]
    result["screen"] = dict(
        within_limit=max_dd <= THRESHOLD,
        historical_only=True,
        eligible_for_live_trading=False,
    )
    # Includes the ledger. Repeating an identical study does not create another cash balance.
    result["run_id"] = hashlib.sha256(_encoded(result)).hexdigest()
    return result


def _current(path: Path) -> dict:
    if not path.exists():
        return DEFAULT_BUDGETS.copy()
    with closing(sqlite3.connect(path)) as db:
        row = db.execute("SELECT r.budgets FROM selected s JOIN replays r ON s.id=r.id "
                         "WHERE s.slot=1").fetchone()
        if not row:
            raise SnapshotError("无法核对上次保存的组合。")
        return Budgets.model_validate_json(row[0]).model_dump()


def _save(path: Path, report: dict) -> None:
    compressed = zlib.compress(_encoded(report))
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS replays (id TEXT PRIMARY KEY, created TEXT NOT NULL, "
                   "budgets TEXT NOT NULL, source_sha TEXT NOT NULL, payload BLOB NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS selected (slot INTEGER PRIMARY KEY CHECK(slot=1), "
                   "id TEXT NOT NULL REFERENCES replays(id))")
        db.execute("INSERT OR IGNORE INTO replays VALUES (?,?,?,?,?)",
                   (report["run_id"], datetime.now(timezone.utc).isoformat(),
                    _encoded(report["budgets"]).decode(), report["source"]["hash"], compressed))
        db.execute("INSERT OR REPLACE INTO selected VALUES (1,?)", (report["run_id"],))


def build_router(runtime, data_root: Path) -> APIRouter:
    router = APIRouter(prefix="/api/v2/decision")
    db_path = runtime.root / "decision-replays.sqlite3"

    def serve(body: ReplayRequest | None = None):
        try:
            weights = _current(db_path) if body is None else body.budgets.model_dump()
            report = calculate(data_root, weights)
            response = JSONResponse(report, headers={"Cache-Control": "no-store"})
            if body is not None:
                _save(db_path, report)
            return response
        except SnapshotError as exc:
            raise HTTPException(409, str(exc)) from None
        except (ValueError, ArithmeticError, sqlite3.Error, OSError):
            raise HTTPException(409, "暂不能核对输入或模拟账本，未更改设置。请复核本地数据。") from None

    @router.get("")
    def current():
        return serve()

    @router.post("")
    def replay(body: ReplayRequest):
        return serve(body)

    @router.get("/runs")
    def saved():
        if not db_path.is_file():
            return []
        with closing(sqlite3.connect(db_path)) as db:
            rows = db.execute("SELECT id,created,budgets,source_sha FROM replays ORDER BY created DESC LIMIT 100")
            return [dict(run_id=k, created=t, budgets=json.loads(b), source_hash=sha) for k,t,b,sha in rows]

    @router.get("/runs/{run_id}")
    def historical(run_id: str):
        if db_path.is_file() and len(run_id) == 64:
            with closing(sqlite3.connect(db_path)) as db:
                row = db.execute("SELECT payload FROM replays WHERE id=?", (run_id,)).fetchone()
            if row:
                try:
                    raw = json.loads(zlib.decompress(row[0]))
                    stored = raw.pop("run_id")
                    if stored == run_id == hashlib.sha256(_encoded(raw)).hexdigest():
                        return JSONResponse({**raw, "run_id": stored}, headers={"Cache-Control": "no-store"})
                except (ValueError, zlib.error, KeyError, TypeError):
                    pass
                raise HTTPException(409, "历史模拟存档校验失败。")
        raise HTTPException(404, "未找到该模拟记录。")

    return router
