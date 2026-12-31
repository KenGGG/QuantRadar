"""The chart is a view of a dated, portfolio-scoped workpaper, never a live quote."""

from datetime import date, timedelta
from hashlib import sha256
import json

from fastapi import FastAPI
from fastapi.testclient import TestClient
import numpy as np
import pytest

from quantradar2.advisory import PORTFOLIO_ID
from quantradar2.advisory.store import AdvisoryStore
from quantradar2.advisory.trends import _month_ago
from quantradar2.routes.advisory import build_router
from quantradar2.runtime import Runtime


@pytest.mark.parametrize("end,expected", [
    ("2026-03-31", "2026-02-28"), ("2024-03-30", "2024-02-29"),
    ("2026-01-31", "2025-12-31"), ("2026-12-31", "2026-11-30"), ("2026-11-02", "2026-10-02"),
])
def test_calendar_month(end, expected):
    assert _month_ago(date.fromisoformat(end)).isoformat() == expected


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")
    return digest(path)


@pytest.fixture
def sample(tmp_path):
    rt = Runtime(tmp_path, tmp_path / "no-config")
    store = AdvisoryStore(rt, import_legacy=False)
    app = FastAPI()
    app.include_router(build_router(store, rt))
    run = "1" * 32
    root = rt.run_dir(run) / "prepared"
    market = root / "market"
    market.mkdir(parents=True)
    end = date(2026, 3, 31)
    dates = [end - timedelta(days=n) for n in range(368, -1, -1)]
    days = [d.isoformat() for d in dates if d.weekday() < 5]
    data = dict(calendar=days, kind="historical_equity", version=2, run_end=days[-1])
    bars = np.zeros((len(days), 8))
    bars[:, 3:5] = [10, 100]
    bars[-1, 3] = 11.5
    a, b = market / "000001.XSHE.npz", market / "601117.XSHG.npz"

    def prepare(*, change=None, corrupt=None, partial=True, duplicate=False, calendar=days, run_id=run):
        rows = bars.copy()
        if change:
            change(rows)
        np.savez_compressed(a, values=rows)
        np.savez_compressed(b, values=bars)
        if corrupt:
            corrupt(b)
        files = {r"market\000001.XSHE.npz": digest(a), "market/601117.XSHG.npz": digest(b),
                 "financial.npy": "deliberately not on disk",
                 "dataset.json": write_json(root / "dataset.json", data | dict(calendar=calendar))}
        if duplicate:
            files["market/000001.XSHE.npz"] = digest(a)
        manifest = dict(version=2, files=files, dataset_key="snapshot")
        paper = dict(trade_date=days[-1], run_id=run_id, counts={"ranked": 1}, complete_for_delivery=not partial,
                     holdings=[dict(symbol="000001.SZ", price=11.5), dict(symbol="601117.SH", price=11.5)],
                     rows=[dict(symbol="000001.SZ", status="ranked", close=11.5),
                           dict(symbol="600000.SH", status="rejected", close=6)],
                     closes=[dict(day=d, close=4000) for d in days[-220:]], dataset_key="snapshot",
                     task_identity_sha256=write_json(root / "task-identity.json", {"id": run}),
                     manifest_sha256=write_json(root / "dynamic-manifest.json", manifest))
        signal = store.add_signal(store.portfolio(), days[-1], days[-1]+"T16:25:00+08:00",
                                  dict(kind="warning" if partial else "plan", workpaper=paper,
                                       run_id=run_id, body="快照"))
        return "/api/v2/advisory/signals/" + signal["id"] + "/trends", signal

    with TestClient(app) as client:
        yield client, prepare, root, days


@pytest.mark.parametrize("partial", [True, False])
def test_scoped_rank_and_off_index_holding(sample, partial):
    client, prepare, root, days = sample
    url, signal = prepare(partial=partial)
    assert client.get(url+"?portfolio_id=other").status_code == 404
    res = client.get(url+"?portfolio_id="+PORTFOLIO_ID+"&symbol=600000.SH")
    assert res.status_code == 200 and "no-store" in res.headers["cache-control"]
    assert res.headers["x-content-type-options"] == "nosniff"
    body = res.json()
    assert body["signal_id"] == signal["id"] and body["workpaper_digest"] == signal["workpaper_digest"]
    assert body["trade_date"] == days[-1] and body["portfolio_id"] == PORTFOLIO_ID
    assert body["price_basis"] == "unadjusted"
    # February 28 is a Saturday. The first included session is March 2.
    assert body["dates"] == [day for day in days if day >= "2026-03-02"]
    assert set(body["series"]) == {"000001.SZ", "601117.SH"}
    assert body["series"]["601117.SH"]["change_pct"] == pytest.approx(15)
    assert len(body["series"]["000001.SZ"]["closes"]) == len(body["dates"])
    assert str(root) not in res.text


@pytest.mark.parametrize("path", ["dynamic-manifest.json", "dataset.json", "task-identity.json"])
def test_invalid_archive_is_not_served(sample, path):
    client, prepare, root, _ = sample
    url, _ = prepare()
    (root / path).write_bytes(b"changed")
    result = client.get(url)
    assert result.status_code == 409 and str(root) not in result.text
    (root / path).unlink()
    assert client.get(url).status_code == 409


def test_wrong_window_duplicate_manifest_or_invalid_run(sample):
    client, prepare, _, days = sample
    for params in [dict(calendar=days + ["2026-04-01"]), dict(calendar=days[:-2]+[days[-3],days[-1]]),
                   dict(duplicate=True), dict(run_id="invalid")]:
        url, _ = prepare(**params)
        assert client.get(url).status_code == 409


def test_paused_missing_and_invalid_prices_do_not_form_flat_lines(sample):
    client, prepare, _, _ = sample

    def change(rows):
        rows[-2, 6] = 1  # a filled close during a pause
        rows[-3, 4] = 0
        rows[-4, 3] = np.nan
        rows[-5, 4] = np.inf
        rows[-6, 3] = -1

    url, _ = prepare(change=change)
    result = client.get(url).json()["series"]["000001.SZ"]
    assert result["closes"][-7:] == [10, None, None, None, None, None, 11.5]
    assert result["change_pct"] == pytest.approx(15)


@pytest.mark.parametrize("day", ["2026-03-02", "2026-03-31"])
def test_missing_endpoint_must_not_shorten_period(sample, day):
    client, prepare, _, days = sample

    def no_trade(bars):
        bars[days.index(day), 4] = 0

    url, _ = prepare(change=no_trade)
    series = client.get(url).json()["series"]
    assert series["000001.SZ"]["change_pct"] is None
    assert series["601117.SH"]["change_pct"] == pytest.approx(15)


@pytest.mark.parametrize("defect", ["shape", "broken", "changed", "missing", "mark"])
def test_one_damaged_stock_is_isolated(sample, defect):
    client, prepare, root, _ = sample

    def corrupt(path):
        if defect == "shape":
            np.savez_compressed(path, values=np.ones((12, 3)))
        if defect == "broken":
            path.write_bytes(b"unreadable")

    def adjust(bars):
        if defect == "mark":
            bars[-1, 3] = 7.0

    url, _ = prepare(corrupt=corrupt, change=adjust)
    filename = root / "market/601117.XSHG.npz"
    if defect == "changed":
        filename.write_bytes(filename.read_bytes() + b"extra")
    if defect == "missing":
        filename.unlink()
    series = client.get(url).json()["series"]
    bad, good = ("000001.SZ", "601117.SH") if defect == "mark" else ("601117.SH", "000001.SZ")
    assert series[bad] is None and series[good]["change_pct"] == pytest.approx(15)
