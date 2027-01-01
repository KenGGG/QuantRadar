import csv
import hashlib
import io
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from quantradar2.runtime import ROOT, Runtime
from quantradar2.storage import Store, encode
from quantradar2.validation_robustness import build_router
from quantradar2.validation_robustness_compute import inference
from quantradar2.validation_robustness_history import history
from quantradar2.validation_robustness_inputs import DAILY, daily_equity, digest


PATH = "/api/v2/validation/robustness"
SOURCE = "def initialize(context):\n    pass\n"


@pytest.fixture
def sandbox(tmp_path):
    runtime = Runtime(tmp_path / "quantradar2", tmp_path / "unused")
    store = Store(runtime.root / "metadata.sqlite3")
    revision = store.save_strategy("ETF 观察", SOURCE)["revision_id"]
    app = FastAPI()
    app.include_router(build_router(runtime, tmp_path, store, None))
    return TestClient(app), runtime, store, revision


def dates(first="2024-01-02", count=60):
    start = date.fromisoformat(first)
    return [(start + timedelta(days=index)).isoformat() for index in range(count)]


def save_artifact(runtime, store, run_id, name, raw):
    directory = runtime.run_dir(run_id)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_bytes(raw)
    store.register_artifacts(run_id, [{"name": name, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}])


def write_daily(sandbox, run_id, days, rates):
    _, runtime, store, _ = sandbox
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["date", "total_value"])
    value = 100_000
    for day, rate in zip(days, rates, strict=True):
        value *= 1 + rate
        writer.writerow([day + " 15:00:00", value])
    save_artifact(runtime, store, run_id, DAILY, output.getvalue().encode())


def make_run(sandbox, days, rates=None, extras=None, *, commission=.001, coverage=None, success=True, pool=None):
    _, runtime, store, revision = sandbox
    start, end = coverage or (days[0], days[-1])
    request = {
        "start_date": start, "end_date": end, "history_mode": "prepared", "initial_cash": 100_000,
        "strategy_name": "ETF 观察", "extras": extras or {}, "reference_date": "2024-01-01",
    }
    run_id = store.create_run(revision, request)["id"]
    write_daily(sandbox, run_id, days, rates if rates is not None else [0.0] * len(days))
    save_artifact(runtime, store, run_id, "strategy.py", SOURCE.encode())
    store.transition(run_id, "RUNNING")
    if not success:
        store.transition(run_id, "FAILED")
        return run_id
    effective = {"engine_policy": {"strict_data": True}, "settings": {
        "options": {"avoid_future_data": True}, "order_cost": {"fund": {"open_commission": commission}},
        "order_cost_overrides": {}, "slippage": {"value": 0.001}, "slippage_map": {},
    }}
    if pool is not None:
        effective["settings"]["options"]["universe"] = pool
    environment = {"source_fingerprint": "source", "adapter_fingerprint": "adapter",
                   "native_config_fingerprint": "config", "dependency_versions": {"bullet-trade": "0.10.0"}}
    store.transition(run_id, "SUCCEEDED", effective_json=encode(effective), environment_json=encode(environment))
    return run_id


def rolling_request(base, candidates, days, **kwargs):
    return dict(baseline_run_id=base, candidate_run_ids=candidates, start=days[0], end=days[-1],
                train_sessions=20, test_sessions=10, **kwargs)


def test_control_runs_must_be_paired_and_cannot_win_selection(sandbox):
    client, _, _, _ = sandbox
    days = dates(count=40)
    base = make_run(sandbox, days, pool=["A", "B"])
    candidate = make_run(sandbox, days, extras={"p": 1}, pool=["B", "A"])
    equal = make_run(sandbox, days, [.02] * len(days), {"mode": "equal"}, pool=["A", "B"])
    momentum = make_run(sandbox, days, [.03] * len(days), {"mode": "momentum"}, pool=["B", "A"])
    request = rolling_request(base, [candidate], days, control_run_ids=[equal, momentum])
    study = client.post(PATH + "/rolling", json=request).json()
    assert study["status"] == "completed"
    assert study["result"]["inference"]["family_size"] == 2
    for window in study["result"]["windows"]:
        assert window["selected_run_id"] == candidate
        assert len(window["test_rank"]) == 1
        controls = {row["run_id"]: row["total_return"] for row in window["control_tests"]}
        assert controls == pytest.approx({equal: 1.02 ** 10 - 1, momentum: 1.03 ** 10 - 1})
    request["control_run_ids"] = [candidate]
    assert client.post(PATH + "/rolling", json=request).status_code == 422
    for pool in (["B", "C"], None):
        request["control_run_ids"] = [make_run(sandbox, days, extras={"p": 2}, pool=pool)]
        rejected = client.post(PATH + "/rolling", json=request).json()
        assert rejected["status"] == "blocked"
        assert "universe_mismatch" in {row["status"] for row in rejected["audit"]}


def test_window_choice_ignores_next_window_and_uses_immediate_test(sandbox):
    client, _, _, _ = sandbox
    days = dates(count=47)
    base = make_run(sandbox, days)
    strong_early = make_run(sandbox, days, [.01] * 20 + [-.03] * 27, {"p": 1})
    strong_late = make_run(sandbox, days, [0] * 20 + [.05] * 27, {"p": 2})
    request = rolling_request(base, [strong_late, strong_early], days)
    first = client.post(PATH + "/rolling", json=request).json()
    assert first["status"] == "completed"
    assert first["classification"] == "historical_review"
    result = first["result"]
    assert result["tail_sessions"] == 7
    assert result["windows"][0]["train_end"] == days[19]
    assert result["windows"][0]["test_start"] == days[20]
    assert result["windows"][0]["test_end"] == days[29]
    assert result["windows"][0]["selected_run_id"] == strong_early
    assert result["windows"][0]["selected_test"]["total_return"] == pytest.approx(.97**10 - 1)
    assert result["windows"][0]["test_rank"][0]["run_id"] == strong_late
    assert result["windows"][1]["selected_run_id"] == strong_late
    assert result["selection_changes"] == 1
    assert result["parameter_stability"] == {"p": {"1": 1, "2": 1}}
    assert result["inference"]["family_size"] == 3
    assert all(test["p_holm"] is None for test in result["inference"]["tests"])
    write_daily(sandbox, strong_early, days, [.01] * 20 + [.15] * 27)
    modified = client.post(PATH + "/rolling", json=request).json()
    assert modified["id"] != first["id"]
    assert modified["result"]["windows"][0]["train_rank"] == result["windows"][0]["train_rank"]
    assert modified["result"]["windows"][0]["selected_run_id"] == strong_early
    assert modified["result"]["windows"][0]["test_rank"][0]["run_id"] == strong_early
    response = client.get(f'{PATH}/studies/{first["id"]}?download=true')
    assert response.json() == first
    assert response.headers["content-disposition"].endswith('.json"')


def test_reject_bad_hash_non_success_calendars_and_costs_without_survivor_bias(sandbox):
    client, runtime, _, _ = sandbox
    days = dates()
    base = make_run(sandbox, days)
    failed = make_run(sandbox, days, extras={"p": 1}, success=False)
    tampered = make_run(sandbox, days, extras={"p": 2})
    wrong_cost = make_run(sandbox, days, extras={"p": 3}, commission=.002)
    incomplete = make_run(sandbox, days[:12] + days[13:], extras={"p": 4})
    (runtime.run_dir(tampered) / DAILY).write_bytes(b"edited")
    request = rolling_request(base, [failed, tampered, wrong_cost, incomplete, "1" * 32], days)
    result = client.post(PATH + "/rolling", json=request).json()
    assert result["status"] == "blocked"
    assert "result" not in result
    assert {item["status"] for item in result["audit"]} == {
        "paired", "run_not_successful", "run_missing", "artifact_hash_mismatch", "assumptions_mismatch", "calendar_mismatch",
    }
    calendar = next(item for item in result["audit"] if item["status"] == "calendar_mismatch")
    assert calendar["missing_dates"] == [days[12]]
    assert client.get(PATH).json()["studies"][0]["id"] == result["id"]
    assert (runtime.root / "validation" / "robustness.sqlite3").exists()
    request["candidate_run_ids"] = ["../metadata.sqlite3"]
    assert client.post(PATH + "/rolling", json=request).status_code == 422


def test_grid_only_uses_complete_slices_and_held_out_performance(sandbox):
    client, _, _, _ = sandbox
    days = dates()
    base = make_run(sandbox, days)
    candidates = [make_run(sandbox, days, [x * y * .001] * len(days), {"x": x, "y": y, "other": 0})
                  for y in (1, 2) for x in (3, 4)]
    candidates.append(make_run(sandbox, days, [.012] * len(days), {"x": 3, "y": 1, "other": 1}))
    response = client.post(PATH + "/rolling", json=rolling_request(base, candidates, days, axes=["x", "y"])).json()
    grid = response["result"]["heatmap"]
    assert grid["status"] == "complete"
    assert len(grid["grids"]) == 1
    assert grid["grids"][0]["x"] == [3, 4]
    assert grid["grids"][0]["y"] == [1, 2]
    assert [point["mean_test_excess"] for point in grid["grids"][0]["points"] if point["x"] == 4 and point["y"] == 2] == [
        pytest.approx(1.008**10 - 1),
    ]
    sparse = client.post(PATH + "/rolling", json=rolling_request(base, candidates[1:], days, axes=["x", "y"])).json()
    assert sparse["result"]["heatmap"]["status"] == "insufficient_grid"


def test_seal_rejects_mismatches_and_concurrent_second_reveal(sandbox):
    client, _, _, _ = sandbox
    train = dates(count=20)
    test = dates("2024-02-01", count=30)
    base = make_run(sandbox, train)
    selected = make_run(sandbox, train, [.01] * len(train), {"p": 1})
    weaker = make_run(sandbox, train, [0.0] * len(train), {"p": 2})
    protocol = dict(baseline_run_id=base, candidate_run_ids=[selected, weaker], train_start=train[0],
                    train_end=train[-1], test_start=test[0], test_end=test[-1], previously_viewed=False)
    frozen = client.post(PATH + "/seals", json=protocol).json()
    assert frozen["classification"] == "historical_review"
    assert frozen["status"] == "frozen" and "result" not in frozen
    assert frozen["selection"]["selected_run_id"] == selected
    assert frozen["selection_sha256"] == digest({
        "protocol": frozen["protocol"], "selection": frozen["selection"], "registrations": frozen["registrations"],
        "created_at": frozen["created_at"], "classification": frozen["freeze_classification"],
    })
    assert client.post(PATH + "/seals", json=protocol).json()["id"] == frozen["id"]
    overlapping = client.post(PATH + "/seals", json={**protocol, "test_end": test[-2]})
    assert overlapping.status_code == 409
    test_base = make_run(sandbox, test)
    alternative = make_run(sandbox, test, [.05] * len(test), {"p": 2})
    winner = make_run(sandbox, test, [-.01] * len(test), {"p": 1})
    exposed = client.post(PATH + "/rolling", json=rolling_request(test_base, [winner], test)).json()
    assert exposed["status"] == "completed"
    url = f'{PATH}/seals/{frozen["id"]}/evaluate'
    blocked = client.post(url, json={"baseline_run_id": test_base, "selected_run_id": alternative}).json()
    assert blocked["status"] == "frozen"
    assert "result" not in blocked
    assert blocked["failed_reveals"][-1]["audit"][-1]["status"] == "freeze_mismatch"
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: client.post(url, json={"baseline_run_id": test_base, "selected_run_id": winner}), range(2)))
    assert sorted(result.status_code for result in results) == [200, 409]
    evaluated = client.get(f'{PATH}/studies/{frozen["id"]}').json()
    assert evaluated["status"] == "evaluated"
    assert evaluated["result"]["selected_test"]["total_return"] == pytest.approx(.99**30 - 1)
    assert evaluated["result"]["overlapping_rolling_study"] == exposed["id"]
    assert evaluated["selection_sha256"] == frozen["selection_sha256"]


@pytest.mark.parametrize("exposure", ["none", "declared", "failed_attempt", "rolling"])
def test_prospective_lock_and_exposure_downgrade(sandbox, monkeypatch, exposure):
    class Clock(datetime):
        current = datetime(2024, 1, 25, tzinfo=timezone.utc)

        @classmethod
        def now(cls, tz=None):
            return cls.current.astimezone(tz)

    monkeypatch.setattr("quantradar2.validation_robustness.datetime", Clock)
    client, _, _, _ = sandbox
    train, test = dates(count=20), dates("2024-02-01", count=30)
    base = make_run(sandbox, train)
    choice = make_run(sandbox, train, [.005] * 20, {"p": 1})
    protocol = dict(baseline_run_id=base, candidate_run_ids=[choice], train_start=train[0], train_end=train[-1],
                    test_start=test[0], test_end=test[-1], previously_viewed=False)
    lock = client.post(PATH + "/seals", json=protocol).json()
    assert lock["classification"] == "prospective_lock"
    url = f'{PATH}/seals/{lock["id"]}/evaluate'
    request = dict(baseline_run_id=base, selected_run_id=choice, previously_viewed=True)
    assert client.post(url, json=request).status_code == 409
    Clock.current = datetime(2024, 3, 5, tzinfo=timezone.utc)
    if exposure == "failed_attempt":
        assert client.post(url, json=request).json()["status"] == "frozen"
    test_base = make_run(sandbox, test)
    test_choice = make_run(sandbox, test, [-.005] * 30, {"p": 1})
    if exposure == "rolling":
        rolling = rolling_request(test_base, [test_choice], test)
        assert client.post(PATH + "/rolling", json=rolling).json()["status"] == "completed"
    request.update(baseline_run_id=test_base, selected_run_id=test_choice, previously_viewed=exposure == "declared")
    result = client.post(url, json=request).json()
    assert result["status"] == "evaluated"
    assert result["classification"] == ("prospective_lock" if exposure == "none" else "historical_review")
    assert lock["selection_sha256"] == result["selection_sha256"]
    assert client.post(url, json=request).status_code == 409


def test_modified_selection_is_never_exported_or_revealed(sandbox):
    client, runtime, _, _ = sandbox
    train, test = dates(count=20), dates("2024-02-01", count=30)
    base = make_run(sandbox, train)
    choice = make_run(sandbox, train, extras={"p": 1})
    protocol = dict(baseline_run_id=base, candidate_run_ids=[choice], train_start=train[0], train_end=train[-1],
                    test_start=test[0], test_end=test[-1])
    lock = client.post(PATH + "/seals", json=protocol).json()
    lock["selection"]["selected_run_id"] = base
    db = sqlite3.connect(runtime.root / "validation/robustness.sqlite3")
    try:
        with db:
            db.execute("UPDATE robustness_study SET payload=? WHERE id=?", (json.dumps(lock), lock["id"]))
    finally:
        db.close()
    assert client.get(f'{PATH}/studies/{lock["id"]}?download=true').status_code == 409
    assert client.post(PATH + "/seals", json=protocol).status_code == 409
    request = dict(baseline_run_id=base, selected_run_id=choice)
    assert client.post(f'{PATH}/seals/{lock["id"]}/evaluate', json=request).status_code == 409


def test_independent_seal_cannot_use_a_run_extending_into_test(sandbox):
    client, _, _, _ = sandbox
    all_days = dates()
    base = make_run(sandbox, all_days)
    candidate = make_run(sandbox, all_days, extras={"p": 1})
    response = client.post(PATH + "/seals", json=dict(
        baseline_run_id=base, candidate_run_ids=[candidate], train_start=all_days[0], train_end=all_days[19],
        test_start=all_days[20], test_end=all_days[-1],
    )).json()
    assert response["status"] == "blocked"
    assert "selection" not in response
    assert {item["status"] for item in response["audit"]} == {"period_mismatch"}


def test_holm_family_counts_unavailable_tests_and_direction_ties():
    result = inference({"clear": [.001] * 240, "mixed": [-.001] * 40 + [.001] * 200, "cash": [0.0] * 240})
    first, second, cash = result["tests"]
    assert first["p_raw"] == pytest.approx(2 / 4096)
    assert first["p_holm"] == pytest.approx(3 * first["p_raw"])
    assert second["p_holm"] == pytest.approx(2 * second["p_raw"])
    assert cash["ties"] == 12 and cash["p_holm"] is None


def test_etf_evidence_uses_recorded_cross_fund_and_fee_sources():
    phase2, phase3 = history(ROOT)["stages"]
    rows = {(row["role"], row["period"], row["cost_multiplier"]): row for row in phase2["metrics"]}
    assert rows["return_candidate", "development", 1]["return_wins"] == 6
    assert rows["return_candidate", "historical_review", 1]["return_wins"] == 1
    assert rows["return_candidate", "historical_review", 2]["annual_return"] == pytest.approx(.0527, abs=.00005)
    assert phase2["classification"] == "historical_review"
    assert phase2["freeze"]["return_candidate"]["cooldown"] == 40
    assert phase2["trace"] and phase2["rolling"]
    row = next(row for row in phase3["metrics"] if row["role"] == "return_candidate" and row["period"] == "historical_review" and row["cost_multiplier"] == 2)
    assert row["fees_total"] == pytest.approx(39342.9234)
    assert row["annual_return"] == pytest.approx(.1166712247)
    assert row["source"] == "VALIDATION.csv"


@pytest.mark.parametrize("raw", [
    b"date,date,total_value\n2024-01-01,2024-01-01,10\n",
    b"date,total_value\n2024-01-01,10\n2024-01-01 15:00:00,11\n",
    b"date,total_value\n2024-01-01,nan\n",
    b"date,total_value\n2024-01-01 15:00:00+00:00,10\n",
    b"date,total_value\n2024-01-01,10,5\n",
])
def test_daily_equity_rejects_ambiguous_inputs(raw):
    with pytest.raises(ValueError):
        daily_equity(raw)
