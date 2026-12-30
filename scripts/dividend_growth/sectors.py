"""Point-in-time index membership proxies. Present-day industry is descriptive only."""

import csv

import pandas as pd
from common import OUT, export, read_json, sha, write_json
from quantradar2.data_health import qmt_roots
from quantradar2.dynamic_prepared import jq
from quantradar2.qmt_history import IndexHistory


def generate():
    source = qmt_roots()[0].parent / "data/SH_XXXXXX_2012_86400000.csv"
    with source.open("r", encoding="gb18030", newline="") as fh:
        rows = list(csv.reader(fh))
    proxies = [f"{n:06d}.SH" for n in range(986, 996)]
    banks = ["399986.SZ", "399966.SZ"]
    hist = {k: IndexHistory(rows, k) for k in proxies + banks}
    df = pd.read_pickle(OUT / "panel.pkl")
    mapping = {}
    coverage = []
    for d, h in df.groupby("d"):
        asof = h["asof"].iloc[0]
        groups = {}
        for n, k in enumerate(proxies, 1):
            for s in hist[k].members(asof):
                if s in groups:
                    groups[s] = 0
                else:
                    groups[s] = n
        finance = set(hist[banks[0]].members(asof)) | set(hist[banks[1]].members(asof))
        h = h.copy()
        h["group_id"] = h.sym.map(groups).fillna(0).astype(int)
        h["fin"] = h.sym.isin(finance).astype(int)
        coverage.append(
            {"d": d, "all_stocks": len(h), "mapped": (h.group_id != 0).sum(), "fin": h.fin.sum()}
        )
        mapping[d] = {
            "fin": sorted(jq(s) for s in finance),
            "groups": {jq(s): v for s, v in groups.items() if v},
        }
    write_json(
        OUT / "groups.json",
        {"source": sha(source), "groups": proxies, "fin": banks, "data": mapping},
    )
    export(pd.DataFrame(coverage), "group_coverage")


def add_groups(df):
    groups = read_json(OUT / "groups.json")["data"]
    panels = {}
    for d, h in df.groupby("d"):
        p = h.copy()
        p["code"] = p.sym.map(jq)
        p["fin"] = p.code.isin(groups[d]["fin"]).astype(int)
        p["group_id"] = p.code.map(groups[d]["groups"]).fillna(0).astype(int)
        panels[d] = p
    return panels


if __name__ == "__main__":
    generate()
