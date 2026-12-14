import hashlib
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from threading import Barrier

import pytest

from quantradar2.hub_store import BarStore

SERIES = ("600000.SH", "daily", "qmt_file")
FIRST = "2026-01-05"
SECOND = "2026-01-06"
THIRD = "2026-01-07"
FOURTH = "2026-01-08"
FP1 = hashlib.sha256(b"first batch").hexdigest()
FP2 = hashlib.sha256(b"second batch").hexdigest()


def bar(day, **fields):
    return {
        "date": day, "open": 10, "high": 12, "low": 9, "close": 11,
        "volume": 200, "amount": 2100.25, **fields,
    }


@pytest.fixture
def store(tmp_path):
    return BarStore(tmp_path / "bars.sqlite")


@pytest.mark.parametrize("parent_exists", [False, True])
def test_uninitialized_store_reads_leave_no_files(tmp_path, parent_exists):
    parent = tmp_path / "hub" / "bars"
    if parent_exists:
        parent.mkdir(parents=True)
    store = BarStore(parent / "market.sqlite")

    assert store.catalog() == []
    assert store.versions(*SERIES) == []
    assert store.history(*SERIES, FIRST, FOURTH) == []
    with pytest.raises(ValueError, match="unknown version"):
        store.history(*SERIES, FIRST, FOURTH, version=1)
    with pytest.raises(ValueError, match="nonempty list"):
        store.ingest(*SERIES, [], fingerprint=FP1)
    if parent_exists:
        assert list(parent.iterdir()) == []
    else:
        assert list(tmp_path.iterdir()) == []

    store.ingest(*SERIES, [bar(FIRST)], fingerprint=FP1)
    assert store.path.is_file()
    assert store.history(*SERIES, FIRST, FOURTH) == [bar(FIRST)]


def test_existing_store_reads_open_read_only_without_ddl(tmp_path, monkeypatch):
    path = tmp_path / "QMT prices #1" / "market.sqlite"
    BarStore(path).ingest(*SERIES, [bar(FIRST)], fingerprint=FP1)
    connect = sqlite3.connect
    statements = []

    def read_only_connect(database, **kwargs):
        assert database == f"{path.resolve().as_uri()}?mode=ro"
        assert kwargs["uri"] is True
        db = connect(database, **kwargs)
        db.set_trace_callback(statements.append)
        return db

    monkeypatch.setattr(sqlite3, "connect", read_only_connect)
    store = BarStore(path)
    assert statements == []
    assert store.catalog() == store.versions(*SERIES)
    assert store.history(*SERIES, FIRST, FOURTH, version=1) == [bar(FIRST)]
    assert statements
    assert all(statement.lstrip().startswith(("BEGIN", "SELECT", "COMMIT")) for statement in statements)
    assert list(path.parent.iterdir()) == [path]


def test_overlap_extends_and_corrects_without_replacing_window(store):
    original = [
        bar(FIRST, provider={"unit": "手", "flags": [True, None, "raw"]}),
        bar(SECOND),
        bar(FOURTH),
    ]
    first = store.ingest(*SERIES, original, fingerprint=FP1)
    assert first == {
        "symbol": SERIES[0], "frequency": SERIES[1], "source": SERIES[2],
        "version": 1, "start": FIRST, "end": FOURTH, "count": 3,
        "fingerprint": FP1, "updated_at": first["updated_at"],
        "inserted": 3, "corrected": 0, "unchanged": 0,
    }
    assert datetime.fromisoformat(first["updated_at"]).tzinfo is not None

    batch = [bar(SECOND, close=12), bar(THIRD), original[-1]]
    second = store.ingest(*SERIES, batch, fingerprint=FP2)
    assert {key: second[key] for key in ("version", "count", "inserted", "corrected", "unchanged")} == {
        "version": 2, "count": 4, "inserted": 1, "corrected": 1, "unchanged": 1,
    }
    reopened = BarStore(store.path)
    assert reopened.history(*SERIES, FIRST, FOURTH) == [original[0], *batch]
    assert reopened.history(*SERIES, FIRST, FOURTH, version=1) == original
    assert reopened.history(*SERIES, SECOND, THIRD, version=1) == [original[1]]
    assert reopened.history(*SERIES, SECOND, THIRD, version=2) == batch[:2]
    old, current = reopened.versions(*SERIES)
    assert old == {key: first[key] for key in current}
    assert current == {key: second[key] for key in current}
    assert reopened.catalog() == [current]
    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute("SELECT COUNT(*) FROM bar_revisions").fetchone() == (5,)


def test_replay_keeps_version_and_original_metadata(store):
    initial = [bar(FIRST, details={"a": 1, "b": 2}), bar(SECOND)]
    ingested = store.ingest(*SERIES, initial, fingerprint=FP1)
    replay = [bar(FIRST, details={"b": 2, "a": 1})]
    assert store.ingest(*SERIES, replay, fingerprint=FP2) == {
        **ingested, "inserted": 0, "corrected": 0, "unchanged": 1,
    }
    assert len(store.versions(*SERIES)) == 1


def test_same_day_minutes_and_series_isolation(store):
    minute = (SERIES[0], "minute", SERIES[2])
    online = (SERIES[0], "daily", "qmt_online")
    hithink = (SERIES[0], "daily", "hithink")
    beijing = ("920001.BJ", "daily", SERIES[2])
    frames = [bar(FIRST, time=f"{FIRST} 09:{minute:02d}:00") for minute in (30, 31)]
    store.ingest(*minute, frames, fingerprint=FP1)
    store.ingest(*minute, [dict(frames[0], volume=701)], fingerprint=FP2)
    for series, amount in zip((SERIES, online, hithink, beijing), (1, 2, 3, 4)):
        result = store.ingest(*series, [bar(FIRST, amount=amount)], fingerprint=FP1)
        assert result["version"] == 1
        assert store.history(*series, FIRST, FIRST) == [bar(FIRST, amount=amount)]
    assert store.history(*minute, FIRST, FIRST) == [dict(frames[0], volume=701), frames[1]]
    assert store.history(*minute, FIRST, FIRST, version=1) == frames
    assert store.history(*minute, SECOND, FOURTH) == []
    assert len(store.catalog()) == 5


@pytest.mark.parametrize("bad_row", [
    bar("2026-02-30"), bar("2026-1-06"), bar(SECOND, open=True),
    bar(SECOND, high=9), bar(SECOND, low=11), bar(SECOND, close=0),
    bar(SECOND, amount=-1), bar(SECOND, volume=False),
    bar(SECOND, volume=float("inf")), bar(SECOND, details=[float("nan")]),
    bar(SECOND, details={1: "not a JSON key"}),
    {key: value for key, value in bar(SECOND).items() if key != "amount"},
])
def test_bad_row_does_not_leave_partial_changes(store, bad_row):
    original = bar(FIRST)
    store.ingest(*SERIES, [original], fingerprint=FP1)
    with pytest.raises(ValueError):
        store.ingest(*SERIES, [bar(FIRST, close=12), bad_row], fingerprint=FP2)
    assert store.history(*SERIES, FIRST, FOURTH) == [original]
    assert len(store.versions(*SERIES)) == 1


@pytest.mark.parametrize(("series", "rows", "fingerprint"), [
    (("60000.SH", "daily", "qmt_file"), [bar(FIRST)], FP1),
    (("６00000.SH", "daily", "qmt_file"), [bar(FIRST)], FP1),
    (("600000.sh", "daily", "qmt_file"), [bar(FIRST)], FP1),
    (("600000.SH", "weekly", "qmt_file"), [bar(FIRST)], FP1),
    (("600000.SH", "daily", "other"), [bar(FIRST)], FP1),
    (SERIES, [bar(FIRST)], "g" * 64),
    (SERIES, [], FP1),
    (SERIES, [bar(SECOND), bar(FIRST)], FP1),
    (SERIES, [bar(FIRST), bar(FIRST)], FP1),
    (("600000.SH", "minute", "qmt_file"), [bar(FIRST)], FP1),
    (("600000.SH", "minute", "qmt_file"), [bar(FIRST, time=f"{FIRST} 24:00:00")], FP1),
    (("600000.SH", "minute", "qmt_file"), [bar(FIRST, time=f"{SECOND} 09:30:00")], FP1),
])
def test_invalid_batch(store, series, rows, fingerprint):
    with pytest.raises(ValueError):
        store.ingest(*series, rows, fingerprint=fingerprint)
    assert store.catalog() == []


def test_invalid_history_range_and_versions(store):
    assert store.history(*SERIES, FIRST, FIRST) == []
    with pytest.raises(ValueError, match="unknown version"):
        store.history(*SERIES, FIRST, FIRST, version=1)
    store.ingest(*SERIES, [bar(FIRST)], fingerprint=FP1)
    for version in (True, 0, -1, 1.0, 2, 2**63):
        with pytest.raises(ValueError, match="version"):
            store.history(*SERIES, FIRST, FIRST, version=version)
    with pytest.raises(ValueError):
        store.history(*SERIES, SECOND, FIRST)


def test_sql_failure_rolls_back_revisions_and_metadata(store):
    original = bar(FIRST)
    store.ingest(*SERIES, [original], fingerprint=FP1)
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute("""
            CREATE TRIGGER abort_new_version BEFORE INSERT ON bar_versions
            WHEN NEW.version = 2
            BEGIN SELECT RAISE(ABORT, 'test abort'); END
        """)
    with pytest.raises(sqlite3.IntegrityError, match="test abort"):
        store.ingest(*SERIES, [bar(FIRST, close=12), bar(SECOND)], fingerprint=FP2)
    assert store.history(*SERIES, FIRST, FOURTH) == [original]
    assert len(store.versions(*SERIES)) == 1


@pytest.mark.parametrize("remove", [False, True])
def test_history_detects_changed_or_missing_revision(store, remove):
    store.ingest(*SERIES, [bar(FIRST), bar(SECOND)], fingerprint=FP1)
    store.ingest(*SERIES, [bar(SECOND, close=12)], fingerprint=FP2)
    with closing(sqlite3.connect(store.path)) as db, db:
        if remove:
            db.execute("DELETE FROM bar_revisions WHERE first_version = 2")
        else:
            db.execute("""
                UPDATE bar_revisions
                SET payload = replace(payload, '"close":12', '"close":10')
                WHERE first_version = 2
            """)
    assert store.history(*SERIES, FIRST, SECOND, version=1) == [bar(FIRST), bar(SECOND)]
    for version in (None, 2):
        with pytest.raises(ValueError, match="integrity"):
            store.history(*SERIES, FIRST, FIRST, version=version)


def test_concurrent_writers_keep_both_windows(tmp_path):
    path = tmp_path / "new" / "hub" / "concurrent.sqlite"
    gate = Barrier(2)

    def write(rows, fingerprint):
        gate.wait(timeout=10)
        return BarStore(path).ingest(*SERIES, rows, fingerprint=fingerprint)

    left = [bar(FIRST), bar(SECOND)]
    right = [bar(SECOND), bar(THIRD)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(write, left, FP1), pool.submit(write, right, FP2)]
        first, second = sorted((future.result(timeout=30) for future in futures), key=lambda row: row["version"])
    assert (first["version"], second["version"]) == (1, 2)
    assert (second["inserted"], second["unchanged"]) == (1, 1)
    store = BarStore(path)
    assert store.history(*SERIES, FIRST, THIRD, version=1) == (left if first["fingerprint"] == FP1 else right)
    assert store.history(*SERIES, FIRST, THIRD) == [bar(FIRST), bar(SECOND), bar(THIRD)]
