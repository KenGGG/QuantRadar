"""Extract arrays once from a verified QuantRadar prepared snapshot.

Rows are trade dates. Financial attributes used at row i refer to the prior
trading day. No reference trade file is read by the simulator.
"""

from __future__ import annotations

from datetime import date

import numpy as np
from quantradar2.data_health import qmt_roots
from quantradar2.dynamic_prepared import DynamicProvider, qmt, sha
from quantradar2.qmt_files import read_file
from quantradar2.qmt_history import IndexHistory, _source

from . import BASE, job, read, save

SECTORS = (
    "未分类",
    "能源",
    "材料",
    "工业",
    "可选消费",
    "主要消费",
    "医药卫生",
    "金融地产",
    "信息技术",
    "通信服务",
    "公用事业",
)


def transitions(keys, symbols, history):
    """Inclusive effective dates, including removals and later re-entries."""
    mask = np.zeros((len(keys), len(symbols)), bool)
    for j, s in enumerate(symbols):
        for d, flag in history.get(s, []):
            mask[np.searchsorted(keys, d) :, j] = flag > 0
    return mask


def extra_data(rebuild=False):
    from quantradar2.dynamic_prepared import _events

    folder = BASE / "external"
    folder.mkdir(exist_ok=True)
    data = qmt_roots()[0]
    fund = data / "SH/86400/510300.DAT"
    digest = sha(fund)
    if rebuild or not (folder / "corporate-actions.json").is_file():
        source = _events(["510300.SH"], data.parent, folder)
        save(folder / "events_metadata.json", source)
    records = read(folder / "corporate-actions.json")["rows"][0]
    if records["symbol"] != "510300.SH":
        raise ValueError("Not the CSI 300 ETF")
    prices = {r["date"]: round(r["close"], 3) for r in read_file(fund, "daily") if r["close"] > 0}
    if sha(fund) != digest:
        raise ValueError("Changed ETF input")
    for e in records["events"]:
        if e["stock_bonus"] or e["stock_gift"] or e["allot_num"] or e["date"] not in prices:
            raise ValueError("Unexpected ETF action")
    src = dict(
        prices=prices,
        dividends={v["date"]: v["interest"] for v in records["events"]},
        file=digest,
        events=sha(folder / "corporate-actions.json"),
    )
    save(folder / "etf.json", src)


def freeze(label, rebuild=False):
    path = job(label) / "prepared"
    dat = BASE / (label + "_arrays.npz")
    info = BASE / (label + "_arrays.json")
    if dat.exists() and info.exists() and not rebuild:
        if read(info)["hash"] != sha(dat):
            raise ValueError("Corrupted research panel")
        return
    p = DynamicProvider(path)
    ds = p.dataset
    days = np.array(ds["calendar"])
    nums = np.array([x.replace("-", "") for x in days])
    start = int(np.searchsorted(days, ds["run_start"]))
    if start < 251:
        raise ValueError("Insufficient warmup for 250-day tests")
    codes = [
        qmt(s) for s in p.symbols if s.startswith(("60", "00")) and s not in ("000001.XSHG", "000300.XSHG")
    ]
    names = [s for s in p.symbols if qmt(s) in codes]
    if names != sorted(names) or len(names) != len(set(codes)):
        raise ValueError("Expected sorted unique security codes")
    index = p.indexes["000300.XSHG"]
    member = transitions(nums, codes, index._by_symbol)
    st = transitions(nums, codes, p.st._by_symbol)
    # Check inclusive status against the independent query interface.
    for t in range(start, len(days), 37):
        actual = sorted(s for s in index.members(days[t]) if s[:2] in ("60", "00"))
        if actual != list(np.array(codes)[member[t]]):
            raise ValueError("Historical membership differs on " + days[t])
        if not all(st[t, i] == p.st.is_st(c, days[t]) for i, c in enumerate(codes) if member[t, i]):
            raise ValueError("ST mismatch")
    sector = np.zeros(member.shape, np.int8)
    source = ds["source_spec"]["index_source"]["000300.XSHG"]
    raw_events, source_now = _source(source["path"])
    if source_now["sha256"] != source["sha256"]:
        raise ValueError("Industry and CSI membership come from different files")
    for k in range(1, 11):
        h = IndexHistory(raw_events, f"{907 + k:06}.SH")
        group = transitions(nums, codes, h._by_symbol)
        if ((sector > 0) & group & member).any():
            raise ValueError("Overlapping industry memberships")
        sector[group] = k
    sector[~member] = 0
    sector_gap = int(((sector[start:] == 0) & member[start:]).sum())
    pos = np.searchsorted(np.array(ds["financial_calendar"]), days)
    if not np.array_equal(np.array(ds["financial_calendar"])[pos], days):
        raise ValueError("Missing financial-calendar entries")
    cols = [p.symbol_index[s] for s in names]
    f = np.asarray(p.financial[np.ix_(cols, np.r_[0, pos[:-1]])]).transpose(1, 0, 2)
    if np.any(f[1:, :, 7] > nums[:-1].astype(int)[:, None]):
        raise ValueError("Financial publication after signal date")
    shape = member.shape
    opening = np.zeros(shape)
    close, ref = np.zeros(shape), np.zeros(shape)
    volume = np.zeros(shape)
    money = np.zeros(shape)
    paused = np.ones(shape, bool)
    dividends, split = np.zeros(shape), np.ones(shape)
    allot, rights_paid = np.zeros(shape), np.zeros(shape)
    extras = []
    for j, s in enumerate(names):
        if s not in ds["metadata"]:
            continue
        m = np.load(path / "market" / (s + ".npz"), allow_pickle=False)["values"]
        opening[:, j], close[:, j], volume[:, j], money[:, j], paused[:, j], ref[:, j] = m[
            :, [0, 3, 4, 5, 6, 7]
        ].T
        for e in p.actions.get(s, []):
            d = e["date"]
            if d < days[0] or d > days[-1]:
                continue
            i = int(np.searchsorted(days, d))
            bonus = 1.0 + e["stock_bonus"] + e["stock_gift"]
            if i and days[i] == d:
                ref[i, j] = (close[i - 1, j] - e["interest"] + e["allot_num"] * e["allot_price"]) / (
                    bonus + e["allot_num"]
                )
            # The native runner books cash at the next exchange session if
            # the stock was suspended on the ex-date, even during a long halt.
            t = i + int(days[i] == d and paused[i, j])
            if t >= len(days):
                continue
            dividends[t, j] += e["interest"]
            # For halted shares carry the last *pre-split* mark and its units
            # together, then apply the share multiplier at the first fresh quote.
            # Multiplying shares while marking at an old price would invent a gain.
            if bonus != 1.0:
                resume = t
                while resume < len(days) and paused[resume, j]:
                    resume += 1
                if resume > t:
                    extras.append((s, d, "split_on_resumption"))
                if resume < len(days):
                    split[resume, j] *= bonus
            if paused[t, j] and e["interest"]:
                extras.append((s, d, "cash_while_paused"))
            if e["allot_num"]:
                extras.append((s, d, "rights"))
                allot[t, j] += e["allot_num"]
                rights_paid[t, j] += e["allot_num"] * e["allot_price"]
    rates = np.where(st, 0.05, 0.10)
    low = np.round(ref * (1 - rates), 2)
    high = np.round(ref * (1 + rates), 2)
    live = ~paused & (opening > 0) & (close > 0)
    sell = live & (opening > low)
    sell[1:] &= ~(close[:-1] >= high[:-1])
    buy = live & (opening > low) & (opening < high)
    pool = member & ~st & live
    valid = pool & np.isfinite(f).all(axis=2)
    csi = np.load(path / "market/000300.XSHG.npz")["values"][:, 3]
    sh = np.load(path / "market/000001.XSHG.npz")["values"][:, 3]
    if not np.all((csi > 0) & (sh > 0)):
        raise ValueError("Incomplete benchmark")
    etf = read(BASE / "external/etf.json")
    prices = np.array([etf["prices"].get(day, np.nan) for day in days])
    cash = np.array([etf["dividends"].get(day, 0.0) for day in days])
    if label not in ("early", "continuous") and not np.all(prices[start:] > 0):
        raise ValueError("Expected continuous 510300 data")
    etfr = np.r_[1.0, (prices[1:] + cash[1:]) / prices[:-1]]
    tri = np.cumprod(np.where(np.isfinite(etfr), etfr, 1.0))
    result = dict(
        days=days,
        codes=np.array(codes),
        member=member,
        st=st,
        sector=sector,
        fin=f,
        opening=opening,
        close=close,
        volume=volume,
        money=money,
        paused=paused,
        pool=pool,
        valid=valid,
        sell=sell,
        buy=buy,
        dividends=dividends,
        split=split,
        allot=allot,
        rights_paid=rights_paid,
        csi=csi,
        sh=sh,
        etf=tri,
    )
    np.savez_compressed(dat, **result)
    save(
        info,
        dict(
            start=start,
            hash=sha(dat),
            label=label,
            key=p.manifest["dataset_key"],
            date=ds["run_start"],
            end=ds["run_end"],
            missing=ds["missing"],
            sector_gap=sector_gap,
            meta=ds["metadata"],
            count=len(codes),
            action_notes=extras,
            fund=etf["file"],
            etf_actions=etf["events"],
            source=source_now["sha256"],
        ),
    )
    p._connection.close()
    print(label, "prepared", ds["run_start"], ds["run_end"], shape, "missing sector days", sector_gap)


class Panel:
    def __init__(self, label):
        self.label = label
        self.meta = read(BASE / (label + "_arrays.json"))
        self.start = self.meta["start"]
        path = BASE / (label + "_arrays.npz")
        if self.meta["hash"] != sha(path):
            raise ValueError("Changed panel")
        with np.load(path, allow_pickle=False) as arrays:
            self.__dict__.update({k: arrays[k] for k in arrays.files})
        self.idx = {str(c): i for i, c in enumerate(self.codes)}
        self.month = np.array([int(t[:4]) * 12 + int(t[5:7]) - 1 for t in self.days])
        self.week = np.array([(date.fromisoformat(t).toordinal() - 1) // 7 for t in self.days])
        self.ordinal = np.array([date.fromisoformat(t).toordinal() for t in self.days])
        self.year = self.month // 12
        self.day = np.array([int(t[-2:]) for t in self.days])
        self.action = (self.dividends != 0) | (self.split != 1) | (self.allot != 0)
        self.start_event = np.flatnonzero(self.action.any(axis=1))

    def on(self, day):
        i = int(np.searchsorted(self.days, day))
        if i >= len(self.days) or self.days[i] != day:
            raise ValueError("Missing trading date " + day)
        return i

    def through(self, day):
        return int(np.searchsorted(self.days, day, side="right")) - 1


if __name__ == "__main__":
    import sys

    extra_data("--etf" in sys.argv)
    for item in sys.argv[1:]:
        if not item.startswith("--"):
            freeze(item, "--force" in sys.argv)
