"""Additional announced factors from the same Big QMT files.

Use the *actual* report seen by the monthly runner, and only earlier visible
versions. A missing TTM component is never substituted with a projection.
"""

from __future__ import annotations

from datetime import date

import numpy as np
from quantradar2.data_health import qmt_roots
from quantradar2.dynamic_prepared import sha
from quantradar2.qmt_files import StreamReader
from quantradar2.qmt_quarterly import previous_quarter, records

from . import BASE, job, read, save
from .panel import Panel


def annual(series, period, slot):
    current = series[period][slot]
    if period[5:] == "12-31":
        return current
    prev = str(int(period[:4]) - 1)
    return current + series[prev + "-12-31"][slot] - series[prev + period[4:]][slot]


def from_filings(filings, days, periods, prices):
    events = sorted(filings, key=lambda x: (x[0], x[1], x[2]))
    state = {k: {} for k in (7002, 7003, 7004)}
    cursor, cap, shares = 0, "", np.nan
    last, value = None, (np.nan, np.nan, np.nan)
    out = np.full((len(days), 4), np.nan)
    for i in range(1, len(days)):
        cutoff = days[i - 1]
        while cursor < len(events) and events[cursor][0] <= cutoff:
            _, k, period, v = events[cursor]
            state[k][period] = v
            if k == 7004 and period >= cap:
                cap, shares = period, v[0]
            cursor += 1
        if shares > 0 and prices[i - 1] > 0:
            out[i, 0] = prices[i - 1] * shares
        if not np.isfinite(periods[i]):
            continue
        key = (cursor, periods[i])
        if key != last:
            last = key
            period = date.fromisoformat(
                str(int(periods[i]))[:4] + "-" + str(int(periods[i]))[4:6] + "-" + str(int(periods[i]))[6:]
            ).isoformat()
            net = cfo = profit = np.nan
            try:
                net = state[7003][period][1] - (
                    0.0 if period.endswith("03-31") else state[7003][previous_quarter(period)][1]
                )
                cfo = annual(state[7003], period, 1)
            except KeyError:
                pass
            try:
                profit = annual(state[7002], period, 1)
            except KeyError:
                pass
            value = (net, cfo, profit)
        out[i, 1:] = value
    return out


def build(label):
    p = Panel(label)
    ds = read(job(label) / "prepared/dataset.json")
    home = qmt_roots()[0] / "Finance"
    checks = ds["source_hashes"]
    raw = np.full((*p.close.shape, 4), np.nan)
    earliest = str(int(p.days[0][:4]) - 3) + "-01-01"
    seen = 0
    with StreamReader() as reader:
        for j, s in enumerate(p.codes):
            if not p.valid[:, j].any():
                continue
            filings = []
            for k in (7002, 7003, 7004):
                file = home / s[7:] / "86400" / f"{s[:6]}_{k}.DAT"
                if not file.exists() or str(file) not in checks:
                    continue
                expected = checks[str(file)]
                if sha(file) != expected:
                    raise ValueError("Raw files have changed since this snapshot: " + file.name)
                filings.extend(records(k, file, reader.read(file, "finance"), earliest))
                if sha(file) != expected:
                    raise ValueError("Changed during read: " + file.name)
                seen += 1
            raw[:, j] = from_filings(filings, p.days, p.fin[:, j, 6], p.close[:, j])
            if (j + 1) % 150 == 0:
                print("additional factors", j + 1)
    cap, net, cfo, profit = (raw[:, :, i] for i in range(4))
    with np.errstate(invalid="ignore", divide="ignore"):
        ep = profit / cap
    out = BASE / (label + "_extras.npz")
    np.savez_compressed(out, cap=cap, net_cash=net, ttm_cfo=cfo, profit=profit, ep=ep)
    meta = dict(
        key=p.meta["key"],
        sha256=sha(out),
        files=seen,
        ep_coverage=float((np.isfinite(ep) & p.valid).sum() / p.valid.sum()),
    )
    save(BASE / (label + "_extras.json"), meta)
    print(meta)


def load_extras(p):
    meta = read(BASE / (p.label + "_extras.json"))
    path = BASE / (p.label + "_extras.npz")
    if p.meta["key"] != meta["key"] or sha(path) != meta["sha256"]:
        raise ValueError("Unexpected financial panel")
    with np.load(path, allow_pickle=False) as data:
        return {k: data[k] for k in data.files}


if __name__ == "__main__":
    import sys

    for label in sys.argv[1:]:
        build(label)
