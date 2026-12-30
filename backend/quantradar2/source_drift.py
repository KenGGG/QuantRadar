"""Compare frozen project inputs with current QMT files without changing either."""
from collections import defaultdict
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from .calendar_archive import atomic_json
from .data_health import qmt_roots
from .projects import WEEKLY, PROTOCOL, daily_files, digest, snapshot_dir
from .qmt_files import PARSER_REVISION, executable, read_file
from .runtime import ROOT
from .storage import now


def read_actions(datadir, symbols):
    source = datadir / "DividData"
    # The installed native bridge accepts only this isolated parent. Give it a
    # unique copy and dispose of that copy on both success and failure.
    allowed = ROOT / "var/kronos/dividend-snapshots"
    allowed.mkdir(parents=True, exist_ok=True)
    def files():
        return {p.name: digest(p) for p in source.iterdir() if p.is_file() and p.name not in {"LOG","LOG.old","LOCK"}}
    before = files()
    with tempfile.TemporaryDirectory(dir=allowed, prefix="research-") as temp:
        for name, fingerprint in before.items():
            copy = Path(temp) / name
            shutil.copyfile(source / name, copy)
            if digest(copy) != fingerprint:
                raise ValueError("公司行为数据在复制期间发生变化")
        if before != files():
            raise ValueError("公司行为文件清单发生变化")
        result = subprocess.run([str(executable())], input=json.dumps(dict(operation="dividend_snapshot",
                                path=temp, symbols=symbols)).encode(), capture_output=True, timeout=180)
        data = json.loads(result.stdout)
        if result.returncode or data.get("qmt_parser_revision") != PARSER_REVISION:
            raise ValueError("公司行为隔离读取失败")
        if sorted(r["symbol"] for r in data["rows"]) != sorted(symbols):
            raise ValueError("公司行为快照缺少证券")
        return data


def compare_rows(original, current, cutoff):
    def by_date(rows):
        values = defaultdict(list)
        for r in rows:
            values[r["date"]].append(r)
        return values
    left, right = by_date(original), by_date(current)
    changed = sorted(d for d in left.keys() | right.keys() if left.get(d) != right.get(d))
    history = [d for d in changed if d <= cutoff]
    future = [d for d in changed if d > cutoff]
    only_added = all(d not in left and d > max(left, default="") for d in future)
    status = ("historical_drifted" if history else "tail_extended" if future and only_added
              else "post_cutoff_changed" if future else "unchanged")
    return dict(status=status, historical_dates=history, post_cutoff_dates=future)


def scan(runtime):
    snapshot = snapshot_dir(runtime)
    manifest = json.loads((snapshot / "manifest.json").read_bytes())
    source = qmt_roots()[0]
    cutoff = PROTOCOL["as_of"]
    rows = []
    for relative in daily_files():
        frozen, live = snapshot / relative, source / relative
        try:
            expected = manifest[relative.as_posix()]
            if digest(frozen) != expected:
                raise ValueError("冻结文件校验失败")
            current = digest(live)
            detail = dict(status="unchanged", historical_dates=[], post_cutoff_dates=[])
            if expected != current:
                detail = compare_rows(read_file(frozen), read_file(live), cutoff)
                if digest(live) != current:
                    raise ValueError("扫描期间行情变化")
            rows.append(dict(file=relative.as_posix(), frozen_sha256=expected, current_sha256=current, **detail))
        except (OSError, ValueError, KeyError) as error:
            rows.append(dict(file=relative.as_posix(),status="missing_or_corrupt",reason=str(error)))
    try:
        path = snapshot / "corporate-actions.json"
        if digest(path) != manifest[path.name]:
            raise ValueError("冻结公司行为校验失败")
        previous = {r["symbol"]:r["events"] for r in json.loads(path.read_bytes())["rows"]}
        live = read_actions(source, PROTOCOL["symbols"])
        for row in live["rows"]:
            symbol = row["symbol"]
            # unknown64_raw is an opaque storage field, not a corporate action term.
            def terms(events):
                return [{k:v for k,v in item.items() if k!="unknown64_raw"} for item in events]
            detail=compare_rows(terms(previous[symbol]),terms(row["events"]),cutoff)
            rows.append(dict(file="公司行为/"+symbol,encoding_changed=previous[symbol]!=row["events"],**detail))
    except (KeyError,OSError,ValueError,subprocess.SubprocessError) as error:
        rows.append(dict(file="corporate-actions.json",status="missing_or_corrupt",reason=str(error)))
    report = dict(project=WEEKLY, as_of=cutoff, checked_at=now(), snapshot_sha256=digest(snapshot/"manifest.json"),
                  rows=rows)
    atomic_json(runtime.root/"data-health/source-drift.json",report)
    return report
