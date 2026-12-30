"""Convert the private QMT panel to a checksum-verified QuantRadar DynamicProvider."""

import hashlib
import json
import shutil
import sys

import numpy as np
import pandas as pd
from common import END, INDICES, OUT, PRE, load, read_json, sha, write_json
from market import FROZEN, Market
from quantradar2.dynamic_prepared import jq

SNAP = OUT / "prepared"
FIELDS = [
    "indicator.quarterly_roa",
    "indicator.quarterly_profit_growth",
    "indicator.report_period",
    "indicator.publication_date",
    "valuation.market_cap",
    "indicator.quarterly_adjusted_profit",
    "indicator.quarterly_roe",
]
SPECIAL = [
    "dy",
    "dy_raw",
    "dy_adj",
    "dy_1",
    "payers",
    "pe",
    "peg",
    "q_roe",
    "q_revenue",
    "q_total",
    "q_growth",
    "cf_profit",
    "cf_div",
    "cf_assets",
    "payout",
    "ttm_growth",
    "ttm_revenue",
    "ttm_roe",
    "quality",
    "debt",
    "old_positive",
    "mom",
    "liquidity",
    "dy_min",
    "adjusted_growth",
    "pe_adj",
    "y_revenue",
    "y_growth",
    "y_roe",
    "peg_y",
    "q_parent",
    "peg_par",
    "last_div",
    "ttm_net",
    "ttm_parent",
    "close",
    "idx",
]


def prepare():
    f = read_json(FROZEN / "source.json")
    m = Market()
    p = SNAP
    (p / "market").mkdir(parents=True, exist_ok=True)
    j0 = m.dmap[PRE] - 240
    days = m.days[j0:]
    sym = [jq(s) for s in m.syms]
    metadata = {}
    for j, (key, hsh) in enumerate(f["chunks"]):
        _, data, _, _, _ = load(FROZEN / key)
        for s, (a, _) in data.items():
            i = m.ids[s]
            if s in INDICES[1:]:
                continue
            target = p / "market" / (jq(s) + ".npz")
            metadata[jq(s)] = {"first": f["daily"][s][0], "kind": "index" if i == 0 else "stock"}
            if target.is_file() and "--rebuild" not in sys.argv:
                continue
            close = m.cl[i].copy()
            low = close.copy()
            high = close.copy()
            prev = np.r_[np.nan, close[:-1]]
            k = np.searchsorted(m.dates, a[:, 0])
            use = (a[:, 0] >= m.dates[0]) & (a[:, 0] <= m.dates[-1])
            k = k[use]
            b = a[use]
            high[k] = b[:, 2]
            low[k] = b[:, 3]
            ref = b[:, 7] > 0
            prev[k[ref]] = b[ref, 7]
            bars = np.stack(
                [m.op[i], high, low, close, m.vol[i], m.turn[i], m.halt[i], prev], axis=1
            )[j0:]
            np.savez_compressed(target, values=bars)
        if j % 15 == 0:
            print(j, "of", len(f["chunks"]))
    df = pd.read_pickle(OUT / "panel.pkl")
    fdays = sorted(df["asof"].unique())
    fields = FIELDS + ["study." + s for s in SPECIAL]
    cols = ["roa", "q_growth", "report", "publication", "mv", "adj", "roe"] + SPECIAL
    arr = np.full((len(sym), len(fdays), len(fields)), np.nan)
    for n, (d, h) in enumerate(df.groupby("asof")):
        assert fdays[n] == d
        arr[h.idx.astype(int).to_numpy(), n, :] = h[cols].to_numpy(dtype=float)
    keep = [0] + list(range(len(INDICES), len(sym)))
    np.save(p / "financial.npy", arr[keep])
    write_json(p / "history.json", {"st": f["st"], "indexes": {}})
    shutil.copyfile(FROZEN / "corporate-actions.json", p / "corporate-actions.json")
    write_json(
        p / "dataset.json",
        {
            "kind": "historical_equity",
            "version": 2,
            "execution_model": "daily_open_approximation",
            "lower": days[0],
            "upper": days[-1],
            "calendar": days,
            "financial_calendar": fdays,
            "symbols": [sym[i] for i in keep],
            "features": fields,
            "metadata": metadata,
            "run_start": PRE,
            "run_end": END,
            "missing": [],
            "indexes": [],
            "source_sha256": sha(FROZEN / "source.json"),
            "panel_sha256": sha(OUT / "panel.pkl"),
            "limitations": [
                "离线大 QMT 的已存版本，按三表公告日约束。无历史所有修订和完整证券主表。",
                "前收盘因子，调仓日按可交易状态筛选。开盘模拟 09:31，涨跌停估算，缺失行情按停牌。",
            ],
        },
    )
    files = {
        str(t.relative_to(p)): sha(t)
        for t in sorted(p.rglob("*"))
        if t.is_file() and t.name != "dynamic-manifest.json"
    }
    identity = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    write_json(p / "dynamic-manifest.json", {"version": 2, "dataset_key": identity, "files": files})
    print("snapshot", identity, len(files))


if __name__ == "__main__":
    prepare()
