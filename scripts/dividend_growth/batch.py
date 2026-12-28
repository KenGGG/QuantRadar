"""Offline batch; keep each order engine and all outputs independent."""

import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from common import OUT, PRE


def invoke(item):
    start = time.time()
    args = item.split(",")
    if len(args) == 1:
        args = [args[0], args[0]]
    if len(args) == 3 and args[2] == "prior":
        args = args[:2] + [PRE, "2021-10-14"]
    tag = args[0]
    if (OUT / "native" / tag / "hashes.json").exists():
        return (tag, "already run")
    cwd = OUT / "engine-work" / tag
    cwd.mkdir(parents=True, exist_ok=True)
    with (OUT / (tag + ".log")).open("wb") as dst:
        proc = subprocess.run(
            [
                sys.executable,
                "-X",
                "utf8",
                "-B",
                "-u",
                str(Path(__file__).with_name("native.py")),
                *args,
            ],
            stdout=dst,
            stderr=subprocess.STDOUT,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            cwd=cwd,
        )
    return (tag, proc.returncode, round(time.time() - start, 1))


if __name__ == "__main__":
    with ThreadPoolExecutor(max_workers=int(os.environ.get("QR_JOBS", "4"))) as ex:
        jobs = [ex.submit(invoke, v) for v in sys.argv[1:]]
        results = []
        for j in as_completed(jobs):
            res = j.result()
            print(res, flush=True)
            results.append(res)
    if any(v[1] not in (0, "already run") for v in results):
        sys.exit(1)
