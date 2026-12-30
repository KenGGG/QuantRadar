"""Run every missing native comparison, skipping already verified case-period keys."""

import os
from concurrent.futures import ThreadPoolExecutor, as_completed

from batch import invoke
from common import END, OUT, PRE, START, read_json
from rules import CASES


def candidates():
    found = set()
    for h in (OUT / "native").glob("*/hashes.json"):
        folder = h.parent
        c = read_json(folder / "case.json")
        if (c["start"], c["end"]) not in ((START, END), (PRE, "2021-10-14")):
            continue
        if c["start"] == PRE and not folder.name.endswith("_events"):
            continue
        if c["case"] == "div_only" and not folder.name.endswith("_events"):
            continue
        found.add((c["start"], c["case"]))
    if (START, "replay") not in found:
        yield "original,replay"
    if not (OUT / "native/original_check/hashes.json").exists():
        yield "original_check,replay"
    for case in CASES:
        for start in (START, PRE):
            if (start, case) in found:
                continue
            if start == PRE:
                yield f"prior_{case}_events,{case},prior"
            elif case == "div_only":
                yield f"{case}_events,{case}"
            else:
                yield f"{case},{case}"


if __name__ == "__main__":
    jobs = list(candidates())
    print("Remaining", len(jobs), flush=True)
    bad = []
    with ThreadPoolExecutor(max_workers=int(os.environ.get("QR_JOBS", "4"))) as ex:
        for j in as_completed([ex.submit(invoke, v) for v in jobs]):
            res = j.result()
            print(res, flush=True)
            if res[1] not in (0, "already run"):
                bad.append(res)
    if bad:
        raise RuntimeError(bad)
