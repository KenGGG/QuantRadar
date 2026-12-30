"""C 研究档案：固定清单的幂等导入、本地笔记与人工阶段。

来源（原始中文字段、ID、来源行、工作簿指纹）与人工标注（note / stage）分离存放。
阶段只表示研究流程，不产生任何实盘资格。数据库独立于已有 metadata.sqlite3。
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, field_validator

MANIFEST_REL = "focus-20261213/library.json"
DB_NAME = "decision-archive.sqlite3"

# 研究流程阶段，与来源 status 无关，也不代表可交易。
STAGES = ("待核", "研读中", "有证据", "证据不足", "已归档")
DEFAULT_STAGE = STAGES[0]
STAGE_NOTICE = "阶段仅用于研究流程，不产生实盘资格。"
INDEX_NOTICE = "本档案是整理过的研究索引，非论文原文。"
LINK_FIELDS = ("link", "video", "pair")
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*:")
# 只用可在 PATCH 路径中稳定定位的 ID；真实清单的 Q001 形式天然兼容。
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")


def archive_db_path(runtime) -> Path:
    """独立于现有库的档案文件路径，仅由 runtime.root 决定。"""
    return Path(runtime.root) / DB_NAME


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _read_manifest(research_root: Path):
    """只读固定清单，返回 (来源描述, entries 或 None)。不上传、不硬编码内容。"""
    path = Path(research_root) / Path(MANIFEST_REL)
    source = {
        "label": MANIFEST_REL,
        "available": False,
        "sha": None,
        "file_sha256": None,
        "entries": 0,
        "warning": None,
    }
    if not path.is_file():
        source["warning"] = "研究清单不存在：focus-20261213/library.json"
        return source, None
    try:
        raw = path.read_bytes()
        data = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        source["warning"] = "研究清单无法读取或不是有效 JSON"
        return source, None
    if not isinstance(data, dict):
        source["warning"] = "研究清单根节点必须是对象"
        return source, None
    source["available"] = True
    source["file_sha256"] = hashlib.sha256(raw).hexdigest()
    sha = data.get("sha")
    source["sha"] = sha if isinstance(sha, str) and sha else None
    entries = data.get("entries")
    if not isinstance(entries, list):
        source["warning"] = "研究清单缺少 entries 数组"
        return source, None
    source["entries"] = len(entries)
    return source, entries


def _unsafe_link(value) -> bool:
    """拒绝非 http(s) 链接、缺失主机、内嵌凭据；普通中文文本不算链接。"""
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not text:
        return False
    looks_like_url = "://" in text or text.startswith("//") or bool(_SCHEME.match(text))
    if not looks_like_url:
        return False
    try:
        parts = urlsplit(text)
    except ValueError:
        return True
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return True
    return "@" in parts.netloc


def _validate_entries(entries, sha) -> list[dict]:
    """整批校验，任何一条非法即整体拒绝，导入方在校验通过前不写库。"""
    if not isinstance(entries, list):
        raise ValueError("研究清单缺少 entries 数组")
    validated = []
    seen = set()
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise ValueError(f"第 {index + 1} 条记录不是对象")
        identity = entry.get("id")
        if not isinstance(identity, str) or not identity.strip():
            raise ValueError(f"第 {index + 1} 条记录缺少有效 ID")
        identity = identity.strip()
        if not _ID_RE.fullmatch(identity):
            raise ValueError(f"第 {index + 1} 条记录 ID 不合法：{identity}")
        if identity in seen:
            raise ValueError(f"重复 ID：{identity}")
        seen.add(identity)
        title = entry.get("title")
        if not isinstance(title, str) or not title.strip():
            raise ValueError(f"记录 {identity} 标题为空")
        for field in LINK_FIELDS:
            if _unsafe_link(entry.get(field)):
                raise ValueError(f"记录 {identity} 的 {field} 不是安全的 http(s) 链接")
        line = entry.get("line")
        # 原始字段逐字保留在 payload 中，列值只用于检索与展示。
        validated.append({
            "id": identity,
            "title": title,
            "payload_json": json.dumps(entry, ensure_ascii=False, sort_keys=True, allow_nan=False),
            "source_sha": sha or "",
            "source_line": line if isinstance(line, int) and not isinstance(line, bool) else None,
            "source_label": entry.get("source") if isinstance(entry.get("source"), str) else "",
        })
    return validated


class _Store:
    def __init__(self, runtime):
        self.path = archive_db_path(runtime)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS decision_archive ("
                "id TEXT PRIMARY KEY, title TEXT NOT NULL, payload_json TEXT NOT NULL, "
                "source_sha TEXT NOT NULL, source_line INTEGER, source_label TEXT, "
                "note TEXT NOT NULL DEFAULT '', stage TEXT NOT NULL DEFAULT '" + DEFAULT_STAGE + "', "
                "imported_at TEXT NOT NULL, updated_at TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS decision_archive_meta ("
                "key TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def import_entries(self, rows, sha, label) -> dict:
        result = {"inserted": 0, "updated": 0, "unchanged": 0}
        stamp = _now()
        with self.connection() as db:
            for row in rows:
                current = db.execute(
                    "SELECT payload_json, source_sha, source_line, source_label "
                    "FROM decision_archive WHERE id = ?", (row["id"],)
                ).fetchone()
                if current is None:
                    db.execute(
                        "INSERT INTO decision_archive (id, title, payload_json, source_sha, "
                        "source_line, source_label, note, stage, imported_at, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, '', ?, ?, ?)",
                        (row["id"], row["title"], row["payload_json"], row["source_sha"],
                         row["source_line"], row["source_label"], DEFAULT_STAGE, stamp, stamp),
                    )
                    result["inserted"] += 1
                elif (
                    current["payload_json"] == row["payload_json"]
                    and current["source_sha"] == row["source_sha"]
                ):
                    result["unchanged"] += 1
                else:
                    # 只更新来源字段；note / stage 是个人标注，重导入不得覆盖。
                    db.execute(
                        "UPDATE decision_archive SET title = ?, payload_json = ?, source_sha = ?, "
                        "source_line = ?, source_label = ?, updated_at = ? WHERE id = ?",
                        (row["title"], row["payload_json"], row["source_sha"],
                         row["source_line"], row["source_label"], stamp, row["id"]),
                    )
                    result["updated"] += 1
            total = db.execute("SELECT COUNT(*) FROM decision_archive").fetchone()[0]
            meta = {"sha": sha, "label": label, "count": total, "at": stamp, **result}
            db.execute(
                "INSERT INTO decision_archive_meta (key, value) VALUES ('last_import', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (json.dumps(meta, ensure_ascii=False),),
            )
        result["total"] = total
        result["sha"] = sha
        return result

    def list_entries(self, q, stage, topic, medium, limit, offset):
        clauses = []
        params = []
        if q:
            # payload_json 覆盖原始描述与证据限制；note 是独立的人工标注列，需显式纳入。
            clauses.append(
                "(lower(id) LIKE ? OR lower(title) LIKE ? OR lower(payload_json) LIKE ? "
                "OR lower(note) LIKE ?)"
            )
            needle = f"%{q.lower()}%"
            params.extend([needle, needle, needle, needle])
        if stage:
            clauses.append("stage = ?")
            params.append(stage)
        # topic / medium 位于原始 JSON 中，按字段片段匹配。
        for field, value in (("topic", topic), ("medium", medium)):
            if value:
                clauses.append("json_extract(payload_json, ?) = ?")
                params.extend([f"$.{field}", value])
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self.connection() as db:
            total = db.execute(
                "SELECT COUNT(*) FROM decision_archive" + where, params
            ).fetchone()[0]
            records = db.execute(
                "SELECT * FROM decision_archive" + where +
                " ORDER BY source_line IS NULL, source_line, id LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()
            meta = db.execute(
                "SELECT value FROM decision_archive_meta WHERE key = 'last_import'"
            ).fetchone()
        return {
            "total": total,
            "items": [_present(record) for record in records],
            "last_import": json.loads(meta["value"]) if meta else None,
        }

    def patch(self, identity, note, stage):
        with self.connection() as db:
            current = db.execute(
                "SELECT * FROM decision_archive WHERE id = ?", (identity,)
            ).fetchone()
            if current is None:
                return None
            db.execute(
                "UPDATE decision_archive SET note = ?, stage = ?, updated_at = ? WHERE id = ?",
                (current["note"] if note is None else note,
                 current["stage"] if stage is None else stage,
                 _now(), identity),
            )
            updated = db.execute(
                "SELECT * FROM decision_archive WHERE id = ?", (identity,)
            ).fetchone()
            return _present(updated)


def _present(record) -> dict:
    item = json.loads(record["payload_json"])
    item.update({
        "note": record["note"],
        "stage": record["stage"],
        "source_sha": record["source_sha"],
        "source_label": record["source_label"],
        "imported_at": record["imported_at"],
        "updated_at": record["updated_at"],
    })
    return item


class _PatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str | None = None
    stage: str | None = None

    @field_validator("stage")
    @classmethod
    def check_stage(cls, value):
        if value is not None and value not in STAGES:
            raise ValueError("非法研究阶段")
        return value

    @field_validator("note")
    @classmethod
    def check_note(cls, value):
        if value is not None and len(value) > 20000:
            raise ValueError("笔记过长")
        return value


def build_router(runtime, research_root: Path) -> APIRouter:
    router = APIRouter(prefix="/api/v2")
    store = _Store(runtime)

    @router.get("/decision/archive")
    def archive_list(
        q: str = Query(""),
        stage: str | None = Query(None),
        topic: str | None = Query(None),
        medium: str | None = Query(None),
        limit: int = Query(100, ge=1, le=1000),
        offset: int = Query(0, ge=0),
    ):
        source, _ = _read_manifest(research_root)
        result = store.list_entries(q.strip().lower(), stage, topic, medium, limit, offset)
        result["source"] = source
        result["stages"] = list(STAGES)
        result["stage_notice"] = STAGE_NOTICE
        result["index_notice"] = INDEX_NOTICE
        return result

    @router.post("/decision/archive/import")
    def archive_import():
        source, entries = _read_manifest(research_root)
        if entries is None:
            raise HTTPException(409, source["warning"] or "研究清单不可用")
        try:
            rows = _validate_entries(entries, source["sha"])
        except (ValueError, TypeError) as error:
            raise HTTPException(409, str(error)) from error
        if not rows:
            raise HTTPException(409, "研究清单没有可导入的记录")
        return store.import_entries(rows, source["sha"], source["label"])

    @router.patch("/decision/archive/{identity}")
    def archive_patch(identity: str, body: _PatchBody):
        if not identity or not _ID_RE.fullmatch(identity):
            raise HTTPException(422, "非法的记录 ID")
        updated = store.patch(identity, body.note, body.stage)
        if updated is None:
            raise HTTPException(404, "研究档案记录不存在")
        return updated

    return router
