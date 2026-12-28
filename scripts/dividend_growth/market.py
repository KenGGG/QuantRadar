"""Session data and ex-date references. Raw prices with one application of events."""

from collections import defaultdict

import numpy as np
from common import END, INDICES, OUT, load, read_json, save, sha, write_json

FROZEN = OUT / "frozen"


def build():
    m = read_json(FROZEN / "source.json")
    assert sha(FROZEN / "corporate-actions.json") == m["actions"]
    events = {
        row["symbol"]: row["events"] for row in read_json(FROZEN / "corporate-actions.json")["rows"]
    }
    syms = INDICES + sorted(set(m["daily"]) - set(INDICES))
    ids = {s: i for i, s in enumerate(syms)}
    raw = load(FROZEN / m["chunks"][0][0])[1]
    lower = np.datetime64("2013-01-01").astype(int)
    sessions = raw[INDICES[0]][0][:, 0].astype(int)
    sessions = sessions[(sessions >= lower) & (sessions <= np.datetime64(END).astype(int))]
    for s in ("399300.SZ", "000905.SH", "510300.SH", "510880.SH", "515180.SH"):
        dates = raw[s][0][:, 0].astype(int)
        assert np.array_equal(
            sessions[sessions >= dates[0]], dates[(dates >= sessions[0]) & (dates <= sessions[-1])]
        ), s
    days = sessions.astype("datetime64[D]").astype(str).tolist()
    print(days[0], days[-1], len(days), len(syms))
    dmap = {d: i for i, d in enumerate(days)}
    shape = len(syms), len(days)
    dest = OUT / "market"
    dest.mkdir(exist_ok=True)

    def arr(key, kind="float64", default=np.nan):
        a = np.lib.format.open_memmap(dest / (key + ".npy"), mode="w+", dtype=kind, shape=shape)
        a[:] = default
        return a

    op = arr("op")
    cl = arr("cl")
    vol = arr("vol", "float64", 0)
    turn = arr("turn", "float64", 0)
    prev = arr("prev")
    halt = arr("halt", "bool", True)
    st = arr("st", "bool", False)
    ex = arr("ex", "float64", 0)
    split = arr("split", "float64", 0)
    up = arr("up")
    dn = arr("dn")
    tr = arr("tr")
    flows = defaultdict(dict)
    problems = []
    adjustments = []
    for ix, (fname, digest) in enumerate(m["chunks"]):
        assert sha(FROZEN / fname) == digest
        _sy, data, _, _, _ = load(FROZEN / fname)
        for s, (a, filings) in data.items():
            i = ids[s]
            dates = a[:, 0].astype(int)
            b = a[(dates >= sessions[0]) & (dates <= sessions[-1])]
            k = np.searchsorted(sessions, b[:, 0])
            mask = sessions[k] == b[:, 0]
            if not mask.all():
                problems.append((s, len(b) - mask.sum()))
            k = k[mask]
            b = b[mask]
            op[i, k] = b[:, 1]
            cl[i, k] = b[:, 4]
            turn[i, k] = b[:, 6]
            vol[i, k] = b[:, 5]
            halt[i, k] = (b[:, 5] <= 0) | (b[:, 1] <= 0) | (b[:, 4] <= 0)
            keep = np.isfinite(cl[i]) & (cl[i] > 0)
            prev_idx = np.maximum.accumulate(np.where(keep, np.arange(len(days)), 0))
            cl[i] = cl[i, prev_idx]
            op[i, halt[i]] = cl[i, halt[i]]
            prev[i, 1:] = cl[i, :-1]
            use = b[:, 7] > 0
            prev[i, k[use]] = b[use, 7]
            for day, status in m["st"].get(s, []):
                pos = np.searchsorted(
                    sessions, int(np.datetime64(f"{day[:4]}-{day[4:6]}-{day[6:]}").astype(int))
                )
                st[i, pos:] = bool(status)
            for e in events.get(s, []):
                d = e["date"]
                if d not in dmap:
                    continue
                j = dmap[d]
                cash = round(e["interest"], 8)
                share = round(e["stock_bonus"] + e["stock_gift"], 7)
                rights = round(e["allot_num"], 7)
                pr = round(e["allot_price"], 6)
                if not (cash or share or rights):
                    continue
                if i in flows[j]:
                    raise ValueError((s, d, "multiple actions"))
                flows[j][i] = (cash, share, rights, pr)
                ex[i, j] = cash
                split[i, j] = share
                if j > 0:
                    prev[i, j] = (cl[i, j - 1] - cash + pr * rights) / (1 + share + rights)
                    if rights:
                        adjustments.append((s, d, rights, pr))
            rate = np.where(st[i], 0.05, 0.1)
            if s.startswith("30"):
                rate[sessions >= np.datetime64("2020-08-24").astype(int)] = 0.20
            dec = 3 if s in INDICES else 2
            up[i] = np.round(prev[i] * (1 + rate), dec)
            dn[i] = np.round(prev[i] * (1 - rate), dec)
            # Shareholders' total-return series used for trailing risk and style comparisons.
            rv = np.ones(len(days))
            valid = np.isfinite(prev[i]) & (prev[i] > 0)
            rv[valid] = cl[i, valid] / prev[i, valid]
            base = np.r_[np.nan, cl[i, :-1]]
            valid = (ex[i] != 0) | (split[i] != 0)
            valid &= base > 0
            rv[valid] = ((1 + split[i, valid]) * cl[i, valid] + ex[i, valid]) / base[valid]
            rv[(rv <= 0) | ~np.isfinite(rv)] = 1
            tr[i] = np.cumprod(rv)
            tr[i, ~np.isfinite(cl[i])] = np.nan
        if ix % 15 == 0:
            print("market", ix, flush=True)
    save(
        dest / "calendar.pkl",
        {
            "days": days,
            "dates": sessions,
            "syms": syms,
            "ids": ids,
            "dmap": dmap,
            "actions": dict(flows),
            "sectors": [m["sectors"].get(s, "未分类") for s in syms],
            "first": np.array([np.datetime64(m["daily"][s][0]).astype(int) for s in syms]),
            "last": np.array([np.datetime64(m["daily"][s][1]).astype(int) for s in syms]),
        },
    )
    print("unusual_dates", len(problems), problems[:6], "rights", len(adjustments))
    write_json(dest / "notes.json", {"unusual": problems, "rights": adjustments})


class Market:
    def __init__(self):
        dest = OUT / "market"
        for k, v in load(dest / "calendar.pkl").items():
            setattr(self, k, v)
        for path in dest.glob("*.npy"):
            setattr(self, path.stem, np.load(path, mmap_mode="r"))

    def months(self, start, end=END):
        return [
            j
            for j, d in enumerate(self.days)
            if start <= d <= end and (d == start or d[:7] != self.days[j - 1][:7])
        ]


if __name__ == "__main__":
    build()
