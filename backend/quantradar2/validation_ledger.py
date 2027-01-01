"""Append-only experiment families and integrity checks for local research."""
from __future__ import annotations

import sqlite3
import stat
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .storage import encode, now
from .validation_ledger_evidence import (
    EvidenceReader, IDENTITY, SHA256, checksum, config_view, data_view, digest, iso, is_redirect,
    json_value, metadata_run, obj, parameter_view, read_metadata, valid,
)

MANUAL_FAMILY = r"manual-[0-9a-f]{32}"
DecisionKind = Literal["selected", "rejected", "insufficient", "pending"]
Reason = Literal["performance", "risk", "cost", "capacity", "not_comparable", "data_gap", "setup",
                 "duplicate", "stopped", "not_planned", "other"]


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Decision(InputModel):
    status: DecisionKind
    reason: Reason | None = None


class StudyRegistration(InputModel):
    previous_snapshot_id: str | None = Field(None, pattern=f"^{IDENTITY}$")
    decisions: dict[str, Decision] | None = Field(None, max_length=5000)
    conclusion: Literal["pending", "none_selected", "insufficient"] | None = None


class BatchRegistration(InputModel):
    study_ids: list[str] | None = None


class UnrunTrial(InputModel):
    trial_id: str = Field(pattern=f"^{IDENTITY}$")
    state: Literal["not_run", "rejected", "missing"]
    reason: Reason


class ManualRegistration(StudyRegistration):
    family_id: str = Field(pattern=f"^{MANUAL_FAMILY}$")
    run_ids: list[str] = Field(default_factory=list, max_length=500)
    unrun: list[UnrunTrial] = Field(default_factory=list, max_length=500)


def body_input(model):
    # The default request validation handler echoes invalid input, including free text.
    async def parse(request: Request):
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > 1024 * 1024:
                raise HTTPException(413, "登记请求过大。")
            raw.extend(chunk)
        try:
            return model.model_validate_json(bytes(raw) if raw else b"{}")
        except ValidationError:
            raise HTTPException(400, "登记字段或取值无效。请检查编号、状态与原因。") from None

    return parse


def missing():
    return HTTPException(404, "登记记录或研究快照不存在。")


def require_ids(values):
    if any(not valid(value) for value in values) or len(set(values)) != len(values):
        raise HTTPException(400, "编号格式无效或重复。")


def summary(record):
    return {key: record[key] for key in (
        "id", "family_id", "sequence", "registered_at", "sha256", "source", "conclusion", "counts",
    )}


class Ledger:
    def __init__(self, root):
        self.directory = Path(root).resolve() / "validation"
        self.path = self.directory / "experiment-ledger.sqlite3"

    def check_location(self):
        sidecars = [self.path.with_name(self.path.name + suffix) for suffix in ("-wal", "-shm", "-journal")]
        for path in (self.directory, self.path, *sidecars):
            try:
                info = path.lstat()
            except FileNotFoundError:
                continue
            correct_type = (stat.S_ISDIR(info.st_mode) if path == self.directory
                            else stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
            if is_redirect(info) or not correct_type:
                raise HTTPException(409, "实验登记库的位置无效。")

    @contextmanager
    def connect(self, *, write=False):
        self.check_location()
        if not self.path.is_file() and not write:
            yield None
            return
        if write:
            self.directory.mkdir(exist_ok=True, parents=True)
        database = sqlite3.connect(self.path if write else self.path.as_uri() + "?mode=ro", uri=not write, timeout=15)
        database.row_factory = sqlite3.Row
        try:
            if write:
                database.execute("PRAGMA journal_mode=WAL")
                database.executescript("""
                    CREATE TABLE IF NOT EXISTS snapshots (
                        id TEXT PRIMARY KEY, family_id TEXT NOT NULL, sequence INTEGER NOT NULL,
                        sha256 TEXT NOT NULL, body TEXT NOT NULL, UNIQUE(family_id, sequence));
                    CREATE TRIGGER IF NOT EXISTS snapshots_no_update BEFORE UPDATE ON snapshots
                        BEGIN SELECT RAISE(ABORT, 'Snapshots are append-only'); END;
                    CREATE TRIGGER IF NOT EXISTS snapshots_no_delete BEFORE DELETE ON snapshots
                        BEGIN SELECT RAISE(ABORT, 'Snapshots are append-only'); END;
                    CREATE TRIGGER IF NOT EXISTS snapshots_no_replace BEFORE INSERT ON snapshots
                        WHEN EXISTS(SELECT 1 FROM snapshots WHERE id=NEW.id OR
                                    (family_id=NEW.family_id AND sequence=NEW.sequence))
                        BEGIN SELECT RAISE(ABORT, 'Snapshots are append-only'); END;
                """)
                database.execute("BEGIN IMMEDIATE")
            else:
                database.execute("PRAGMA query_only=ON")
                database.execute("BEGIN")
            yield database
            database.commit()
        except BaseException:
            database.rollback()
            raise
        finally:
            database.close()

    @staticmethod
    def decode(row):
        body = obj(json_value(row["body"]))
        if body.get("id") != row["id"] or body.get("family_id") != row["family_id"] or (
            body.get("sequence") != row["sequence"] or checksum(body) != row["sha256"]
        ):
            raise HTTPException(409, "登记快照校验失败。")
        return dict(body, sha256=row["sha256"])

    @staticmethod
    def exists(database):
        return database is not None and database.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='snapshots'"
        ).fetchone() is not None

    def heads(self, family_ids):
        with self.connect() as db:
            if not self.exists(db):
                return {}
            heads = {}
            for family_id in family_ids:
                row = db.execute("SELECT * FROM snapshots WHERE family_id=? ORDER BY sequence DESC LIMIT 1",
                                 (family_id,)).fetchone()
                if row:
                    heads[family_id] = self.decode(row)
            return heads

    def list(self, limit, offset):
        with self.connect() as db:
            if not self.exists(db):
                return {"items": [], "total": 0}
            total = db.execute("SELECT count(*) FROM snapshots").fetchone()[0]
            rows = db.execute("SELECT * FROM snapshots ORDER BY rowid DESC LIMIT ? OFFSET ?", (limit, offset))
            return {"items": [summary(self.decode(row)) for row in rows], "total": total}

    def record(self, identity, *, verify=False):
        if not valid(identity):
            raise missing()
        with self.connect() as db:
            if not self.exists(db):
                raise missing()
            row = db.execute("SELECT * FROM snapshots WHERE id=?", (identity,)).fetchone()
            if not row:
                raise missing()
            record = self.decode(row)
            if verify:
                previous_id = previous_sha256 = None
                count = 0
                for member in db.execute("SELECT * FROM snapshots WHERE family_id=? AND sequence<=? ORDER BY sequence",
                                         (record["family_id"], record["sequence"])):
                    count += 1
                    snapshot = self.decode(member)
                    if (snapshot["sequence"] != count or snapshot["previous_id"] != previous_id
                            or snapshot["previous_sha256"] != previous_sha256):
                        raise HTTPException(409, "登记快照的历史校验链不完整。")
                    previous_id, previous_sha256 = snapshot["id"], snapshot["sha256"]
            return record

    def append(self, registrations):
        if not registrations:
            return []
        records = []
        with self.connect(write=True) as db:
            for (family_id, body, expected_id) in registrations:
                row = db.execute("SELECT * FROM snapshots WHERE family_id=? ORDER BY sequence DESC LIMIT 1",
                                 (family_id,)).fetchone()
                previous = self.decode(row) if row else None
                body_sha = digest(body)
                if previous and previous["content_sha256"] == body_sha:
                    records.append(previous)
                    continue
                if expected_id != (previous["id"] if previous else None):
                    raise HTTPException(409, "这组实验已有较新快照。请打开最新快照后再登记。")
                identity = uuid.uuid4().hex
                sequence = previous["sequence"] + 1 if previous else 1
                record = dict(body, schema_version=1, id=identity, family_id=family_id, sequence=sequence,
                              registered_at=now(), previous_id=expected_id, content_sha256=body_sha,
                              previous_sha256=previous["sha256"] if previous else None)
                sha = digest(record)
                db.execute("INSERT INTO snapshots VALUES (?,?,?,?,?)", (identity, family_id, sequence, sha, encode(record)))
                records.append(dict(record, sha256=sha))
        return records


def placeholder(state, issue):
    return {"state": state, "issues": [issue], "run": None, "metrics": None}


def study_rows(store, identity):
    if not valid(identity):
        raise missing()
    # Match Research.study membership while keeping broken attachments visible.
    with read_metadata(store) as db:
        study = db.execute("SELECT * FROM research_studies WHERE id=?", (identity,)).fetchone()
        if study is None:
            raise missing()
        experiments = db.execute("SELECT * FROM research_experiments WHERE study_id=? ORDER BY created_at,rowid",
                                 (identity,)).fetchall()
        return study, [(row, metadata_run(db, row["run_id"]) if valid(row["run_id"]) else None) for row in experiments]


def recorded_evaluation(note):
    conclusion = note.get("conclusion")
    prefix = "QuantRadar固定条件检查："
    if not isinstance(conclusion, str) or not conclusion.startswith(prefix):
        return None
    evaluation = obj(json_value(conclusion[len(prefix):]))
    outcome = evaluation.get("outcome")
    if outcome not in ("PASS", "FAIL", "OBSERVED", "INSUFFICIENT"):
        return None
    checks = obj(evaluation.get("checks"))
    return {"outcome": outcome, "checks": {name: checks[name] for name in ("max_drawdown", "minimum_annual_return")
                                            if type(checks.get(name)) is bool}}


def capture_study(reader, store, identity):
    raw, experiments = study_rows(store, identity)
    source = obj(json_value(raw["body_json"]))
    config = obj(source.get("run_config"))
    data = data_view(config.get("data_check"))
    revision_id = source.get("revision_id")
    revision, _ = reader.strategy(revision_id if valid(revision_id) else None)
    notes = []
    raw_notes = source.get("notes")
    experiment_ids = {row["id"] for row, _ in experiments}
    for note in raw_notes if isinstance(raw_notes, list) else []:
        note = obj(note)
        links = note.get("experiment_ids")
        notes.append({"sha256": checksum(note), "conclusion_sha256": checksum(note.get("conclusion")),
                      "evaluation": recorded_evaluation(note),
                      "created_at": iso(note.get("created_at"), timestamp=True),
                      "experiment_ids": [value for value in links if valid(value) and value in experiment_ids]
                      if isinstance(links, list) else []})
    study = {"id": identity, "created_at": iso(raw["created_at"], timestamp=True),
             "sha256": checksum(source), "configuration": config_view(config), "config_sha256": checksum(config),
             "strategy": revision, "data_check": data, "notes": notes}
    trials = []
    for row, metadata in experiments:
        body = obj(json_value(row["body_json"]))
        parameters = obj(body.get("parameters"))
        planned = dict(config, extras=dict(obj(config.get("extras")), **parameters))
        if row["run_id"]:
            observed = reader.run(row["run_id"], metadata, planned, revision_id)
        elif data["status"] == "blocked":
            observed = placeholder("rejected", "study_data_gate_blocked")
        elif data["status"] == "pending":
            observed = placeholder("not_run", "study_data_gate_pending")
        else:
            observed = placeholder("not_run", "no_run_attached")
        trial_id = row["id"] if valid(row["id"]) else digest(row["id"])[:32]
        trials.append(dict(observed, id=trial_id, run_id=row["run_id"] if valid(row["run_id"]) else None,
                           created_at=iso(row["created_at"], timestamp=True), experiment_sha256=checksum(body),
                           reason_sha256=checksum(body.get("reason")), parameters=parameter_view(parameters),
                           planned_configuration_sha256=checksum(planned)))
    return study, trials


def capture_manual(reader, store, run_ids, unrun, *, require_new=()):
    with read_metadata(store) as db:
        metadata = {run_id: metadata_run(db, run_id) for run_id in run_ids}
    if any(metadata[identity] is None for identity in require_new):
        raise HTTPException(404, "指定运行不在当前工作区。")
    trials = [dict(reader.run(run_id, metadata[run_id]), id=run_id, run_id=run_id) for run_id in run_ids]
    trials.extend(dict(placeholder(item["state"], "manual_unrun"), id=item["trial_id"], run_id=None,
                       unrun=item) for item in unrun)
    return trials


def previous_decisions(trials, previous):
    if previous is None:
        return {}
    states = {trial["id"]: trial["state"] for trial in trials}
    decisions = {}
    for trial in previous["trials"]:
        decision = trial.get("decision")
        if trial["id"] in states and decision:
            if decision["status"] == "selected" and states[trial["id"]] != "verified":
                decision = {"status": "insufficient", "reason": "data_gap"}
            decisions[trial["id"]] = Decision.model_validate(decision)
    return decisions


def assemble(source, study, trials, decisions, conclusion):
    if decisions.keys() - {trial["id"] for trial in trials}:
        raise HTTPException(400, "研究判断引用了本组以外的试验。")
    selected = []
    requested_conclusion = conclusion
    for trial in trials:
        decision = decisions.get(trial["id"])
        if decision and decision.status in ("rejected", "insufficient") and not decision.reason:
            raise HTTPException(400, "落选与证据不足须登记原因。")
        if decision and decision.status == "selected":
            if trial["state"] != "verified":
                raise HTTPException(400, "只有证据完整的试验可以登记为最终选择。")
            selected.append(trial["id"])
        trial["decision"] = decision.model_dump() if decision else None
    if len(selected) > 1 or (selected and conclusion != "pending"):
        raise HTTPException(400, "每份快照最多登记一个最终选择，请检查组结论。")
    counts = {"total": len(trials), "observed": sum(trial["run"] is not None for trial in trials), "states": {}}
    for trial in trials:
        counts["states"][trial["state"]] = counts["states"].get(trial["state"], 0) + 1
    if selected:
        conclusion = "selected"
    elif conclusion == "pending" and not any(trial["state"] in {"verified", "pending"} for trial in trials):
        conclusion = "insufficient"
    return {"source": source, "study": study, "trials": trials, "counts": counts,
            "conclusion": {"status": conclusion, "review_status": requested_conclusion,
                           "selected_trial_id": selected[0] if selected else None}}


def prepare_registration(source, study, trials, previous, body):
    decisions = body.decisions if body.decisions is not None else previous_decisions(trials, previous)
    conclusion = body.conclusion or (previous["conclusion"]["review_status"] if previous else "pending")
    return assemble(source, study, trials, decisions, conclusion)


def source_projection(trials):
    return {trial["id"]: {key: val for key, val in trial.items() if key != "decision"} for trial in trials}


def source_verification(record, runtime, store):
    reader = EvidenceReader(runtime, store)
    if record["source"] == "study":
        try:
            study, trials = capture_study(reader, store, record["study"]["id"])
        except HTTPException as error:
            if error.status_code != 404:
                raise
            study, trials = None, []
    else:
        study = None
        trials = capture_manual(reader, store, [trial["run_id"] for trial in record["trials"] if trial["run_id"]],
                                [trial["unrun"] for trial in record["trials"] if "unrun" in trial])
    original = source_projection(record["trials"])
    current = source_projection(trials)
    checks = [{"id": identity, "status": "same" if current.get(identity) == trial else
               "changed" if identity in current else "missing", "registered_state": trial["state"],
               "current_state": current.get(identity, {}).get("state"),
               "current_issues": current.get(identity, {}).get("issues", [])} for identity, trial in original.items()]
    added = [identity for identity in current if identity not in original]
    study_changed = study != record["study"]
    return {"snapshot_id": record["id"], "sha256": record["sha256"], "archive": "verified",
            "source": "same" if not (study_changed or added or current != original) else "changed",
            "study_changed": study_changed, "added_trial_ids": added, "trials": checks}


def downloadable(value, filename):
    return Response(encode(value) + "\n", media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"})


def page_value(value, default, low, high):
    if value is None:
        return default
    if not valid(value, r"[0-9]{1,9}") or not low <= int(value) <= high:
        raise HTTPException(400, "分页范围无效。")
    return int(value)


def build_router(runtime, data_root, store, research):
    router = APIRouter(prefix="/api/v2/validation")
    ledger = Ledger(runtime.root)

    @router.get("/ledger")
    def history(request: Request):
        return ledger.list(page_value(request.query_params.get("limit"), 25, 1, 100),
                           page_value(request.query_params.get("offset"), 0, 0, 100000000))

    @router.get("/ledger/studies")
    def studies():
        items = research.studies()
        return [{"id": item["id"], "created_at": iso(item.get("created_at"), timestamp=True),
                 "configuration": config_view(obj(item.get("run_config")))} for item in items if valid(item.get("id"))]

    @router.post("/ledger/studies")
    def register_studies(body: BatchRegistration = Depends(body_input(BatchRegistration))):
        study_ids = body.study_ids if body.study_ids is not None else [item["id"] for item in research.studies()]
        require_ids(study_ids)
        heads = ledger.heads(["study-" + identity for identity in study_ids])
        reader = EvidenceReader(runtime, store)
        registrations = []
        for identity in study_ids:
            family_id = "study-" + identity
            previous = heads.get(family_id)
            study, trials = capture_study(reader, store, identity)
            record = prepare_registration("study", study, trials, previous, StudyRegistration())
            registrations.append((family_id, record, previous["id"] if previous else None))
        return {"items": [summary(record) for record in ledger.append(registrations)]}

    @router.post("/ledger/studies/{study_id}")
    def register_study(study_id: str, body: StudyRegistration = Depends(body_input(StudyRegistration))):
        if not valid(study_id):
            raise missing()
        family_id = "study-" + study_id
        previous = ledger.heads([family_id]).get(family_id)
        # Capture a head before calculating the snapshot so stale concurrent writes fail closed.
        expected_id = body.previous_snapshot_id if body.previous_snapshot_id else None
        if not expected_id and previous:
            if body.decisions is not None or body.conclusion is not None:
                raise HTTPException(409, "请从最新快照续登研究判断。")
            expected_id = previous["id"]
        study, trials = capture_study(EvidenceReader(runtime, store), store, study_id)
        return ledger.append([(family_id, prepare_registration("study", study, trials, previous, body), expected_id)])[0]

    @router.post("/ledger/manual")
    def register_manual(body: ManualRegistration = Depends(body_input(ManualRegistration))):
        require_ids(body.run_ids + [trial.trial_id for trial in body.unrun])
        previous = ledger.heads([body.family_id]).get(body.family_id)
        old_runs = [trial["run_id"] for trial in previous["trials"] if trial["run_id"]] if previous else []
        unrun = {trial["id"]: trial["unrun"] for trial in previous["trials"] if "unrun" in trial} if previous else {}
        for trial in body.unrun:
            unrun[trial.trial_id] = trial.model_dump()
        run_ids = list(dict.fromkeys(old_runs + body.run_ids))
        require_ids(run_ids + list(unrun))
        if not run_ids and not unrun:
            raise HTTPException(400, "请添加已有运行或一项未取得结果的试验。")
        trials = capture_manual(EvidenceReader(runtime, store), store, run_ids, unrun.values(),
                                require_new=set(run_ids) - set(old_runs))
        record = prepare_registration("manual", None, trials, previous, body)
        return ledger.append([(body.family_id, record, body.previous_snapshot_id)])[0]

    @router.get("/ledger/{snapshot_id}")
    def record(snapshot_id: str):
        return ledger.record(snapshot_id)

    @router.get("/ledger/{snapshot_id}/verify")
    def verify(snapshot_id: str):
        return source_verification(ledger.record(snapshot_id, verify=True), runtime, store)

    @router.get("/ledger/{snapshot_id}/export")
    def export(snapshot_id: str):
        return downloadable(ledger.record(snapshot_id, verify=True), f"validation-evidence-{snapshot_id}.json")

    @router.get("/ledger/{snapshot_id}/results")
    def results(snapshot_id: str):
        record = ledger.record(snapshot_id, verify=True)
        fields = ("id", "run_id", "state", "issues", "metrics", "decision", "notices")
        value = dict(summary(record), trials=[{key: trial[key] for key in fields if key in trial}
                                              for trial in record["trials"]])
        return downloadable(value, f"validation-results-{snapshot_id}.json")

    return router
