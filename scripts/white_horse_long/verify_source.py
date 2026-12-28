"""Read-only verification of native receipts and source-file stability."""

from collections import Counter
from datetime import datetime
from pathlib import Path

from quantradar2.data_health import qmt_roots
from quantradar2.dynamic_prepared import sha, verify
from quantradar2.qmt_history import IndexHistory

from . import BASE, job, read, save


def inventory():
    data = qmt_roots()[0]
    history = IndexHistory.from_file(data.parent / "data/SH_XXXXXX_2012_86400000.csv", "000300.SH")
    universe = [x for x in history._by_symbol if x.startswith(("60", "00"))]
    current = set(history.members("20261102"))
    stamps = {}
    for s in universe:
        p = data / "Finance" / s[7:] / "86400" / (s[:6] + "_7001.DAT")
        if p.is_file():
            stamps[s] = datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds")
    print(
        "latest balance sheets",
        max(stamps.values()),
        Counter(x[:10] for x in stamps.values()),
        "November",
        Counter(x[:10] for c, x in stamps.items() if c in current),
    )


def confirm(label, full=False):
    folder = job(label) / "prepared"
    ds = read(folder / "dataset.json")
    spec = ds["source_spec"]
    reasons, drift = [], []
    for file, stamp in spec["files"].items():
        p = Path(file)
        now = [p.stat().st_size, p.stat().st_mtime_ns] if p.exists() else None
        if now != stamp:
            drift.append(p.name)
    if full:
        verify(folder)
        for file, checksum in ds["source_hashes"].items():
            if sha(Path(file)) != checksum:
                reasons.append(Path(file).name)
        for src in [spec["st_source"], *spec["index_source"].values()]:
            if sha(Path(src["path"])) != src["sha256"]:
                reasons.append(Path(src["path"]).name)
        for filename, checksum in spec["quarterly"]["dividends"].items():
            if sha(Path(ds["corporate_action_source"]["source"]) / filename) != checksum:
                reasons.append(filename)
    result = dict(
        snapshot=label,
        observed_at=datetime.now().isoformat(),
        drift=drift,
        sources=len(ds["source_hashes"]),
        full=full,
        digest_mismatch=reasons,
    )
    if full:
        save(BASE / (label + "_verified.json"), result)
    print(
        label,
        "sources",
        result["sources"],
        "changed metadata",
        len(drift),
        "digest differences",
        len(reasons) if full else "unchecked",
        reasons[:4],
    )
    return result


if __name__ == "__main__":
    import sys

    inventory()
    for name in sys.argv[1:]:
        if name != "--full":
            confirm(name, "--full" in sys.argv)
