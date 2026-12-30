"""Portable integration tests. No saved personal data or running services required."""
from datetime import date, timedelta
import sqlite3

import pytest
from fastapi.testclient import TestClient

from quantradar2.api import create_app
from quantradar2.decision_market import INSTRUMENTS, generate_signals, SnapshotError
from quantradar2.routes import decision
from quantradar2.runtime import Runtime


def snapshot(_root):
    rows = []
    for i in range(75):
        day = date(2025, 1, 1) + timedelta(days=i)
        if day.weekday() < 5:
            bars = {}
            for symbol in INSTRUMENTS:
                px = 2.0 + (i * .001 if symbol == "510300.SH" else 0)
                bars[symbol] = dict(open=px, close=px, volume=100_000, dividend=0.0)
            rows.append(dict(date=day.isoformat(), bars=bars, issues=[]))
    return generate_signals(rows), dict(hash="0"*64, start=rows[0]["date"], end=rows[-1]["date"],
                                         label="测试日线", warnings=["仅测试"])


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(decision, "load_snapshot", snapshot)
    runtime = Runtime(tmp_path, tmp_path/"not-configured.env")
    with TestClient(create_app(runtime, worker=False, decision_data=tmp_path)) as client:
        yield client


URL = "/api/v2/decision"
MIXED = {"budgets": dict(rotation=.5, trend=.3, bond=.2)}


def test_simulation_api_nets_exposure_and_persists_per_run(api, tmp_path):
    initial = api.get(URL).json()
    assert initial["mode"] == "historical_simulation"
    assert initial["screen"]["eligible_for_live_trading"] is False
    assert initial["initial_cash"] == 100_000
    assert api.get(URL+"/runs").json() == []
    result = api.post(URL, json=MIXED).json()
    assert result == api.get(URL).json() == api.post(URL, json=MIXED).json()
    idx = next(i for i, d in enumerate(result["days"]) if d["orders"])
    planned = result["days"][idx]
    actual = result["days"][idx+1]
    assert all(f["signal_date"] == planned["date"] for f in actual["fills"])
    assert len(planned["orders"]) == len(set(o["symbol"] for o in planned["orders"])) == 2
    fund = next(p for p in planned["positions"] if p["symbol"] == "510300.SH")
    assert fund["parts"] == {"rotation": .4, "trend": .24}
    assert fund["target"] == pytest.approx(.64)
    assert api.get("/api/v2/runs").json() == []
    assert len(api.get(URL+"/runs").json()) == 1
    key = result["run_id"]
    assert api.get(URL+"/runs/"+key).json() == result
    with sqlite3.connect(tmp_path/"decision-replays.sqlite3") as db:
        db.execute("UPDATE replays SET payload = ?", (b"corrupt",))
    assert api.get(URL+"/runs/"+key).status_code == 409


def test_cannot_inject_live_settings_or_commit_invalid_result(api, monkeypatch):
    previous = api.post(URL, json=MIXED).json()
    assert api.post(URL, json={**MIXED, "mode": "live"}).status_code == 422
    assert api.post(URL, json={"budgets": {"trend": 1}}).status_code == 422
    assert api.post(URL, json={"budgets": dict(rotation=1, trend=.5, bond=0)}).status_code == 422
    assert api.get(URL, headers={"origin":"https://unrelated.example"}).status_code == 403
    assert api.get(URL).json() == previous

    def broken(_):
        raise SnapshotError("数据已经变化")
    monkeypatch.setattr(decision, "load_snapshot", broken)
    assert api.get(URL).status_code == 409
    assert api.post(URL, json=MIXED).status_code == 409
    assert api.get(URL+"/runs/"+previous["run_id"]).json() == previous
