"""Local validation of registered runs, with a durable one-time holdout reveal."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Path, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import runtime as runtime_module
from .validation_robustness_compute import collect, daily_logs, inference, metrics, rank, rolling
from .validation_robustness_history import history
from .validation_robustness_inputs import DAILY, RUN, canonical, digest

RunId = Annotated[str, Field(pattern=RUN)]
Axis = Annotated[str, Field(min_length=1, max_length=100)]
StudyId = Annotated[str, Path(pattern=RUN)]
Criterion = Literal["annual_return", "max_drawdown"]
SHANGHAI = timezone(timedelta(hours=8))


class StudyInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    baseline_run_id: RunId
    candidate_run_ids: list[RunId] = Field(min_length=1, max_length=20)
    criterion: Criterion = "annual_return"
    title: str = Field(default="", max_length=120)

    @model_validator(mode="after")
    def distinct(self):
        ids = [self.baseline_run_id, *self.candidate_run_ids]
        if len(set(ids)) != len(ids):
            raise ValueError("原版与候选回测 ID 必须互不重复")
        return self


class RollingInput(StudyInput):
    start: date
    end: date
    control_run_ids: list[RunId] = Field(default_factory=list, max_length=4)
    train_sessions: int = Field(ge=20, le=3000)
    test_sessions: int = Field(ge=5, le=1500)
    axes: tuple[Axis, Axis] | None = None

    @model_validator(mode="after")
    def ordered(self):
        all_ids = [self.baseline_run_id, *self.candidate_run_ids, *self.control_run_ids]
        if len(set(all_ids)) != len(all_ids):
            raise ValueError("同池对照不能重复或参与选参")
        if self.start >= self.end or (self.axes and self.axes[0] == self.axes[1]):
            raise ValueError("起止日期须递增，热图两个参数必须不同")
        return self


class SealInput(StudyInput):
    train_start: date
    train_end: date
    test_start: date
    test_end: date
    previously_viewed: bool = True

    @model_validator(mode="after")
    def ordered(self):
        if not self.train_start < self.train_end < self.test_start < self.test_end:
            raise ValueError("训练日期须早于独立测试日期，期间不得重叠")
        return self


class RevealInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    baseline_run_id: RunId
    selected_run_id: RunId
    previously_viewed: bool = True


def _selection_digest(study):
    return digest({
        "protocol": study["protocol"], "selection": study["selection"], "registrations": study["registrations"],
        "created_at": study["created_at"], "classification": study["freeze_classification"],
    })


def _read_study(row):
    try:
        study = json.loads(row["payload"])
        if any(study[key] != row[key] for key in ("id", "kind", "status", "created_at")):
            raise ValueError
        if row["kind"] == "seal" and row["status"] in ("frozen", "evaluated"):
            if _selection_digest(study) != study["selection_sha256"]:
                raise ValueError
            if study["classification"] not in ("historical_review", study["freeze_classification"]):
                raise ValueError
        return study
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(409, "稳健性记录或封存摘要不符，已停止读取与揭晓。") from exc


class StudyStore:
    def __init__(self, root):
        self.root = root

    @contextmanager
    def connection(self):
        folder = self.root / "validation"
        folder.mkdir(parents=True, exist_ok=True)
        database = folder / "robustness.sqlite3"
        if database.resolve() != self.root.resolve() / "validation" / database.name:
            raise HTTPException(503, "稳健性记录目录无效。")
        with closing(sqlite3.connect(database, timeout=15)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("""
                CREATE TABLE IF NOT EXISTS robustness_study (
                    id TEXT PRIMARY KEY, kind TEXT NOT NULL, status TEXT NOT NULL,
                    created_at TEXT NOT NULL, request_sha TEXT NOT NULL UNIQUE,
                    baseline_scope TEXT, baseline_source TEXT, test_start TEXT, test_end TEXT,
                    payload TEXT NOT NULL
                )
            """)
            yield db

    def list(self, limit):
        with self.connection() as db:
            return [dict(row) for row in db.execute("""
                SELECT id, kind, status, created_at, json_extract(payload, '$.protocol.title') AS title,
                       json_extract(payload, '$.classification') AS classification
                FROM robustness_study ORDER BY created_at DESC, id LIMIT ?
            """, (limit,))]

    def get(self, identity):
        with self.connection() as db:
            row = db.execute("SELECT * FROM robustness_study WHERE id=?", (identity,)).fetchone()
        if row is None:
            raise HTTPException(404, "稳健性记录不存在。")
        return _read_study(row)

    def save(self, study, repeated_request, scope=None, source=None):
        protocol = study["protocol"]
        request_sha = digest({"kind": study["kind"], "input": repeated_request})
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute("SELECT * FROM robustness_study WHERE request_sha=?", (request_sha,)).fetchone()
            if prior:
                return _read_study(prior)
            if scope is not None and study["kind"] == "seal":
                overlap = db.execute("""
                    SELECT id FROM robustness_study
                    WHERE kind='seal' AND (baseline_scope=? OR baseline_source=?) AND test_start<=? AND test_end>=?
                """, (scope, source, protocol["test_end"], protocol["test_start"])).fetchone()
                if overlap:
                    raise HTTPException(409, f"该原版的测试区间已有重叠封存记录（{overlap['id']}）。")
            db.execute("INSERT INTO robustness_study VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
                study["id"], study["kind"], study["status"], study["created_at"], request_sha,
                scope, source, protocol.get("test_start", protocol.get("start")),
                protocol.get("test_end", protocol.get("end")), canonical(study),
            ))
        return study

    def reveal(self, identity, attempt, result):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM robustness_study WHERE id=?", (identity,)).fetchone()
            if row["status"] == "evaluated":
                raise HTTPException(409, "该封存已经揭晓，结果已固定。")
            study = _read_study(row)
            if result is None:
                if attempt["request"]["previously_viewed"]:
                    study["classification"] = "historical_review"
                study.setdefault("failed_reveals", []).append(attempt)
                study["failed_reveals"] = study["failed_reveals"][-30:]
            else:
                exposure = db.execute("""
                    SELECT id FROM robustness_study
                    WHERE kind='rolling' AND status='completed' AND (baseline_scope=? OR baseline_source=?)
                    AND test_start<=? AND test_end>=? ORDER BY created_at LIMIT 1
                """, (row["baseline_scope"], row["baseline_source"], row["test_end"], row["test_start"])).fetchone()
                if exposure or study["classification"] == "historical_review":
                    result["classification"] = "historical_review"
                if exposure:
                    result["result"]["overlapping_rolling_study"] = exposure["id"]
                study.update(result)
            db.execute("UPDATE robustness_study SET status=?, payload=? WHERE id=?",
                       (study["status"], canonical(study), identity))
        return study


def _protocol(body):
    protocol = body.model_dump(mode="json")
    protocol["candidate_run_ids"].sort()
    if isinstance(body, RollingInput):
        protocol["control_run_ids"].sort()
    return protocol


def _inputs(runtime, store, body, start, end, *, exact=False):
    controls = body.control_run_ids if isinstance(body, RollingInput) else ()
    return collect(runtime, store, body.baseline_run_id, body.candidate_run_ids, start, end,
                   exact=exact, controls=controls)


def _entry(kind, protocol, accounts, audit, classification):
    return {
        "schema_version": 1, "id": uuid4().hex, "kind": kind, "created_at": datetime.now(timezone.utc).isoformat(),
        "classification": classification, "status": "blocked", "protocol": protocol,
        "audit": audit, "registrations": {run_id: {"name": acc.name, **acc.evidence} for run_id, acc in accounts.items()},
        "assumptions": accounts[protocol["baseline_run_id"]].assumptions if protocol["baseline_run_id"] in accounts else None,
        "method": {
            "calendar": "exact_match_of_registered_daily_records",
            "annualization_sessions": 252,
            "ranking_tie_break": "run_id_ascending",
            "first_session_basis": "prior_run_close_or_registered_initial_cash",
            "cost_basis": "net_equity_using_recorded_effective_settings",
            "limits": [
                "同日历只核对已登记日账，范围内共同缺失的日期需要独立行情证据。",
                "已完成策略的源码因果性、样本暴露及盘中动态成本无法由日账独立举证。",
                "滚动仅比较各回测已有的账本区间收益，未模拟换策略时的资金、持仓或订单交接。",
                "时间区块可能相关，检验和热图均属探索性证据。",
            ],
        },
    }


def _paired(audit):
    return all(item["status"] == "paired" for item in audit)


def _download(payload, name):
    return JSONResponse(payload, headers={"Content-Disposition": f'attachment; filename="{name}.json"'})


def _after_freeze(freeze_time, account):
    try:
        finished = datetime.fromisoformat(account.evidence["finished_at"])
        return finished.tzinfo is not None and finished > datetime.fromisoformat(freeze_time)
    except (TypeError, ValueError):
        return False


def build_router(runtime, data_root, store, research):
    router = APIRouter(prefix="/api/v2/validation")
    registry = StudyStore(runtime.root)

    @router.get("/robustness")
    def overview(limit: int = Query(100, ge=1, le=500)):
        with store.connection() as db:
            runs = [dict(row) for row in db.execute("""
                SELECT r.id, s.name, v.revision, r.finished_at,
                       COALESCE(json_extract(r.request_json, '$.start_date'),
                                json_extract(r.request_json, '$[0].start_date')) AS start,
                       COALESCE(json_extract(r.request_json, '$.end_date'),
                                json_extract(r.request_json, '$[0].end_date')) AS end
                FROM runs r JOIN artifacts a ON a.run_id=r.id AND a.name=?
                JOIN revisions v ON v.id=r.revision_id JOIN strategies s ON s.id=v.strategy_id
                WHERE r.status='SUCCEEDED' ORDER BY r.created_at DESC, r.id LIMIT ?
            """, (DAILY, limit))]
        return {"runs": runs, "studies": registry.list(limit)}

    @router.get("/robustness/history")
    def historical(download: bool = False):
        payload = history(runtime_module.ROOT)
        return _download(payload, "etf-robustness-evidence") if download else payload

    @router.get("/robustness/studies/{identity}")
    def get_study(identity: StudyId, download: bool = False):
        payload = registry.get(identity)
        return _download(payload, f"robustness-{identity}") if download else payload

    @router.post("/robustness/rolling")
    def roll(body: RollingInput):
        accounts, days, audit = _inputs(runtime, store, body, body.start, body.end)
        protocol = _protocol(body)
        entry = _entry("rolling", protocol, accounts, audit, "historical_review")
        if _paired(audit):
            count = (len(days) - body.train_sessions) // body.test_sessions
            if not 1 <= count <= 240:
                audit.append({"status": "window_count", "message": "数据须覆盖 1 至 240 个完整滚动测试窗。",
                              "sessions": len(days)})
            else:
                entry["result"] = rolling(accounts, days, body.baseline_run_id, protocol["candidate_run_ids"],
                                          body.train_sessions, body.test_sessions, body.criterion, body.axes,
                                          controls=protocol["control_run_ids"])
                entry["status"] = "completed"
        baseline = accounts.get(body.baseline_run_id)
        scope = baseline.evidence["strategy_id"] if baseline and entry["status"] == "completed" else None
        source = baseline.evidence["config"]["strategy_source_sha256"] if scope else None
        return registry.save(entry, {"protocol": protocol, "evidence": entry["registrations"], "audit": audit},
                             scope, source)

    @router.post("/robustness/seals")
    def freeze(body: SealInput):
        accounts, days, audit = _inputs(runtime, store, body, body.train_start, body.train_end, exact=True)
        protocol = _protocol(body)
        entry = _entry("seal", protocol, accounts, audit, "historical_review")
        if not _paired(audit) or len(days) < 20:
            if _paired(audit):
                audit.append({"status": "training_length", "message": "封存选参至少需要 20 个共同训练日。"})
            return registry.save(entry, {"protocol": protocol, "evidence": entry["registrations"], "audit": audit})
        train = {run_id: daily_logs(account, days) for run_id, account in accounts.items()}
        ranks = rank(protocol["candidate_run_ids"], train, body.criterion)
        selected = ranks[0]["run_id"]
        baseline = accounts[body.baseline_run_id]
        # All results from dates already reached by freeze time stay retrospective.
        classification = ("historical_review" if body.previously_viewed or body.test_start <=
                          datetime.fromisoformat(entry["created_at"]).astimezone(SHANGHAI).date() else "prospective_lock")
        selection = {
            "selected_run_id": selected, "selected_config_sha256": accounts[selected].evidence["config_sha256"],
            "baseline_config_sha256": baseline.evidence["config_sha256"],
            "train_rank": ranks, "baseline_train": metrics(train[body.baseline_run_id]), "sessions": len(days),
        }
        entry.update(status="frozen", selection=selection, classification=classification, freeze_classification=classification)
        entry["selection_sha256"] = _selection_digest(entry)
        return registry.save(entry, protocol, baseline.evidence["strategy_id"],
                             baseline.evidence["config"]["strategy_source_sha256"])

    @router.post("/robustness/seals/{identity}/evaluate")
    def evaluate(identity: StudyId, body: RevealInput):
        study = registry.get(identity)
        if study["kind"] != "seal" or study["status"] != "frozen":
            raise HTTPException(409, "该记录没有待揭晓的封存选择。")
        if body.baseline_run_id == body.selected_run_id:
            raise HTTPException(422, "原版和选中候选须使用两个独立回测。")
        protocol, selection = study["protocol"], study["selection"]
        start, end = date.fromisoformat(protocol["test_start"]), date.fromisoformat(protocol["test_end"])
        if end > datetime.now(SHANGHAI).date():
            raise HTTPException(409, "封存测试期间尚未结束。")
        accounts, days, audit = collect(runtime, store, body.baseline_run_id, [body.selected_run_id], start, end, exact=True)
        for run_id, sha in ((body.baseline_run_id, selection["baseline_config_sha256"]),
                            (body.selected_run_id, selection["selected_config_sha256"])):
            if run_id not in accounts:
                continue
            account = accounts[run_id]
            frozen = study["registrations"][protocol["baseline_run_id"]]["assumptions_sha256"]
            if account.evidence["config_sha256"] != sha or account.evidence["assumptions_sha256"] != frozen:
                audit.append({"run_id": run_id, "status": "freeze_mismatch",
                              "message": "测试运行与封存版本、参数或成本执行假设不一致。"})
        if _paired(audit) and len(days) < 5:
            audit.append({"status": "test_length", "message": "独立测试至少需要 5 个共同交易日。"})
        attempt = {"at": datetime.now(timezone.utc).isoformat(), "request": body.model_dump(mode="json"), "audit": audit,
                   "registrations": {run_id: {"name": acc.name, **acc.evidence} for run_id, acc in accounts.items()}}
        if not _paired(audit):
            return registry.reveal(identity, attempt, None)
        baseline = daily_logs(accounts[body.baseline_run_id], days)
        selected = daily_logs(accounts[body.selected_run_id], days)
        base_metrics, selected_metrics = metrics(baseline), metrics(selected)
        prospective = study["classification"] == "prospective_lock" and not body.previously_viewed and all(
            _after_freeze(study["created_at"], account) for account in accounts.values()
        )
        result = {
            **attempt, "test_start": days[0].isoformat(), "test_end": days[-1].isoformat(),
            "sessions": len(days), "baseline_test": base_metrics, "selected_test": selected_metrics,
            "excess": selected_metrics["total_return"] - base_metrics["total_return"],
            "inference": inference({body.selected_run_id: [a - b for a, b in zip(selected, baseline, strict=True)]}),
        }
        return registry.reveal(identity, attempt, {
            "status": "evaluated", "classification": "prospective_lock" if prospective else "historical_review",
            "result": result,
        })

    return router
