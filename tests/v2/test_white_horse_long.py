"""Synthetic tests for the independent White Horse study and the capital-tail fix."""

import sys
from datetime import date, timedelta
from pathlib import Path
from struct import pack
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from quantradar2.qmt_quarterly import records
from quantradar2.runner import previous_capital_reader_snapshot

from scripts.white_horse_long.attribution import (
    aggregate,
    decompose,
    demean,
    forward,
    ranked,
)
from scripts.white_horse_long.experiments import walk_forward
from scripts.white_horse_long.extras import annual, from_filings
from scripts.white_horse_long.neighborhood import orders
from scripts.white_horse_long.panel import transitions
from scripts.white_horse_long.persistence import partial
from scripts.white_horse_long.sim import (
    REGIMES,
    Case,
    Research,
    limit_size,
    schedule,
    temperature,
)
from scripts.white_horse_long.stats import compare, hac, holm
from scripts.white_horse_long.validate import suspended_mark


def capital(t):
    return pack("<2q4dq", t, 1609459200000, 150.0, 120.0, 0.0, 0.0, 0)


def stock():
    return dict(
        report_date="2020-01-01", announce_date="2021-01-01", file_type=7004, data={"total_share": 150.0}
    )


def test_ancient_capital_only_at_tail(tmp_path):
    file = tmp_path / "cap"
    current = capital(1577836800000)
    ancient = capital(542476800000)
    file.write_bytes(current + ancient)
    assert records(7004, file, [stock()], "2015-01-01") == [("2021-01-01", 7004, "2020-01-01", (150.0,))]
    for other in (
        current + current,
        current + ancient[:-1],
        ancient + current,
        current + ancient + ancient,
        current + capital(0),
    ):
        file.write_bytes(other)
        with pytest.raises(ValueError):
            records(7004, file, [stock()], "2015-01-01")
    file.write_bytes(current + ancient)
    with pytest.raises(ValueError):
        records(7004, file, [dict(stock(), report_date="2020-01-02")], "2015-01-01")


def test_other_builds_are_not_implicitly_compatible():
    assert not previous_capital_reader_snapshot({}, {})
    build = {
        "adapter_fingerprint": "a9d39a6fa042b7764ddb2e305ffe37768cf004c51a232b5ab2c7491ff6836596",
        "source_fingerprint": "older",
    }
    assert not previous_capital_reader_snapshot(build, dict(build, source_fingerprint="different"))


def test_inclusive_effective_dates():
    dates = np.array(["20210104", "20210105", "20210106", "20210107"])
    x = transitions(dates, ["000001.SZ"], {"000001.SZ": [("20210105", 1), ("20210107", -1)]})
    assert x[:, 0].tolist() == [False, True, True, False]


def test_report_ttm_and_announcement_boundaries():
    days = ["2022-02-17", "2022-02-18", "2022-02-21", "2022-02-22"]
    series = {"2020-09-30": (0.0, 30.0), "2020-12-31": (0.0, 45.0), "2021-09-30": (0.0, 33.0)}
    assert annual(series, "2021-09-30", 1) == 48.0
    releases = [("2021-10-15", 7002, d, v) for d, v in series.items()]
    releases += [
        ("2022-02-18", 7004, "2021-12-31", (20.0,)),
        ("2022-02-21", 7002, "2021-09-30", (0.0, 50.0)),
    ]
    x = from_filings(releases, days, [20210930] * 4, np.arange(5.0, 9.0))
    assert np.isnan(x[1, 0]) and x[2, 0] == 120.0
    assert x[1:, 3].tolist() == [48.0, 48.0, 65.0]


def panel():
    t = 520
    p = SimpleNamespace()
    day = date(2018, 1, 1)
    days = []
    while len(days) < t:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    p.days = np.array(list(map(str, days)))
    p.month = np.array([d.year * 12 + d.month - 1 for d in days])
    p.day = np.array([d.day for d in days])
    p.ordinal = np.array([d.toordinal() for d in days])
    p.week = (p.ordinal - 1) // 7
    p.start = 270
    p.csi = np.ones(t) * 100
    p.codes = np.array([f"60000{j}.SH" for j in range(7)])
    p.idx = {k: i for i, k in enumerate(p.codes)}
    p.fin = np.zeros((t, 7, 8))
    p.fin[:, :, :6] = [0.7, 3.0, 5.0, 20.0, 100.0, 400.0]
    p.fin[:, :, 1] = np.arange(7, 0, -1)
    p.valid = np.ones((t, 7), bool)
    p.pool = p.valid.copy()
    p.buy = p.valid.copy()
    p.sell = p.buy.copy()
    p.opening = np.full((t, 7), 10.0)
    p.close = p.opening.copy()
    p.split = np.ones((t, 7))
    p.dividends = np.zeros((t, 7))
    p.action = np.zeros((t, 7), bool)
    p.allot = np.zeros((t, 7))
    return p


def test_previous_closes_and_quiet_market_memory():
    prices = np.r_[np.linspace(95, 105, 220), np.full(30, 100.0)]
    assert temperature(prices, "cold", "base") == "cold"
    assert temperature(prices, "cold", "fresh") == "warm"
    assert temperature(np.linspace(90, 150, 250), "warm", "base") == "hot"
    assert temperature(np.linspace(150, 90, 250), "warm", "base") == "cold"
    for mode in REGIMES:
        assert temperature(prices, "warm", mode) in ("cold", "warm", "hot")
    with pytest.raises(ValueError):
        temperature(prices[:218], "warm", "base")
    p = panel()
    p.csi[271:] = 200
    assert Research(p).states(270, 280, "M", "base", 0, False)[271] == "warm"


def test_schedules_and_no_same_day_lookahead():
    p = panel()
    for f in ("W", "B", "M", "Q", "H", "2M"):
        reviews = schedule(p, p.start, len(p.days) - 1, f)
        assert reviews[0] == p.start + 1 and np.all(np.diff(reviews) > 0)
    s = Research(p)
    t = p.start + 1
    a = s.run(Case(n=3), end=t + 1, detail=True)
    p.fin[t + 1 :, :, 1] *= -1
    b = Research(p).run(Case(n=3), end=t + 1, detail=True)
    assert a.trades == b.trades and len(a.hold[0]) == 3
    delayed = Research(p).run(Case(n=3, lag=1), end=t + 1, detail=True)
    assert not delayed.hold[0] and len(delayed.hold[1]) == 3
    p.pool[t + 1, 0] = False
    removed = Research(p).run(Case(n=3, lag=1), end=t + 1, detail=True)
    assert p.codes[0] not in removed.hold[1] and len(removed.hold[1]) == 2


def test_split_dividend_and_attribution():
    p = panel()
    t = p.start + 1
    p.action[t + 1, 0] = True
    p.split[t + 1, 0] = 2.0
    p.dividends[t + 1, 0] = 0.5
    p.opening[t + 1 :, 0] = p.close[t + 1 :, 0] = 4.75
    r = Research(p).run(Case(n=2), end=t + 2, detail=True)
    assert forward(p, t, t + 2)[0] == pytest.approx(0.0)
    assert r.nav[1] == pytest.approx(r.nav[-1])
    assert r.hold[1][p.codes[0]] == r.hold[0][p.codes[0]] * 2
    assert r.stats()["div"] > 0
    assert sum(x["pnl"] for x in r.stocks) == pytest.approx(r.nav[-1] - 1.0e6)


def test_hold_buffer_and_suspended_sell():
    p = panel()
    a = p.start
    t = schedule(p, a, a + 50, "M")[1]
    p.fin[t:, 0, 1] = 4.1
    retained = Research(p).run(Case(n=2), end=t, detail=True)
    assert p.codes[0] in retained.hold[-1]  # the third-ranked old position stays
    p.fin[t:, 0, 1] = 3.9
    p.sell[t, 0] = False
    r = Research(p).run(Case(n=2), end=t, detail=True)
    assert p.codes[0] in r.hold[-1] and len(r.hold[-1]) == 2
    p.sell[t, 0] = True
    r = Research(p).run(Case(n=2), end=t, detail=True)
    assert p.codes[0] not in r.hold[-1] and len(r.hold[-1]) == 2


def test_inference_and_pairing():
    x = np.random.default_rng(10).normal(0, 0.03, 120)
    s = compare(dict(a=x, b=x, c=x * 1.5), "a", draws=250)
    assert s["b"]["delta"] == 0 and s["b"]["adjusted_p"] == 1
    assert s["c"]["adj_hi"] > s["c"]["adj_lo"]
    assert hac([1.0, 1.0, np.nan, 1.0])["n"] == 3
    out = holm({"a": {"p": 0.01}, "b": {"p": 0.03}})
    assert out["a"]["p_holm"] == pytest.approx(0.02)


def test_paired_threshold_memory_releases_only_on_rebound():
    p = panel()
    p.csi[:271] = 100.0
    p.csi[100] = 95.0
    p.csi[101] = 105.0
    p.csi[266:271] = 104.025
    a = p.start
    s = Research(p)
    normal = orders(s, a, a + 44)
    upper = orders(s, a, a + 44, hot=91)
    assert normal == s.reviews(a, a + 44, Case())
    assert {d[1] for d in normal.values()} == {"hot"}
    assert {d[1] for d in upper.values()} == {"warm"}
    p.csi[271:] = 50.0
    assert orders(s, a, a + 44)[a + 1] == normal[a + 1]
    assert list(orders(s, a, a + 44).values())[1][1] == "cold"


def test_prior_volume_only_and_partial_sales():
    p = panel()
    p.volume = np.full_like(p.close, 100000.0)
    t = p.start + 1
    p.volume[t] = 100.0
    assert limit_size(p, t, 0, 1800, 0.01) == 1000
    assert limit_size(p, t, 0, 1800, 0) == 1800
    assert limit_size(p, t, 0, 621, 0.01) == 621
    with pytest.raises(ValueError):
        limit_size(p, 10, 0, 1800, 0.01)
    p.volume[t] = 0.0
    r = Research(p).run(Case(n=3, adv_cap=0.01), end=t, detail=True)
    assert r.limited == 3 and set(r.hold[0].values()) == {1000}
    again = schedule(p, p.start, t + 35, "M")[1]
    p.volume[t:again, 0] = 10000.0
    p.fin[again:, 0, 1] = -3.0
    r = Research(p).run(Case(n=3, adv_cap=0.01), end=again, detail=True)
    assert 0 < r.hold[-1][p.codes[0]] < 1000
    assert len(r.hold[-1]) == 3


def test_industry_residuals_and_fees_reconcile_to_cash():
    p = panel()
    t, b = p.start + 1, p.start + 3
    p.close[b] = [9.0, 10.0, 12.0, 11.0, 8.0, 14.0, 9.0]
    p.dividends[t + 1, 1] = 0.50
    p.action[t + 1, 1] = True
    r = Research(p).run(Case(n=3), end=b, detail=True)
    sector = np.array([1, 1, 1, 2, 2, 2, 2])
    score = demean(ranked(np.array([1.0, 4.0, 3.0, 3.0, 1.0, 6.0, 7.0])), sector)
    sec = dict(t=t, end=b, ids=np.arange(7), sector=sector, stock=forward(p, t, b), styles={"roa": score})
    line = decompose(sec, p, r, ["roa"])
    assert line["components"]["costs"] < 0
    assert abs(line["components"]["rounding"]) < 1e-10
    assert abs(line["components"]["overnight"]) < 1e-10
    assert sum(line["components"].values()) == pytest.approx(r.nav[-1] / 1e6 - 1.0)
    report = aggregate([line], len(r.nav))
    assert sum(d["yuan"] for d in report["components"].values()) == pytest.approx(r.nav[-1] - 1e6)
    assert all(abs(score[sector == j].mean()) < 1e-12 for j in (1, 2))
    with pytest.raises(ValueError, match="Collinear"):
        decompose(sec, p, r, ["roa", "roa"])


def test_partial_rank_strips_shared_component():
    v = np.array([-1.0, -1.0, 1.0, 1.0])
    residual = np.array([-1.0, 1.0, -1.0, 1.0])
    x = 4 * v + residual
    y = 5 * v - residual
    assert np.corrcoef(x, y)[0, 1] > 0.8
    assert partial(x, y, v[:, None]) == pytest.approx(-1.0)


def test_only_explained_double_split_is_reported():
    p = panel()
    p.days = np.array(["2006-03-24", "2006-03-27", "2006-03-28"])
    p.on = lambda d: int(np.searchsorted(p.days, d))
    p.paused = np.zeros_like(p.close, dtype=bool)
    p.paused[1, 0] = True
    p.split[2, 0] = 2.5 * 1.15
    p.close[2, 0] = 2.33
    events = [
        dict(date=d, stock_bonus=0, stock_gift=rate)
        for d, rate in [("2006-03-27", 1.5), ("2006-03-28", 0.15)]
    ]

    def check(mark, entries):
        return suspended_mark(p, p.days[-1], p.codes[0], mark, 6900, entries)

    assert check(2.33 / 1.15, events)["delta"] == pytest.approx(-2097.0)
    for mark, ev in [(2, events), (2.33 / 1.15, events[:1])]:
        with pytest.raises(ValueError):
            check(mark, ev)
    p.days[-1] = "2018-12-28"
    with pytest.raises(ValueError):
        check(2.33 / 1.15, events)


def test_walk_forward_ignores_test_months_in_selection():
    # Synthetic monthly sessions with complete four-year training and two test years.
    p = panel()
    a, b = 270, 342
    p.year = np.zeros(len(p.days), int)
    p.year[a + 1 : b + 1] = np.repeat(np.arange(2016, 2022), 12)
    p.month[a + 1 : b + 1] = np.arange(2016 * 12, 2022 * 12)
    p.days[a] = "2015-12-31"
    for t in range(a + 1, b + 1):
        p.days[t] = f"{p.year[t]}-{p.month[t] % 12 + 1:02}-28"
    p.etf = p.sh = p.csi
    s = Research(p)
    first = Case()
    second = Case(n=2)
    grid = {k.key: s.run(k, a, b) for k in (first, second)}
    x = np.tile([0.01, 0.02], 36)
    data = {first.key: x.copy(), second.key: -x.copy()}
    initial = walk_forward(s, a, b, grid, data)
    data[second.key][48:] = x[48:] + 0.70
    changed = walk_forward(s, a, b, grid, data)
    assert initial["folds"][0]["choice"] == changed["folds"][0]["choice"] == first.key
    assert initial["folds"][0]["train_end"] == "2019-12-28"
    assert initial["folds"][0]["adaptive"] == changed["folds"][0]["adaptive"]
