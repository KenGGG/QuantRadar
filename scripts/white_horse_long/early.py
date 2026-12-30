"""Isolated Big QMT 2005-15 diagnostic, including historical removals.

The pre-2016 membership union has known daily data gaps. No current member is
substituted. Build an isolated cache, never modify the installed QMT archive.
"""

import hashlib
import shutil
from datetime import date, timedelta

from quantradar2.data_health import qmt_roots
from quantradar2.dynamic_prepared import prepare, sha, verify
from quantradar2.frozen import canonical
from quantradar2.prepared import load_snapshot, publish_cache
from quantradar2.qmt_files import read_file
from quantradar2.qmt_session_archive import archived_calendar

from . import BASE, job, read, save

START, END = "2005-04-08", "2015-12-31"
LOWER = (date.fromisoformat(START) - timedelta(days=400)).isoformat()


def observed(cache, end=END, label="early"):
    source = qmt_roots()[0]
    by_feed, hashes = {}, {}
    for symbol in ("000001.SH", "399001.SZ", "000016.SH", "000300.SH"):
        num, exchange = symbol.split(".")
        p = source / exchange / "86400" / (num + ".DAT")
        hashes[symbol] = sha(p)
        bars = [r for r in read_file(p, "daily") if LOWER <= r["date"] <= end]
        if hashes[symbol] != sha(p) or not bars or not all(r["close"] > 0 for r in bars):
            raise ValueError("Unstable or incomplete index series: " + symbol)
        # 000300 has a pre-launch index history with no traded volume.
        if symbol != "000300.SH" and not all(r["volume"] > 0 and r["amount"] > 0 for r in bars):
            raise ValueError("No volume: " + symbol)
        by_feed[symbol] = [r["date"] for r in bars]
    days = by_feed["000001.SH"]
    if (
        days != sorted(set(days))
        or any(t != days for t in by_feed.values())
        or START not in days
        or end != days[-1]
    ):
        raise ValueError("Mismatch between SH and SZ index dates")
    hub = BASE.parents[2] / "qdata1/runtime/data-hub/calendar"
    past = archived_calendar(BASE.parents[1] / "data-cache", hub, "2009-01-01", end)
    if not past or past[0] != [t for t in days if t >= "2009-01-01"]:
        raise ValueError("Archive overlap mismatch")
    identity = dict(
        kind="qmt_earlier_index_sessions",
        start=LOWER,
        end=end,
        calendar_only=True,
        source="qmt_file",
        securities=["000300.XSHG"],
        files=hashes,
    )
    key = hashlib.sha256(canonical(identity)).hexdigest()
    file = cache / key
    dataset = dict(
        run_start=LOWER,
        run_end=end,
        calendar=days,
        source="qmt_file",
        calendar_only=True,
        files=hashes,
        overlap=len(past[0]),
    )
    if not (file / "dataset-manifest.json").exists():
        publish_cache(file, dataset, identity)
    frozen, receipt = load_snapshot(file, identity)
    if frozen != dataset:
        raise ValueError("Calendar mismatch")
    save(BASE / (label + "_sessions.json"), dict(**dataset, sha256=receipt["sha256"]))
    return days


def run(label="early"):
    cache = BASE / (label + "-inputs")
    end = "2026-12-28" if label == "continuous" else END
    cache.mkdir(parents=True, exist_ok=True)
    ref = BASE.parent / "white-horse-refresh-20261228/matching.json"
    req = read(ref)["config"]
    req.update(start_date=START, end_date=end, reference_date=end, refresh_data=False)
    plan = read(BASE.parents[1] / "runs" / read(ref)["id"] / "request.json")["data_requirements"]
    directory = job(label)
    save(directory / "request.json", req)
    # Retain the same QMT-only delisted-security fallback files used by the workbench.
    raw = BASE.parents[1] / "data-cache/qmt-recovered-daily"
    target = cache / raw.name
    if raw.exists():
        target.mkdir(exist_ok=True)
        for file in raw.glob("*.csv"):
            if not (target / file.name).exists() or sha(target / file.name) != sha(file):
                shutil.copy2(file, target / file.name)
    days = observed(cache, end, label)
    print("validated trading days", days[0], days[-1], len(days))
    meta = prepare(req, plan, directory / "prepared", cache, {"kind": "early_diagnostic"})
    key = verify(directory / "prepared")["dataset_key"]
    save(directory / "data_preparation.json", meta)
    print("diagnostic snapshot", key, meta)


if __name__ == "__main__":
    import sys

    run("continuous" if "--continuous" in sys.argv else "early")
