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
"""

SIGNAL_SELECT = """
SELECT s.data, d.status, d.recorded_at, d.code, d.error,
       EXISTS(SELECT 1 FROM advisory_signals earlier JOIN advisory_deliveries receipt
           ON receipt.signal_id=earlier.id AND receipt.status='accepted'
           WHERE earlier.portfolio_id=s.portfolio_id AND earlier.trade_date=s.trade_date
           AND earlier.rowid<s.rowid AND (s.kind='warning' OR earlier.kind IN ('hold','plan'))) AS covered,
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
        return result

    def portfolios(self):
        with self.connection() as db:
            return [self._portfolio(row) for row in db.execute("SELECT * FROM advisory_portfolios ORDER BY id")]

    def portfolio(self, portfolio_id=PORTFOLIO_ID):
        with self.connection() as db:
            row = db.execute("SELECT * FROM advisory_portfolios WHERE id=?", (portfolio_id,)).fetchone()
            if row is None:
                raise KeyError(portfolio_id)
            return self._portfolio(row)

    def update_portfolio(self, portfolio_id, changes):
        allowed = {"name", "initial_cash", "auto_push_enabled", "push_time"}
        if changes.keys() - allowed:
            raise ValueError("无效的组合设置")
        with self.connection(write=True) as db:
            row = db.execute("SELECT * FROM advisory_portfolios WHERE id=?", (portfolio_id,)).fetchone()
            if row is None:
                raise KeyError(portfolio_id)
            result = self._portfolio(row) | changes
            if changes:
                result["updated_at"] = local_time().isoformat()
                db.execute("""UPDATE advisory_portfolios SET name=:name,initial_cash=:initial_cash,
                    auto_push_enabled=:auto_push_enabled,push_time=:push_time,updated_at=:updated_at WHERE id=:id""", result)
        return result

    @staticmethod
    def _insert_signal(db, signal, digest=None):
        digest = digest or sha256(signal["body"].encode()).hexdigest()
        db.execute("INSERT INTO advisory_signals VALUES (?,?,?,?,?,?,?)",
                   (signal["id"], signal["portfolio_id"], signal["trade_date"], signal["generated_at"],
                    signal["kind"], digest, encode(signal)))

    def add_signal(self, portfolio, day, stamp, report, *, automatic=False):
        signal = dict(id=uuid4().hex, portfolio_id=portfolio["id"], trade_date=day, generated_at=stamp,
                      strategy_name=portfolio["strategy_name"], revision_id=portfolio["revision_id"], **report)
        with self.connection(write=True) as db:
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
        unsent = "suppressed" if row["covered"] else "not_sent"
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

    def previous_close(self, portfolio_id, baseline, day):
        # History can contain many intraday previews and warnings.
        with self.connection() as db:
            row = db.execute("""SELECT s.trade_date, json_extract(s.data, '$.run_id')
                FROM advisory_signals s JOIN advisory_deliveries d ON d.signal_id=s.id
                WHERE s.portfolio_id=? AND s.trade_date>? AND s.trade_date<?
                AND s.kind IN ('hold','plan') AND d.status='accepted'
                AND COALESCE(json_extract(s.data, '$.run_id'), '') != ''
                ORDER BY s.trade_date DESC, d.seq DESC LIMIT 1""", (portfolio_id, baseline, day)).fetchone()
            return tuple(row) if row else None

    def accepted_formal(self, portfolio_id, day):
        with self.connection() as db:
            return db.execute("""SELECT 1 FROM advisory_signals s JOIN advisory_deliveries d ON d.signal_id=s.id
                WHERE s.portfolio_id=? AND s.trade_date=? AND s.kind IN ('hold','plan') AND d.status='accepted'
                LIMIT 1""", (portfolio_id, day)).fetchone() is not None

    def claim_delivery(self, signal, stamp, *, retry=False):
        with self.connection(write=True) as db:
            # There are two daily slots: one warning and one formal report.
            # A changed message or a second process must not create a third post.
            # A warning must never supersede an already delivered recommendation.
            existing = db.execute("""SELECT d.status,d.signal_id FROM advisory_signals s
                JOIN advisory_deliveries d ON d.signal_id=s.id
                WHERE s.portfolio_id=? AND s.trade_date=? AND (?='warning' OR s.kind IN ('hold','plan'))
                AND d.seq=(SELECT MAX(seq) FROM advisory_deliveries WHERE attempt_id=d.attempt_id)
                ORDER BY d.seq DESC""", (signal["portfolio_id"], signal["trade_date"], signal["kind"])).fetchall()
            for row in existing:
                if row["status"] in {"accepted", "sending", "unknown"} or not retry:
                    return None, row["signal_id"], None
            warning_sent = db.execute("""SELECT 1 FROM advisory_signals s JOIN advisory_deliveries d ON d.signal_id=s.id
                WHERE s.portfolio_id=? AND s.trade_date=? AND s.kind='warning' AND d.status='accepted' LIMIT 1""",
                (signal["portfolio_id"], signal["trade_date"])).fetchone()
            body = signal["body"]
            if warning_sent and signal["kind"] in {"plan", "hold"}:
                body = "【数据补齐更新】\n" + body
            attempt = uuid4().hex
            db.execute("""INSERT INTO advisory_deliveries(attempt_id,signal_id,status,recorded_at,body)
                VALUES (?,?,'sending',?,?)""", (attempt, signal["id"], stamp, body))
            return attempt, signal["id"], body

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

    def history(self, execution_id):
        with self.connection() as db:
            if not db.execute("SELECT 1 FROM advisory_executions WHERE id=?", (execution_id,)).fetchone():
                raise KeyError(execution_id)
            rows = db.execute("""SELECT * FROM advisory_execution_edits WHERE execution_id=? ORDER BY seq DESC""",
                              (execution_id,))
            return [dict(id=row["seq"], execution_id=execution_id, action=row["action"], edited_at=row["edited_at"],
                         before=json.loads(row["before_json"]), after=json.loads(row["after_json"])
                         if row["after_json"] is not None else None) for row in rows]
