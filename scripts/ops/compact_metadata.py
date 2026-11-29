"""Create a verified compact SQLite copy next to the source metadata database."""
import argparse
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from quantradar2.storage import RunInputs, encode


def compact(source, destination):
    source, destination = source.resolve(strict=True), destination.resolve()
    if source.parent != destination.parent or destination.exists():
        raise ValueError("Choose a new filename beside the original database")
    with tempfile.TemporaryDirectory(dir=source.parent) as temp:
        snapshot = Path(temp) / "compact.sqlite3"
        from contextlib import closing
        with closing(sqlite3.connect(source.as_uri()+"?mode=ro", uri=True)) as src:
            with closing(sqlite3.connect(snapshot)) as db:
                src.backup(db)
        # The destination and source use the same content-addressed object directory.
        store = RunInputs(destination.parent / "run-inputs")
        with closing(sqlite3.connect(snapshot)) as db:
            trigger = db.execute("SELECT sql FROM sqlite_master WHERE type='trigger' AND name='immutable_run_input'").fetchone()[0]
            with db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("DROP TRIGGER immutable_run_input")
                for run_id, raw, effective in db.execute("SELECT id,request_json,effective_json FROM runs"):
                    request = store.unpack_request(json.loads(raw))
                    packed = store.pack_request(request)
                    if store.unpack_request(json.loads(packed)) != request:
                        raise ValueError("Request verification failed for " + run_id)
                    if effective:
                        settings = json.loads(effective)
                        if isinstance(settings, dict) and settings.get("request") == request:
                            effective = encode([{k:v for k,v in settings.items() if k != "request"}])
                    db.execute("UPDATE runs SET request_json=?,effective_json=? WHERE id=?", (packed,effective,run_id))
                db.execute(trigger)
            db.execute("VACUUM")
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("SQLite verification failed")
            db.execute("PRAGMA journal_mode=DELETE")
        # Publish atomically without overwriting a concurrently created file.
        if os.name == "nt":
            snapshot.rename(destination)
        else:
            destination.hardlink_to(snapshot)
    print(f"{source.stat().st_size:,} -> {destination.stat().st_size:,} bytes (SQLite only)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    compact(args.source, args.destination)
