"""Local, versioned storage for daily and minute market bars."""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import date, datetime, timezone
from pathlib import Path

_SYMBOL = re.compile(r"[0-9]{6}\.(SH|SZ|BJ)")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}")
_SHA256 = re.compile(r"[0-9a-fA-F]{64}")
_PRICES = ("open", "high", "low", "close")
_QUANTITIES = ("volume", "amount")

_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS bar_versions (
    symbol TEXT NOT NULL,
    frequency TEXT NOT NULL,
    source TEXT NOT NULL,
    version INTEGER NOT NULL,
    start TEXT NOT NULL,
    end TEXT NOT NULL,
    count INTEGER NOT NULL,
    fingerprint TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    snapshot_sha256 TEXT NOT NULL,
    PRIMARY KEY (symbol, frequency, source, version)
) WITHOUT ROWID""",
    """CREATE TABLE IF NOT EXISTS bar_revisions (
    symbol TEXT NOT NULL,
    frequency TEXT NOT NULL,
    source TEXT NOT NULL,
    bar_key TEXT NOT NULL,
    first_version INTEGER NOT NULL,
    until_version INTEGER,
    payload TEXT NOT NULL,
    PRIMARY KEY (symbol, frequency, source, bar_key, first_version),
    FOREIGN KEY (symbol, frequency, source, first_version)
        REFERENCES bar_versions (symbol, frequency, source, version),
    FOREIGN KEY (symbol, frequency, source, until_version)
        REFERENCES bar_versions (symbol, frequency, source, version),
    CHECK (until_version IS NULL OR until_version > first_version)
) WITHOUT ROWID""",
    """CREATE UNIQUE INDEX IF NOT EXISTS bar_current
ON bar_revisions (symbol, frequency, source, bar_key)
WHERE until_version IS NULL""",
)

_METADATA = "symbol, frequency, source, version, start, end, count, fingerprint, updated_at"
_SERIES = "symbol = ? AND frequency = ? AND source = ?"


def _series(symbol: str, frequency: str, source: str) -> tuple[str, str, str]:
    if not isinstance(symbol, str) or not _SYMBOL.fullmatch(symbol):
        raise ValueError("symbol must be six digits followed by .SH, .SZ or .BJ")
    if frequency not in ("daily", "minute"):
        raise ValueError("frequency must be daily or minute")
    if source not in ("qmt_file", "qmt_online", "hithink"):
        raise ValueError("invalid source")
    return symbol, frequency, source


def _date(value: str) -> str:
    if not isinstance(value, str) or not _DATE.fullmatch(value):
        raise ValueError("date must be YYYY-MM-DD")
    date.fromisoformat(value)
    return value


def _validate_json(value: object) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError("JSON object keys must be strings")
            _validate_json(item)
    elif isinstance(value, list):
        for item in value:
            _validate_json(item)
    elif value is not None and not isinstance(value, (str, bool, int, float)):
        raise ValueError("bar fields must contain JSON values")


def _prepare_rows(frequency: str, rows: list[dict]) -> list[tuple[str, str]]:
    if not isinstance(rows, list) or not rows:
        raise ValueError("rows must be a nonempty list")
    prepared = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("each bar must be a dictionary")
        day = _date(row.get("date"))
        key = day
        if frequency == "minute":
            key = row.get("time")
            if not isinstance(key, str) or not _TIME.fullmatch(key) or key[:10] != day:
                raise ValueError("minute time must be YYYY-MM-DD HH:MM:SS on the bar date")
            datetime.fromisoformat(key)
        if prepared and key <= prepared[-1][0]:
            raise ValueError("bars must be strictly ordered with unique timestamps")

        for field in _PRICES + _QUANTITIES:
            value = row.get(field)
            if type(value) not in (int, float) or (type(value) is float and not math.isfinite(value)):
                raise ValueError(f"{field} must be a finite number")
            if value < 0 or (field in _PRICES and value == 0):
                raise ValueError(f"{field} is outside the allowed range")
        if not (
            row["low"] <= min(row["open"], row["close"])
            <= max(row["open"], row["close"]) <= row["high"]
        ):
            raise ValueError("invalid OHLC bounds")
        try:
            _validate_json(row)
            payload = json.dumps(row, allow_nan=False, sort_keys=True, separators=(",", ":"))
        except RecursionError as exc:
            raise ValueError("bar fields must contain finite, acyclic JSON values") from exc
        prepared.append((key, payload))
    return prepared


def _snapshot(db, series, version, *, start=None, end=None):
    """Hash ordered keys and payloads, optionally decoding rows in a date range."""
    if version is None:
        predicate = "until_version IS NULL"
        params = series
    else:
        predicate = "first_version <= ? AND (until_version IS NULL OR until_version > ?)"
        params = (*series, version, version)
    records = db.execute(
        f"""SELECT bar_key, payload FROM bar_revisions
            WHERE {_SERIES} AND {predicate} ORDER BY bar_key""",
        params,
    )
    digest = hashlib.sha256()
    first = last = ""
    count = 0
    selected = []
    for key, payload in records:
        if not isinstance(key, str) or not isinstance(payload, str) or key <= last:
            raise ValueError("bar snapshot integrity check failed")
        day = key[:10]
        if count == 0:
            first = day
        last = key
        count += 1
        # The key and canonical JSON contain no literal newlines.
        digest.update(f"{key}\n{payload}\n".encode("utf-8"))
        if start is not None and start <= day <= end:
            selected.append(payload)
    return (first, last[:10], count, digest.hexdigest()), selected


def _check_snapshot(metadata, snapshot):
    expected = tuple(metadata[field] for field in ("start", "end", "count", "snapshot_sha256"))
    if snapshot != expected:
        raise ValueError("bar snapshot integrity check failed")


class BarStore:
    """Store each changed bar once, with its range of visible versions.

    Versions are per symbol, frequency and source. Metadata describes the entire
    snapshot, with date bounds and the fingerprint of the batch that created
    the version. Ingest compares canonical JSON against the current snapshot.
    History uses inclusive trading dates and verifies the whole snapshot before
    returning any rows, so a missing revision cannot silently expose older data.
    """

    def __init__(self, path: Path):
        self.path = path.resolve()

    @contextmanager
    def _transaction(self, *, write=False):
        if write:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(self.path, timeout=30)
        else:
            if not self.path.exists():
                yield None
                return
            connection = sqlite3.connect(f"{self.path.as_uri()}?mode=ro", uri=True, timeout=30)

        with closing(connection) as db, db:
            db.row_factory = sqlite3.Row
            if write:
                db.execute("PRAGMA foreign_keys = ON")
                db.execute("BEGIN IMMEDIATE")
                for statement in _SCHEMA:
                    db.execute(statement)
            else:
                db.execute("BEGIN")
                # SQLite can expose the empty file before the first writer commits.
                if db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone() is None:
                    yield None
                    return
            yield db

    def ingest(self, symbol: str, frequency: str, source: str, rows: list[dict], *, fingerprint: str) -> dict:
        """Upsert one ordered batch and return snapshot metadata and batch counts."""
        series = _series(symbol, frequency, source)
        if not isinstance(fingerprint, str) or not _SHA256.fullmatch(fingerprint):
            raise ValueError("fingerprint must be a 64-character SHA-256 hex digest")
        prepared = _prepare_rows(frequency, rows)

        with self._transaction(write=True) as db:
            latest = db.execute(
                f"SELECT * FROM bar_versions WHERE {_SERIES} ORDER BY version DESC LIMIT 1",
                series,
            ).fetchone()
            snapshot, _ = _snapshot(db, series, None)
            if latest is not None:
                _check_snapshot(latest, snapshot)
            elif snapshot[2]:
                raise ValueError("bar snapshot has no version metadata")
            current = dict(db.execute(
                f"""SELECT bar_key, payload FROM bar_revisions
                    WHERE {_SERIES} AND until_version IS NULL AND bar_key BETWEEN ? AND ?""",
                (*series, prepared[0][0], prepared[-1][0]),
            ))
            inserted = []
            corrected = []
            for key, payload in prepared:
                if key not in current:
                    inserted.append((key, payload))
                elif payload != current[key]:
                    corrected.append((key, payload))
            stats = {
                "inserted": len(inserted),
                "corrected": len(corrected),
                "unchanged": len(prepared) - len(inserted) - len(corrected),
            }
            if not inserted and not corrected:
                return {**{field: latest[field] for field in _METADATA.split(", ")}, **stats}

            version = 1 if latest is None else latest["version"] + 1
            db.execute("PRAGMA defer_foreign_keys = ON")
            db.executemany(
                f"""UPDATE bar_revisions SET until_version = ?
                    WHERE {_SERIES} AND bar_key = ? AND until_version IS NULL""",
                ((version, *series, key) for key, _ in corrected),
            )
            db.executemany(
                """INSERT INTO bar_revisions
                   (symbol, frequency, source, bar_key, first_version, payload)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                ((*series, key, version, payload) for key, payload in inserted + corrected),
            )
            start, end, count, digest = _snapshot(db, series, None)[0]
            updated_at = datetime.now(timezone.utc).isoformat()
            db.execute(
                f"INSERT INTO bar_versions ({_METADATA}, snapshot_sha256) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (*series, version, start, end, count, fingerprint, updated_at, digest),
            )
            metadata = db.execute(
                f"SELECT {_METADATA} FROM bar_versions WHERE {_SERIES} AND version = ?",
                (*series, version),
            ).fetchone()
            return {**dict(metadata), **stats}

    def history(
        self, symbol: str, frequency: str, source: str, start: str, end: str, *, version: int | None = None,
    ) -> list[dict]:
        """Return bars for the inclusive date range at a version or the current head."""
        series = _series(symbol, frequency, source)
        if _date(start) > _date(end):
            raise ValueError("start must be on or before end")
        if version is not None and (type(version) is not int or not 1 <= version <= 2**63 - 1):
            raise ValueError("version must be a positive SQLite integer")
        with self._transaction() as db:
            if db is None:
                if version is not None:
                    raise ValueError(f"unknown version {version}")
                return []
            if version is None:
                metadata = db.execute(
                    f"SELECT * FROM bar_versions WHERE {_SERIES} ORDER BY version DESC LIMIT 1",
                    series,
                ).fetchone()
            else:
                metadata = db.execute(
                    f"SELECT * FROM bar_versions WHERE {_SERIES} AND version = ?",
                    (*series, version),
                ).fetchone()
            if metadata is None:
                if version is not None:
                    raise ValueError(f"unknown version {version}")
                if _snapshot(db, series, None)[0][2]:
                    raise ValueError("bar snapshot has no version metadata")
                return []
            snapshot, payloads = _snapshot(db, series, version, start=start, end=end)
            _check_snapshot(metadata, snapshot)
            return [json.loads(payload) for payload in payloads]

    def catalog(self) -> list[dict]:
        """List the latest version of each series in series order."""
        with self._transaction() as db:
            if db is None:
                return []
            return [dict(row) for row in db.execute(f"""
                SELECT {_METADATA} FROM bar_versions AS v
                WHERE version = (
                    SELECT MAX(version) FROM bar_versions
                    WHERE symbol = v.symbol AND frequency = v.frequency AND source = v.source
                )
                ORDER BY symbol, frequency, source
            """)]

    def versions(self, symbol: str, frequency: str, source: str) -> list[dict]:
        """List the series' versions in ascending order."""
        series = _series(symbol, frequency, source)
        with self._transaction() as db:
            if db is None:
                return []
            return [dict(row) for row in db.execute(
                f"SELECT {_METADATA} FROM bar_versions WHERE {_SERIES} ORDER BY version", series,
            )]
