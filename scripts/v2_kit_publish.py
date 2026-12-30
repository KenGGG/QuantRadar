"""Publish the completed local comparison through QuantRadar's static report assets."""
import argparse
import csv
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "var/kit/seven-indices-v1"
DEST = ROOT / "frontend/public/assets/kit-seven-indices-v1"


def publish(source=SOURCE, dest=DEST):
    with (source / "summary.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    if {row["model"] for row in rows} != {"kit","base","trained"} or len(rows) != 3:
        raise ValueError("Incomplete model comparison")
    dest.mkdir(parents=True, exist_ok=True)
    for filename in ("paired.csv", "accounts.csv", "ledgers.csv"):
        target = dest / filename
        temp = target.with_suffix(".tmp")
        shutil.copyfile(source / filename, temp)
        temp.replace(target)
    temp = dest / "summary.tmp"
    temp.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    temp.replace(dest / "summary.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path)
    snapshot = parser.parse_args().snapshot
    if snapshot:
        for window in ("comparison", "weights-available"):
            source = snapshot/window
            if not json.loads((source/"audit.json").read_text())["passed"]:
                raise ValueError("Comparison audit failed")
            publish(source, DEST/snapshot.name/window)
    else:
        publish()
