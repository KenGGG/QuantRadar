"""Local checkpoints for the single pinned paper strategy. Never store credentials here."""

import json
import sqlite3
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path

from . import live, snapshot


@contextmanager
def exclusive(directory: Path):
    directory.mkdir(parents=True, exist_ok=True)
    # A process exit automatically releases this independent OS-backed lock.
    with closing(sqlite3.connect(directory / "lock.sqlite", timeout=0)) as lock:
        try:
            lock.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError:
            raise RuntimeError("已有盘后检查正在运行。") from None
        with closing(sqlite3.connect(directory / "paper.sqlite", isolation_level=None)) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS runs (
                day TEXT PRIMARY KEY, run_id TEXT NOT NULL, checkpoint TEXT)""")
            yield db


def compute(db, project: Path, day: str, *, reuse=None, refresh=False):
    row = db.execute("SELECT run_id FROM runs WHERE day=?", (day,)).fetchone()
    existing = reuse or (row[0] if row and not refresh else None)
    last = db.execute(
        "SELECT day,checkpoint FROM runs WHERE day <= ? AND checkpoint IS NOT NULL "
        "ORDER BY day DESC LIMIT 1",
        (day,),
    ).fetchone()
    prior = {last[0]: json.loads(last[1])} if last else {}

    def remember(run_id):
        db.execute(
            "INSERT INTO runs(day,run_id) VALUES (?,?) ON CONFLICT(day) "
            "DO UPDATE SET run_id=excluded.run_id",
            (day, run_id),
        )

    report = live.calculate(project, day, prior, existing, remember)
    # A page may only show a report whose digest matches the recorded dispatch.
    # Keep previews separate so recalculation cannot rewrite what Feishu accepted.
    db.execute("""CREATE TABLE IF NOT EXISTS reports (
        day TEXT NOT NULL, digest TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY(day,digest))""")
    db.execute(
        "INSERT OR IGNORE INTO reports VALUES (?,?,?)",
        (day, sha256(report.text.encode()).hexdigest(), report.text),
    )
    if report.run_id:
        remember(report.run_id)
    if report.kind in ("hold", "plan"):
        value = snapshot.checkpoint(project / "var/quantradar2/runs" / report.run_id, day)
        db.execute("UPDATE runs SET checkpoint=? WHERE day=?", (json.dumps(value), day))
    return report
