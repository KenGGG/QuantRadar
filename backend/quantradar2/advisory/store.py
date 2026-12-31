"""SQLite advisory ledger. Recommendations and delivery events are append-only."""

import json
import os
import sqlite3
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from . import GROUP, PORTFOLIO_ID, REVISION_ID, STRATEGY_ID, STRATEGY_NAME, Conflict
from .calendar_rules import local_time

SCHEMA = """
CREATE TABLE IF NOT EXISTS advisory_portfolios (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, strategy_id TEXT NOT NULL, revision_id TEXT NOT NULL,
    strategy_name TEXT NOT NULL, initial_cash REAL NOT NULL, feishu_group TEXT NOT NULL,
    auto_push_enabled INTEGER NOT NULL, push_time TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS advisory_workpapers (
    digest TEXT PRIMARY KEY, payload BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS advisory_signals (
    id TEXT PRIMARY KEY, portfolio_id TEXT NOT NULL REFERENCES advisory_portfolios(id),
    trade_date TEXT NOT NULL, generated_at TEXT NOT NULL, kind TEXT NOT NULL, digest TEXT NOT NULL,
    data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS advisory_signal_digest ON advisory_signals(portfolio_id, trade_date, kind, digest);
CREATE TABLE IF NOT EXISTS advisory_deliveries (
    seq INTEGER PRIMARY KEY, attempt_id TEXT NOT NULL, signal_id TEXT NOT NULL REFERENCES advisory_signals(id),
    status TEXT NOT NULL, recorded_at TEXT NOT NULL, code INTEGER, error TEXT, body TEXT,
    UNIQUE(attempt_id, status)
);
CREATE INDEX IF NOT EXISTS advisory_delivery_signal ON advisory_deliveries(signal_id, seq);
CREATE INDEX IF NOT EXISTS advisory_delivery_attempt ON advisory_deliveries(attempt_id, seq);
CREATE TABLE IF NOT EXISTS advisory_executions (
    id TEXT PRIMARY KEY, portfolio_id TEXT NOT NULL REFERENCES advisory_portfolios(id),
    signal_id TEXT REFERENCES advisory_signals(id), executed_at TEXT NOT NULL, created_at TEXT NOT NULL,
    data TEXT NOT NULL, deleted INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS advisory_executions_portfolio ON advisory_executions(portfolio_id, executed_at);
CREATE TABLE IF NOT EXISTS advisory_execution_edits (
    seq INTEGER PRIMARY KEY, execution_id TEXT NOT NULL REFERENCES advisory_executions(id),
    action TEXT NOT NULL, edited_at TEXT NOT NULL, before_json TEXT NOT NULL, after_json TEXT
);
CREATE TABLE IF NOT EXISTS advisory_migrations (name TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS advisory_bindings (
    portfolio_id TEXT PRIMARY KEY REFERENCES advisory_portfolios(id),
    source_digest TEXT NOT NULL, revision_number INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS advisory_portfolio_edits (
    seq INTEGER PRIMARY KEY, portfolio_id TEXT NOT NULL REFERENCES advisory_portfolios(id),
    action TEXT NOT NULL, edited_at TEXT NOT NULL, before_json TEXT, after_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS advisory_edits_by_portfolio ON advisory_portfolio_edits(portfolio_id, seq);
CREATE INDEX IF NOT EXISTS advisory_signals_by_date ON advisory_signals(portfolio_id, generated_at);

"""

PORTFOLIO_SELECT = """
SELECT p.*, b.revision_number FROM advisory_portfolios p
LEFT JOIN advisory_bindings b ON b.portfolio_id=p.id
"""

SIGNAL_SELECT = """
SELECT s.data, d.status, d.recorded_at, d.code, d.error,
       EXISTS(SELECT 1 FROM advisory_signals earlier JOIN advisory_deliveries receipt
           ON receipt.signal_id=earlier.id AND receipt.status='accepted'
           WHERE earlier.portfolio_id=s.portfolio_id AND earlier.trade_date=s.trade_date
           AND earlier.rowid<s.rowid AND (s.kind='warning' OR earlier.kind IN ('hold','plan','snapshot'))) AS covered,
       (SELECT r.status FROM advisory_signals earlier JOIN advisory_deliveries r ON r.signal_id=earlier.id
         WHERE earlier.portfolio_id=s.portfolio_id AND earlier.trade_date=s.trade_date AND earlier.rowid<s.rowid
           AND (s.kind='warning' OR earlier.kind IN ('hold','plan','snapshot'))
           AND r.status IN ('sending','unknown')
           AND r.seq=(SELECT MAX(final.seq) FROM advisory_deliveries final WHERE final.attempt_id=r.attempt_id)
         ORDER BY r.seq DESC LIMIT 1) AS unresolved,
       (SELECT COUNT(*) FROM advisory_executions e WHERE e.signal_id=s.id AND e.deleted=0) AS linked
FROM advisory_signals s LEFT JOIN advisory_deliveries d ON d.seq=(
    SELECT MAX(seq) FROM advisory_deliveries WHERE signal_id=s.id
)
"""


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def legacy_path(filename):
    root = os.environ.get("LOCALAPPDATA")
    return Path(root) / "QuantRadar2" / "after-close" / filename if root else None


class AdvisoryStore:
    def __init__(self, path, *, import_legacy=True):
        self.path = Path(getattr(path, "root", path)) if not isinstance(path, (Path, str)) else Path(path)
        if self.path.suffix not in {".sqlite", ".sqlite3", ".db"}:
            self.path = self.path / "advisory.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=15)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
        stamp = local_time().isoformat()
        with self.connection(write=True) as db:
            db.execute("INSERT OR IGNORE INTO advisory_portfolios VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                       (PORTFOLIO_ID, f"{STRATEGY_NAME} · 投资建议跟踪", STRATEGY_ID, REVISION_ID,
                        STRATEGY_NAME, 1_000_000.0, GROUP, 1, "17:15", stamp, stamp))
            if not db.execute("SELECT 1 FROM advisory_migrations WHERE name='tracking-v1'").fetchone():
                from .engine import SOURCE_SHA
                db.execute("INSERT OR IGNORE INTO advisory_bindings VALUES (?,?,?)", (PORTFOLIO_ID, SOURCE_SHA, 1))
                db.execute("INSERT INTO advisory_migrations VALUES ('tracking-v1')")
            if import_legacy:
                self._import_legacy(db)

    @contextmanager
    def connection(self, *, write=False):
        with closing(sqlite3.connect(self.path, timeout=15)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA busy_timeout=15000")
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

    @staticmethod
    def _portfolio(row):
        result = dict(row)
        result["auto_push_enabled"] = bool(result["auto_push_enabled"])
        result["tracking_mode"] = "white_horse" if (
            result["id"] == PORTFOLIO_ID and result["revision_id"] == REVISION_ID and
            result["strategy_id"] == STRATEGY_ID) else "snapshot"
        return result

    def portfolios(self):
        with self.connection() as db:
            return [self._portfolio(row) for row in db.execute(PORTFOLIO_SELECT + " ORDER BY p.created_at, p.id")]

    def portfolio(self, portfolio_id=PORTFOLIO_ID):
        with self.connection() as db:
            row = db.execute(PORTFOLIO_SELECT + " WHERE p.id=?", (portfolio_id,)).fetchone()
            if row is None:
                raise KeyError(portfolio_id)
            return self._portfolio(row)

    def summaries(self):
        with self.connection() as db:
            rows = db.execute("""
                SELECT p.*, b.revision_number,
                    (SELECT COUNT(*) FROM advisory_signals s WHERE s.portfolio_id=p.id) AS signal_count,
                    (SELECT COUNT(*) FROM advisory_executions e
                     WHERE e.portfolio_id=p.id AND e.deleted=0) AS execution_count,
                    (SELECT MAX(generated_at) FROM advisory_signals s WHERE s.portfolio_id=p.id) AS last_signal_at,
                    (SELECT kind FROM advisory_signals s WHERE s.portfolio_id=p.id
                     ORDER BY generated_at DESC, rowid DESC LIMIT 1) AS last_kind
                FROM advisory_portfolios p LEFT JOIN advisory_bindings b ON b.portfolio_id=p.id
                ORDER BY p.created_at,p.id""")
            return [self._portfolio(row) for row in rows]

    def source_digest(self, portfolio_id):
        with self.connection() as db:
            row = db.execute("SELECT source_digest FROM advisory_bindings WHERE portfolio_id=?", (portfolio_id,)).fetchone()
            if not row:
                raise Conflict("缺少跟踪版本，请复核策略绑定")
            return row[0]

    def add_portfolio(self, strategy, revision, digest, name, initial_cash):
        # Revision bindings are immutable. Tracking another revision creates a separate ledger.
        identity = (strategy["id"], revision["id"])
        stamp = local_time().isoformat()
        portfolio_id = uuid4().hex
        with self.connection(write=True) as db:
            if db.execute("SELECT 1 FROM advisory_portfolios WHERE strategy_id=? AND revision_id=?",
                          identity).fetchone():
                raise Conflict("这个策略版本已接入，请打开对应的跟踪记录")
            db.execute("INSERT INTO advisory_portfolios VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                       (portfolio_id, name or strategy["name"], *identity, strategy["name"],
                        initial_cash, GROUP, 0, "17:15", stamp, stamp))
            db.execute("INSERT INTO advisory_bindings VALUES (?,?,?)", (portfolio_id, digest, revision["revision"]))
            result = self._portfolio(db.execute(PORTFOLIO_SELECT + " WHERE p.id=?", (portfolio_id,)).fetchone())
            self._log_portfolio(db, None, result)
            return result

    @staticmethod
    def _log_portfolio(db, before, after):
        db.execute("""INSERT INTO advisory_portfolio_edits(portfolio_id,action,edited_at,before_json,after_json)
                      VALUES (?,?,?,?,?)""", (after["id"], "UPDATE" if before else "CREATE", after["updated_at"],
                                             encode(before) if before else None, encode(after)))

    def portfolio_history(self, portfolio_id, limit=100):
        self.portfolio(portfolio_id)
        with self.connection() as db:
            rows = db.execute("""SELECT * FROM advisory_portfolio_edits WHERE portfolio_id=?
                                 ORDER BY seq DESC LIMIT ?""", (portfolio_id, limit))
            return [dict(id=row["seq"], action=row["action"], edited_at=row["edited_at"],
                         before=json.loads(row["before_json"]) if row["before_json"] else None,
                         after=json.loads(row["after_json"])) for row in rows]

    def update_portfolio(self, portfolio_id, changes):
        allowed = {"name", "initial_cash", "auto_push_enabled", "push_time"}
        if changes.keys() - allowed:
            raise ValueError("无效的组合设置")
        with self.connection(write=True) as db:
            row = db.execute(PORTFOLIO_SELECT + " WHERE p.id=?", (portfolio_id,)).fetchone()
            if row is None:
                raise KeyError(portfolio_id)
            before = self._portfolio(row)
            result = before | changes
            if result != before:
                result["updated_at"] = local_time().isoformat()
                db.execute("""UPDATE advisory_portfolios SET name=:name,initial_cash=:initial_cash,
                    auto_push_enabled=:auto_push_enabled,push_time=:push_time,updated_at=:updated_at WHERE id=:id""", result)
                self._log_portfolio(db, before, result)
        return result

    @staticmethod
    def _insert_signal(db, signal, digest=None):
        digest = digest or sha256(signal["body"].encode()).hexdigest()
        db.execute("INSERT INTO advisory_signals VALUES (?,?,?,?,?,?,?)",
                   (signal["id"], signal["portfolio_id"], signal["trade_date"], signal["generated_at"],
                    signal["kind"], digest, encode(signal)))

    def add_signal(self, portfolio, day, stamp, report, *, automatic=False):
        report = dict(report)
        paper = report.pop("workpaper", None)
        if paper is not None:
            if (paper["run_id"] != report["run_id"] or paper["trade_date"] != day
                    or paper["complete_for_delivery"] != (report["kind"] != "warning")):
                raise Conflict("计算底稿与对应建议不一致")
            paper = paper | dict(portfolio_id=portfolio["id"], strategy_id=portfolio["strategy_id"],
                                 revision_id=portfolio["revision_id"], revision_number=portfolio.get("revision_number"))
            raw = encode(paper).encode("utf-8")
            digest = sha256(raw).hexdigest()
            report["workpaper_digest"] = digest
            report["workpaper_counts"] = paper["counts"]
        signal = dict(id=uuid4().hex, portfolio_id=portfolio["id"], trade_date=day, generated_at=stamp,
                      strategy_name=portfolio["strategy_name"], revision_id=portfolio["revision_id"],
                      portfolio_name=portfolio["name"], revision_number=portfolio.get("revision_number"), **report)
        with self.connection(write=True) as db:
            if paper is not None:
                db.execute("INSERT OR IGNORE INTO advisory_workpapers VALUES (?,?)", (digest, raw))
            if automatic:
                # A check runs every minute. Reuse an unchanged observation instead
                # of burying its delivery receipt under identical unsent signals.
                row = db.execute(SIGNAL_SELECT + """WHERE s.portfolio_id=? AND s.trade_date=?
                    ORDER BY s.rowid DESC LIMIT 1""", (portfolio["id"], day)).fetchone()
                if row:
                    previous = self._signal(row)
                    if all(previous.get(k) == v for k, v in report.items()):
                        return previous
            self._insert_signal(db, signal)
        return self.signal(signal["id"])

    @staticmethod
    def _signal(row):
        signal = json.loads(row["data"])
        unsent = "suppressed" if row["covered"] else (row["unresolved"] or "not_sent")
        if signal.get("pending_run"):
            unsent = "pending_run"
        return signal | dict(
            feishu_status=row["status"] or unsent, feishu_sent_at=row["recorded_at"],
            feishu_code=row["code"], feishu_error=row["error"], linked_execution_count=row["linked"])

    def signals(self, portfolio_id, limit=50):
        with self.connection() as db:
            rows = db.execute(SIGNAL_SELECT + """WHERE s.portfolio_id=? ORDER BY
                s.generated_at DESC, s.rowid DESC LIMIT ?""", (portfolio_id, limit))
            return [self._signal(row) for row in rows]

    def signal(self, signal_id):
        with self.connection() as db:
            row = db.execute(SIGNAL_SELECT + "WHERE s.id=?", (signal_id,)).fetchone()
            if row is None:
                raise KeyError(signal_id)
            return self._signal(row)

    def workpaper(self, signal_id, portfolio_id):
        with self.connection() as db:
            row = db.execute("""SELECT s.data, s.trade_date, p.strategy_id, w.digest, w.payload
                FROM advisory_signals s JOIN advisory_portfolios p ON p.id=s.portfolio_id
                LEFT JOIN advisory_workpapers w ON w.digest=json_extract(s.data, '$.workpaper_digest')
                WHERE s.id=? AND s.portfolio_id=?""", (signal_id, portfolio_id)).fetchone()
        if row is None:
            raise KeyError(signal_id)
        signal = json.loads(row["data"])
        if not signal.get("workpaper_digest"):
            raise KeyError(signal_id)
        if not isinstance(row["payload"], bytes) or sha256(row["payload"]).hexdigest() != row["digest"]:
            raise Conflict("底稿文件缺失或完整性校验失败")
        paper = json.loads(row["payload"])
        if (paper["portfolio_id"] != portfolio_id or paper["trade_date"] != row["trade_date"]
                or paper["strategy_id"] != row["strategy_id"]
                or any(paper[key] != signal.get(key) for key in ("revision_id", "trade_date", "run_id", "portfolio_id"))
                or paper["counts"] != signal.get("workpaper_counts")
                or paper["complete_for_delivery"] != (signal["kind"] != "warning")):
            raise Conflict("底稿与当前组合或运行记录不一致")
        return paper | dict(digest=row["digest"])

    def rank_baseline(self, portfolio_id, revision_id, day):
        """Prefer exactly what was delivered. Never replace a broken receipt with a preview."""
        with self.connection() as db:
            row = db.execute("""
                SELECT s.id, s.kind, EXISTS(
                    SELECT 1 FROM advisory_deliveries d WHERE d.signal_id=s.id AND d.status='accepted'
                ) AS delivered
                FROM advisory_signals s
                WHERE s.portfolio_id=? AND s.trade_date=? AND json_extract(s.data,'$.revision_id')=?
                AND (s.kind IN ('hold','plan') OR
                    (s.kind='warning' AND json_extract(s.data,'$.workpaper_digest') IS NOT NULL))
                ORDER BY s.kind!='warning' DESC, delivered DESC, s.generated_at DESC, s.rowid DESC LIMIT 1
                """, (portfolio_id, day, revision_id)).fetchone()
        if row is None:
            return None, False
        paper = self.workpaper(row["id"], portfolio_id)
        return paper, bool(row["delivered"] and row["kind"] != "warning")

    def latest_observation(self, portfolio_id, revision_id, day):
        """Refresh hints only. The latest known holdings can outlive index membership."""
        with self.connection() as db:
            row = db.execute("""
                SELECT id FROM advisory_signals WHERE portfolio_id=? AND trade_date<=?
                AND json_extract(data,'$.revision_id')=? AND json_extract(data,'$.workpaper_digest') IS NOT NULL
                ORDER BY trade_date DESC, generated_at DESC, rowid DESC LIMIT 1
                """, (portfolio_id, day, revision_id)).fetchone()
        return self.workpaper(row["id"], portfolio_id) if row else None

    def previous_close(self, portfolio_id, baseline, day):
        # History can contain many intraday previews and warnings.
        with self.connection() as db:
            row = db.execute("""SELECT s.trade_date, json_extract(s.data, '$.run_id')
                FROM advisory_signals s JOIN advisory_deliveries d ON d.signal_id=s.id
                WHERE s.portfolio_id=? AND s.trade_date>? AND s.trade_date<?
                AND s.kind IN ('hold','plan','snapshot') AND d.status='accepted'
                AND COALESCE(json_extract(s.data, '$.run_id'), '') != ''
                ORDER BY s.trade_date DESC, d.seq DESC LIMIT 1""", (portfolio_id, baseline, day)).fetchone()
            return tuple(row) if row else None

    def last_snapshot_key(self, portfolio_id, day):
        with self.connection() as db:
            row = db.execute("""SELECT json_extract(s.data, '$.snapshot.parameter_key')
                FROM advisory_signals s JOIN advisory_deliveries d ON d.signal_id=s.id
                WHERE s.portfolio_id=? AND s.trade_date<? AND s.kind='snapshot' AND d.status='accepted'
                ORDER BY s.trade_date DESC, d.seq DESC LIMIT 1""", (portfolio_id, day)).fetchone()
            return (row[0] or "") if row else None

    def accepted_formal(self, portfolio_id, day):
        with self.connection() as db:
            return db.execute("""SELECT 1 FROM advisory_signals s JOIN advisory_deliveries d ON d.signal_id=s.id
                WHERE s.portfolio_id=? AND s.trade_date=? AND s.kind IN ('hold','plan','snapshot') AND d.status='accepted'
                LIMIT 1""", (portfolio_id, day)).fetchone() is not None

    def preview_body(self, signal_id, portfolio_id):
        signal = self.signal(signal_id)
        if signal["portfolio_id"] != portfolio_id:
            raise KeyError(signal_id)
        with self.connection() as db:
            sent = db.execute("""SELECT body FROM advisory_deliveries WHERE signal_id=? AND body IS NOT NULL
                                 ORDER BY seq DESC LIMIT 1""", (signal_id,)).fetchone()
            if sent:
                return sent[0]
            warning = db.execute("""SELECT 1 FROM advisory_signals s JOIN advisory_deliveries d ON d.signal_id=s.id
                WHERE s.portfolio_id=? AND s.trade_date=? AND s.kind='warning' AND d.status='accepted' LIMIT 1""",
                (portfolio_id, signal["trade_date"])).fetchone()
        prefix = "【数据补齐更新】\n" if warning and signal["kind"] in {"plan", "hold", "snapshot"} else ""
        return prefix + signal["body"]

    def claim_delivery(self, signal, stamp, *, retry=False, validate=None):
        with self.connection(write=True) as db:
            latest = db.execute("""SELECT id FROM advisory_signals WHERE portfolio_id=? AND trade_date=?
                                   ORDER BY generated_at DESC, rowid DESC LIMIT 1""",
                                (signal["portfolio_id"], signal["trade_date"])).fetchone()
            if not latest or latest["id"] != signal["id"]:
                raise Conflict("当天已有更新的核验记录，请从最新记录推送")
            # There are two daily slots: one warning and one formal report.
            # A changed message or a second process must not create a third post.
            # A warning must never supersede an already delivered recommendation.
            existing = db.execute("""SELECT d.status,d.signal_id FROM advisory_signals s
                JOIN advisory_deliveries d ON d.signal_id=s.id
                WHERE s.portfolio_id=? AND s.trade_date=? AND (?='warning' OR s.kind IN ('hold','plan','snapshot'))
                AND d.seq=(SELECT MAX(seq) FROM advisory_deliveries WHERE attempt_id=d.attempt_id)
                ORDER BY d.seq DESC""", (signal["portfolio_id"], signal["trade_date"], signal["kind"])).fetchall()
            for row in existing:
                if row["status"] in {"accepted", "sending", "unknown"} or not retry:
                    return None, row["signal_id"], None
            warning_sent = db.execute("""SELECT 1 FROM advisory_signals s JOIN advisory_deliveries d ON d.signal_id=s.id
                WHERE s.portfolio_id=? AND s.trade_date=? AND s.kind='warning' AND d.status='accepted' LIMIT 1""",
                (signal["portfolio_id"], signal["trade_date"])).fetchone()
            body = signal["body"]
            if warning_sent and signal["kind"] in {"plan", "hold", "snapshot"}:
                body = "【数据补齐更新】\n" + body
            # Build the exact payload before reserving a slot and keep the text receipt.
            message = validate(body, signal) if validate is not None else body
            attempt = uuid4().hex
            db.execute("""INSERT INTO advisory_deliveries(attempt_id,signal_id,status,recorded_at,body)
                VALUES (?,?,'sending',?,?)""", (attempt, signal["id"], stamp, body))
            return attempt, signal["id"], message

    def receipt(self, attempt, signal_id, stamp, status, code, error):
        with self.connection(write=True) as db:
            db.execute("""INSERT INTO advisory_deliveries(attempt_id,signal_id,status,recorded_at,code,error)
                VALUES (?,?,?,?,?,?)""", (attempt, signal_id, status, stamp, code, error))

    def _import_legacy(self, db):
        if db.execute("SELECT 1 FROM advisory_migrations WHERE name='paper-receipts'").fetchone():
            return
        if not db.execute("SELECT 1 FROM advisory_signals LIMIT 1").fetchone():
            path = legacy_path("paper.sqlite")
            if path and path.is_file():
                with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=15)) as paper:
                    tables = {row[0] for row in paper.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                    if "notifications" in tables:
                        for day, kind, digest, run_id, status, code, stamp in paper.execute(
                            "SELECT day,kind,digest,run_id,status,code,updated FROM notifications"
                        ):
                            report = paper.execute("SELECT body FROM reports WHERE day=? AND digest=?",
                                                   (day, digest)).fetchone() if "reports" in tables else None
                            body = report[0] if report else None
                            if body is None or sha256(body.encode()).hexdigest() != digest:
                                body = "历史飞书回执，原始建议正文不可用。"
                            signal_id = uuid4().hex
                            signal = dict(id=signal_id, portfolio_id=PORTFOLIO_ID, trade_date=day,
                                          generated_at=stamp, kind=kind, run_id=run_id, market_regime=None,
                                          strategy_name=STRATEGY_NAME, revision_id=REVISION_ID,
                                          title=f"{STRATEGY_NAME} · {day} 盘后建议", body=body, items=[])
                            self._insert_signal(db, signal, digest)
                            db.execute("""INSERT INTO advisory_deliveries(attempt_id,signal_id,status,recorded_at,code)
                                VALUES (?,?,?,?,?)""", (uuid4().hex, signal_id, status, stamp, code))
        db.execute("INSERT INTO advisory_migrations VALUES ('paper-receipts')")

    @staticmethod
    def _executions(db, portfolio_id):
        return [json.loads(row[0]) for row in db.execute("""SELECT data FROM advisory_executions
            WHERE portfolio_id=? AND deleted=0 ORDER BY executed_at DESC, created_at DESC, id DESC""", (portfolio_id,))]

    def executions(self, portfolio_id):
        with self.connection() as db:
            return self._executions(db, portfolio_id)

    @staticmethod
    def _check_positions(rows):
        held = {}
        for row in sorted(rows, key=lambda x: (x["executed_at"], x["created_at"], x["id"])):
            if row["execution_status"] == "SKIPPED" or row["side"] not in {"BUY", "SELL"}:
                continue
            symbol = row["symbol"]
            shares = row["shares"] if row["side"] == "BUY" else -row["shares"]
            held[symbol] = held.get(symbol, 0) + shares
            if held[symbol] < 0:
                raise Conflict(f"{symbol} 卖出数量超过当时持仓，请先补录买入")

    def write_execution(self, *, portfolio_id=None, execution_id=None, normalize=None):
        stamp = local_time().isoformat()
        with self.connection(write=True) as db:
            before = None
            if execution_id:
                row = db.execute("SELECT data FROM advisory_executions WHERE id=? AND deleted=0",
                                 (execution_id,)).fetchone()
                if row is None:
                    raise KeyError(execution_id)
                before = json.loads(row[0])
                if portfolio_id is not None and portfolio_id != before["portfolio_id"]:
                    raise Conflict("执行记录不能移至其他组合")
                portfolio_id = before["portfolio_id"]
            if not db.execute("SELECT 1 FROM advisory_portfolios WHERE id=?", (portfolio_id,)).fetchone():
                raise KeyError(portfolio_id)
            after = None
            if normalize is not None:
                after = normalize(before)
                after.update(id=execution_id or uuid4().hex, portfolio_id=portfolio_id, updated_at=stamp,
                             created_at=before["created_at"] if before else stamp,
                             edit_count=before["edit_count"] + 1 if before else 0)
                if after["signal_id"]:
                    link = db.execute("SELECT 1 FROM advisory_signals WHERE id=? AND portfolio_id=?",
                                      (after["signal_id"], portfolio_id)).fetchone()
                    if link is None:
                        raise ValueError("关联建议不存在或不属于此组合")
                db.execute("""INSERT INTO advisory_executions(id,portfolio_id,signal_id,executed_at,created_at,data)
                    VALUES (?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET signal_id=excluded.signal_id,
                    executed_at=excluded.executed_at,data=excluded.data""",
                    (after["id"], portfolio_id, after["signal_id"], after["executed_at"], after["created_at"], encode(after)))
            else:
                db.execute("UPDATE advisory_executions SET deleted=1 WHERE id=?", (execution_id,))
            rows = self._executions(db, portfolio_id)
            self._check_positions(rows)
            if before:
                db.execute("""INSERT INTO advisory_execution_edits(execution_id,action,edited_at,before_json,after_json)
                    VALUES (?,?,?,?,?)""", (execution_id, "UPDATE" if after else "DELETE", stamp,
                                            encode(before), encode(after) if after else None))
            return after, portfolio_id, rows

    def history(self, execution_id, portfolio_id=PORTFOLIO_ID):
        with self.connection() as db:
            if not db.execute("SELECT 1 FROM advisory_executions WHERE id=? AND portfolio_id=?",
                              (execution_id, portfolio_id)).fetchone():
                raise KeyError(execution_id)
            rows = db.execute("""SELECT * FROM advisory_execution_edits WHERE execution_id=? ORDER BY seq DESC""",
                              (execution_id,))
            return [dict(id=row["seq"], execution_id=execution_id, action=row["action"], edited_at=row["edited_at"],
                         before=json.loads(row["before_json"]), after=json.loads(row["after_json"])
                         if row["after_json"] is not None else None) for row in rows]
