from copy import deepcopy
from datetime import date, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from quantradar2 import decision_book, validation_execution as execution

ETF = "510300.SH"
OTHER = "510500.SH"
BUDGET = {"rotation": 1.0}


def frames(count, *, volume=2_000):
    return [
        dict(date=(date(2026, 1, 1) + timedelta(days=i)).isoformat(), issues=[], signals=[],
             bars={symbol: dict(open=10.0, close=10.0, volume=volume) for symbol in (ETF, OTHER)})
        for i in range(count)
    ]


def signal(sequence, index, targets):
    sequence[index]["signals"] = [dict(strategy="rotation", targets=targets)]


def stages(sequence, params=None, budgets=BUDGET):
    params = params or execution.ExecutionRequest()
    data, budgets, cash = decision_book._normalize(sequence, budgets, params.initial_cash)
    targets = execution._targets(data, budgets)
    return [execution._study(data, targets, cash, layer) for layer in execution._layers(params)]


def test_close_target_next_open_and_delay_use_signal_date_shares():
    sequence = frames(26, volume=100_000)
    signal(sequence, 20, {ETF: 0.5})
    sequence[21]["bars"][ETF].update(open=10.5, close=10.8)
    sequence[22]["bars"][ETF].update(open=11.0, close=11.1)
    params = execution.ExecutionRequest(delay_sessions=2, fee_bps=0)
    ideal, next_open, delayed, tradable, volume, cost = stages(sequence, params)
    assert ideal["fills"][0]["date"] == sequence[20]["date"]
    assert next_open["fills"][0]["date"] == sequence[21]["date"]
    assert delayed["fills"][0]["date"] == sequence[22]["date"]
    assert {row["fills"][0]["requested"] for row in (ideal, next_open, delayed, tradable, volume, cost)} == {5_000}
    assert cost["fills"][0]["signal_date"] == sequence[20]["date"]
    assert cost["fills"][0]["liquidity"]["end"] == sequence[21]["date"]
    assert cost["days"][22]["equity"] == pytest.approx(100_500)
    assert ideal["days"][22]["equity"] == pytest.approx(105_500)
    bridge = execution._bridge([ideal, next_open, delayed, tradable, volume, cost])
    assert bridge["total_drag_cash"] == pytest.approx(5_000)
    assert sum(row["drag_cash"] for row in bridge["steps"]) == pytest.approx(5_000)
    assert bridge["cash_residual"] == pytest.approx(0)
    assert bridge["return_residual"] == pytest.approx(0)


def test_held_symbol_missing_before_dividend_is_a_snapshot_error():
    sequence = frames(24)
    signal(sequence, 20, {ETF: 0.5})
    data, budgets, cash = decision_book._normalize(sequence, BUDGET, 100_000)
    targets = execution._targets(data, budgets)
    del data[22]["bars"][ETF]
    with pytest.raises(execution.market.SnapshotError, match=ETF):
        execution._ledger(data, targets, cash, execution._layers(execution.ExecutionRequest())[-1])


def test_volume_and_cash_causes_allocate_separate_shares():
    sequence = frames(24, volume=7_500)
    signal(sequence, 20, {ETF: 1.0})
    sequence[21]["bars"][ETF]["open"] = 10.9
    result = stages(sequence, execution.ExecutionRequest(participation_pct=1.3))[-1]
    fill = result["fills"][0]
    assert fill["status"] == "partial"
    assert fill["requested"] == 10_000
    assert fill["shares"] == 9_100
    assert fill["liquidity"]["cap_shares"] == 9_700
    assert fill["restrictions"] == [
        {"code": "volume_cap", "unfilled_shares": 300},
        {"code": "cash", "unfilled_shares": 600},
    ]
    assert result["metrics"]["partial"] == result["metrics"]["constrained"] == 1
    assert result["metrics"]["rejected"] == 0
    assert result["metrics"]["unfilled_share_residual"] == 0
    assert all(row["cash"] >= 0 for row in result["days"])


@pytest.mark.parametrize(("index", "updates", "participation", "reason"), [
    (9, {}, 1, "volume_history"),
    (21, {"suspended": True}, 0, "suspended"),
    (21, {"open": 11.0}, 0, "limit_up"),
    (21, {"open": 0.0}, 1, "missing_open"),
    (21, {}, 0, "volume_cap"),
])
def test_rejections_are_separate_from_partial_and_precede_later_limits(index, updates, participation, reason):
    sequence = frames(24)
    signal(sequence, index - 1, {ETF: 0.5})
    sequence[index]["bars"][ETF].update(updates)
    result = stages(sequence, execution.ExecutionRequest(participation_pct=participation))[-1]
    assert len(result["fills"]) == 1  # No implicit retry.
    fill = result["fills"][0]
    assert fill["status"] == "rejected"
    assert fill["shares"] == 0
    assert fill["restrictions"] == [{"code": reason, "unfilled_shares": 5_000}]
    assert result["metrics"]["partial"] == 0
    assert result["metrics"]["restrictions"][reason]["rejected"] == 1


def test_dividend_sell_first_and_costs_reconcile_daily():
    sequence = frames(26, volume=100_000)
    signal(sequence, 20, {OTHER: 0.9})
    signal(sequence, 21, {ETF: 0.9})
    sequence[22]["bars"][OTHER].update(open=9.5, close=9.5, dividend=0.5)
    costs = execution.ExecutionRequest(fee_bps=10, slippage_bps=20)
    result = stages(sequence, costs)[-1]
    execute_day = [row for row in result["fills"] if row["date"] == sequence[22]["date"]]
    assert [row["symbol"] for row in execute_day] == [OTHER, ETF]
    sale, buy = execute_day
    assert sale["price"] == pytest.approx(9.5 * (1 - .002))
    assert buy["price"] == pytest.approx(10 * (1 + .002))
    assert buy["fee"] == pytest.approx(abs(buy["shares"]) * buy["price"] * .001)
    assert sale["start_cash"] == pytest.approx(result["days"][21]["cash"] + 4_500)
    assert buy["start_cash"] == sale["end_cash"]
    assert result["days"][22]["dividends"] == 4_500
    assert result["metrics"]["max_accounting_residual"] < 1e-6


def test_delayed_capacity_is_prefix_consistent_and_ignores_execution_day_volume_and_close():
    sequence = frames(29)
    signal(sequence, 20, {ETF: 0.7})
    signal(sequence, 23, {OTHER: 0.6})  # The old batch executes that morning.
    signal(sequence, 27, {ETF: 0.2})
    params = execution.ExecutionRequest(delay_sessions=3)
    full = stages(sequence, params)
    cut = stages(sequence[:24], params)
    for short, long in zip(cut, full, strict=True):
        assert short["days"] == long["days"][:24]
        assert short["plans"] == [row for row in long["plans"] if row["date"] <= sequence[23]["date"]]
        assert short["fills"] == [row for row in long["fills"] if row["date"] <= sequence[23]["date"]]
    assert cut[-1]["pending"]
    patched = deepcopy(sequence)
    patched[23]["bars"][ETF].update(volume=0, close=500.0)
    patched[24]["bars"][ETF].update(volume=12345678, open=2.0)
    assert stages(patched, params)[-1]["fills"][0] == full[-1]["fills"][0]
    assert full[-1]["fills"][0]["liquidity"]["start"] == sequence[3]["date"]
    assert full[-1]["fills"][0]["liquidity"]["end"] == sequence[22]["date"]


def test_new_signal_cancels_stale_delayed_order_before_its_scheduled_open():
    sequence = frames(25, volume=100_000)
    signal(sequence, 20, {ETF: 1.0})
    signal(sequence, 22, {})
    cost = stages(sequence, execution.ExecutionRequest(delay_sessions=3))[-1]
    assert cost["fills"] == []
    assert cost["pending"] == []
    assert cost["metrics"]["superseded"] == 1
    assert cost["metrics"]["rejected"] == 0
    assert cost["superseded"][0]["signal_date"] == sequence[20]["date"]
    assert cost["superseded"][0]["canceled_date"] == sequence[22]["date"]


def test_execution_api_calculates_capacity_and_preserves_independent_legacy_reference(tmp_path, monkeypatch):
    sequence = frames(26)
    signal(sequence, 20, {ETF: 0.8})
    signal(sequence, 22, {})
    source = dict(label="fixture", start=sequence[0]["date"], end=sequence[-1]["date"],
                  hash="hash", warnings=["one", "two"])
    monkeypatch.setattr(execution.market, "load_snapshot", lambda root: (sequence, source))
    app = FastAPI()
    app.include_router(execution.build_router(None, tmp_path, None, None))
    client = TestClient(app)
    url = "/api/v2/validation/execution"
    assert client.get(url).json()["initial_cash"] == 100_000
    result = client.post(url, json={}).json()
    assert result["baseline"]["matched"]
    assert result["baseline"]["receipts_compared"] > 0
    assert [row["initial_cash"] for row in result["capacity"]] == [100_000, 1_000_000, 5_000_000, 10_000_000]
    assert all(row["partial"] > 0 for row in result["capacity"])
    assert result["capacity"][-1]["fill_ratio"] < result["capacity"][0]["fill_ratio"]
    changed = client.post(url, json={"initial_cash": 400_000, "fee_bps": 100, "slippage_bps": 30,
                                         "delay_sessions": 2, "participation_pct": 0}).json()
    assert changed["baseline"] == result["baseline"]
    assert changed["run_id"] != result["run_id"]
    assert changed["stages"][-1]["metrics"]["rejected"] == 1
    assert [row["initial_cash"] for row in changed["capacity"] if row["selected"]] == [400_000]
    assert client.post(url, json={"initial_cash": True}).status_code == 422
    assert client.post(url, json={"delay_sessions": 1.5}).status_code == 422
    assert client.post(url, json={"path": "other"}).status_code == 422


def test_missing_or_modified_frozen_input_blocks(tmp_path):
    app = FastAPI()
    app.include_router(execution.build_router(None, tmp_path, None, None))
    client = TestClient(app)
    url = "/api/v2/validation/execution"
    response = client.post(url, json={})
    assert response.status_code == 409
    assert "冻结文件" in response.json()["detail"]
    calendar = tmp_path / execution.market.CALENDAR
    calendar.parent.mkdir(parents=True)
    calendar.write_bytes(b"unverified")
    modified = client.post(url, json={})
    assert modified.status_code == 409
    assert "校验不符" in modified.json()["detail"]
