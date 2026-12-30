import json
from datetime import datetime
from hashlib import sha256

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from quantradar2.advisory import PORTFOLIO_ID, Conflict, cards, feishu, tracking
from quantradar2.advisory import calendar_rules as calendar
from quantradar2.advisory.engine import PENDING
from quantradar2.advisory.scheduler import AdvisoryScheduler
from quantradar2.advisory.store import AdvisoryStore
from quantradar2.frozen import canonical
from quantradar2.routes.advisory import build_router, estimate_fee
from quantradar2.runtime import Runtime
from quantradar2.storage import Store

DAY = "2026-12-30"
AT = datetime.fromisoformat(DAY + "T17:40:00+08:00")
SRC = "def initialize(context):\r\n    pass\r\n"


@pytest.fixture
def tracking_app(tmp_path, monkeypatch):
    runtime = Runtime(tmp_path, tmp_path / "offline.env")
    research = Store(tmp_path / "metadata.sqlite3")
    strategy = research.save_strategy("独立策略", SRC)
    schedule = AdvisoryScheduler(research, runtime)
    api = FastAPI()
    api.include_router(build_router(research, runtime, schedule))
    original = calendar.local_time
    monkeypatch.setattr(calendar, "local_time", lambda value=None: original(value or AT))
    monkeypatch.setattr(calendar, "index_days", lambda: frozenset())
    monkeypatch.setattr(feishu, "load_binding", lambda: object())
    monkeypatch.setattr(feishu, "post", lambda *_: ("accepted", 0))
    with TestClient(api, base_url="http://testserver/api/v2/advisory/") as client:
        yield client, strategy, research, schedule


def connect(client, strategy):
    return client.post("portfolios", json={"strategy_id": strategy["id"], "revision_id": strategy["revision_id"]})


def test_scope_changes_ledger_and_history(tracking_app):
    client, strategy, research, schedule = tracking_app
    assert "source" not in client.get("strategy-options").json()[0]
    bad = research.save_strategy("另一个", "pass\n")
    assert connect(client, {**bad, "revision_id": strategy["revision_id"]}).status_code == 409
    result = connect(client, strategy)
    assert result.status_code == 201
    p = result.json()
    assert not p["auto_push_enabled"] and p["tracking_mode"] == "snapshot"
    assert connect(client, strategy).status_code == 409
    q = {"portfolio_id": p["id"]}
    assert client.patch("portfolio", params=q, json={"portfolio_id": PORTFOLIO_ID, "name": "wrong"}).status_code == 409
    assert client.patch("portfolio", json={**q, "name": "新账户", "initial_cash": 300000}).status_code == 200
    assert client.get("overview").json()["portfolio"]["initial_cash"] == 1_000_000
    edits = client.get("portfolios/" + p["id"] + "/history").json()["changes"]
    assert [e["action"] for e in edits] == ["UPDATE", "CREATE"]
    assert edits[0]["before"]["initial_cash"] == 1_000_000 and edits[0]["after"]["initial_cash"] == 300000
    signal = client.post("signals/run", json=q).json()
    assert signal["kind"] == "warning" and "白马" not in signal["body"]
    assert client.get("signals").json() == []
    assert client.post("signals/run", json={**q, "refresh_data": True}).status_code == 409
    assert not research.runs()
    card = "signals/" + signal["id"] + "/card"
    assert client.get(card).status_code == 404
    assert client.get(card, params=q).json()["template"] == "orange"
    assert client.post(card.replace("/card", "/push")).status_code == 404
    assert client.post(card.replace("/card", "/push"), params=q).json()["feishu_status"] == "accepted"
    trade = dict(side="BUY", symbol="600000.SH", price=10, shares=100, executed_at=DAY + " 13:00",
                 signal_id=signal["id"])
    assert client.post("executions", json=trade).status_code == 422
    row = client.post("executions", json={**q, **trade}).json()["execution"]
    assert not client.get("executions").json()
    path = "executions/" + row["id"]
    assert client.put(path, json={"shares": 200}).status_code == 409
    assert client.delete(path).status_code == 409
    assert client.get(path + "/history").status_code == 404
    assert client.put(path, json={**q, "shares": 200}).status_code == 200
    assert client.get(path + "/history", params=q).json()[0]["before"]["shares"] == 100
    assert client.get("overview", params=q).json()["performance"]["holdings"][0]["shares"] == 200
    assert client.delete(path, params=q).status_code == 200
    assert len(client.get(path + "/history", params=q).json()) == 2
    assert client.get("overview").json()["performance"]["holdings"] == []
    research.save_strategy("独立策略", "pass\n", strategy["id"])
    assert connect(client, strategy).status_code == 409
    assert schedule.store.portfolio(p["id"])["revision_id"] == strategy["revision_id"]


def test_isolation_of_scheduler_and_daily_claims(tracking_app, monkeypatch):
    client, strategy, _, scheduler = tracking_app
    p = connect(client, strategy).json()
    scheduler.store.update_portfolio(p["id"], {"auto_push_enabled": True})
    real = scheduler.engine.run

    def fail_one(portfolio_id, **kwargs):
        if portfolio_id == PORTFOLIO_ID:
            raise RuntimeError("private")
        return real(portfolio_id, **kwargs)

    monkeypatch.setattr(scheduler.engine, "run", fail_one)
    scheduler.tick(AT)
    assert "核验失败" in scheduler.status()["last_result"]
    assert scheduler.status(p["id"])["last_result"] == "warning · accepted"
    assert not scheduler.store.signals(PORTFOLIO_ID)
    assert real(PORTFOLIO_ID, send_feishu=True, now=AT)["feishu_status"] == "accepted"


def create_snapshot(research, runtime, strategy, empty=False):
    request = dict(end_date=DAY, reference_date=DAY, start_date="2026-12-01", frequency="day", initial_cash=10000,
                   data_mode="prepared", data_check=dict(checked_at=AT.isoformat()), extras={}, benchmark="000001.XSHG")
    run_id = research.create_run(strategy["revision_id"], request)["id"]
    with research.connection() as db:
        db.execute("UPDATE runs SET status='SUCCEEDED' WHERE id=?", (run_id,))
    path = runtime.run_dir(run_id)
    (path / "prepared").mkdir(parents=True)
    archive = {}
    frozen = {k: v for k, v in request.items() if k not in {"data_mode", "data_check"}}
    identity = dict(strategy_sha256=tracking.digest(SRC), reference_date=DAY,
                    request_sha256=sha256(canonical(frozen)).hexdigest())
    for name, value in (("prepared/dynamic-manifest.json", {}), ("prepared/task-identity.json", identity)):
        raw = json.dumps(value).encode()
        (path / name).write_bytes(raw)
        archive[name] = sha256(raw).hexdigest()
    artifacts = {
        "strategy.py": SRC.replace("\r\n", "\n"),
        "request.json": json.dumps(request),
        "prepared_archive.json": json.dumps(archive),
        "effective_config.json": json.dumps(dict(request=request, engine_policy=dict(strict_data=True))),
        "daily_positions.csv": "date,code,amount,price,value\n" + ("" if empty else DAY + ",510300.XSHG,100,4,400\n"),
        "daily_records.csv": "date,cash,positions_value,total_value\n" + DAY +
                             (",10000,0,10000\n" if empty else ",9600,400,10000\n"),
    }
    records = []
    for name, value in artifacts.items():
        (path / name).write_bytes(value.encode())
        records.append(dict(name=name, sha256=sha256(value.encode()).hexdigest()))
    (path / "completion.json").write_bytes(json.dumps(dict(status="SUCCEEDED", artifacts=records)).encode())
    return run_id, request, path


@pytest.mark.parametrize("empty", [True, False])
def test_snapshot_strict_date_and_immutable_revision(tracking_app, empty):
    client, strategy, research, scheduler = tracking_app
    p = connect(client, strategy).json()
    q = {"portfolio_id": p["id"]}
    first = client.post("signals/run", json={**q, "send_feishu": True}).json()
    assert first["kind"] == "warning" and first["feishu_status"] == "accepted"
    run_id, req, path = create_snapshot(research, scheduler.engine.runtime, strategy, empty)
    # 101 more recent experiments and a source edit must not displace the pinned run.
    latest = research.save_strategy("更名", "pass", strategy["id"])
    for _ in range(101):
        research.create_run(latest["revision_id"], req)
    formal = client.post("signals/run", json={**q, "send_feishu": True}).json()
    assert formal["kind"] == "snapshot" and formal["run_id"] == run_id
    assert formal["feishu_status"] == "accepted" and formal["snapshot"]["total_value"] == 10000
    assert scheduler.store.accepted_formal(p["id"], DAY) and not scheduler.store.accepted_formal(PORTFOLIO_ID, DAY)
    assert len(formal["items"]) == (0 if empty else 1)
    if not empty:
        assert formal["items"][0]["symbol"] == "510300.SH"
        assert formal["items"][0]["action"] == "POSITION" and formal["items"][0]["suggested_shares"] is None
    preview = client.get("signals/" + formal["id"] + "/card", params=q).json()
    assert "数据补齐更新" in preview["title"] and preview["template"] == "turquoise"
    (path / "daily_records.csv").write_bytes(b"changed")
    assert client.post("signals/run", json=q).json()["kind"] == "warning"
    research.create_run(strategy["revision_id"], req)
    assert PENDING in client.post("signals/run", json=q).json()["body"]


def test_card_failure_before_dispatch_does_not_lock_slot(tracking_app, monkeypatch):
    client, strategy, research, scheduler = tracking_app
    p = connect(client, strategy).json()
    q = {"portfolio_id": p["id"]}
    signal = client.post("signals/run", json=q).json()
    url = "signals/" + signal["id"] + "/push"
    with monkeypatch.context() as scoped:
        def fail_render(_):
            raise RuntimeError("private")

        scoped.setattr(cards, "interactive", fail_render)
        assert client.post(url, params=q).status_code == 409
        with scheduler.store.connection() as db:
            assert db.execute("SELECT COUNT(*) FROM advisory_deliveries").fetchone()[0] == 0
    assert client.post(url, params=q).json()["feishu_status"] == "accepted"
    assert client.post(url, params=q).status_code == 409


@pytest.mark.parametrize("symbol", ["510300.SH", "159915.SZ"])
def test_fund_stamp_fee(symbol):
    assert estimate_fee(dict(execution_status="FILLED", executed_at=DAY, side="SELL",
                             symbol=symbol, shares=1000, price=10)) == 5


def test_interactive_payload_is_bounded_and_redacted():
    body = ("【数据预警】白马 · 模拟仓 · 2026-12-30 盘后建议 · v1\n沪深 300  3,950.52  +0.98% · 冷市\n"
            "220 日位置 1.78%\n沪深 300 主板候选中，241/242 只可核验。\n本次暂停输出操作建议。")
    preview = cards.layout(body)
    assert [g["label"] for g in preview["groups"]] == ["指数与温度", "待核验数据", "说明"]
    assert preview["template"] == "orange"
    payload = json.loads(feishu.payload(body, "test-signing", 1000))
    assert payload["msg_type"] == "interactive"
    assert payload["card"]["schema"] == "2.0"
    assert payload["timestamp"] == "1000" and "test-signing" not in json.dumps(payload)
    assert payload["card"]["header"]["title"]["content"] == preview["title"]
    assert any(e["tag"] == "hr" for e in payload["card"]["body"]["elements"])
    unsafe = "策略 · 模拟仓 · 明日\n*ST证券 <at id=all></at> [link](https://fake.invalid)"
    raw = json.dumps(cards.interactive(unsafe), ensure_ascii=False)
    assert "<at " not in raw and "https://" not in raw
    with pytest.raises(Conflict):
        feishu.validate_card("正文" * 10_000)


def test_in_place_upgrade_preserves_rows_and_offline_receipts(tracking_app):
    client, strategy, research, scheduler = tracking_app
    legacy = client.post("signals/run", json={"send_feishu": True}).json()
    with scheduler.store.connection(write=True) as db:
        db.execute("DELETE FROM advisory_migrations WHERE name='tracking-v1'")
        db.execute("DROP TABLE advisory_bindings")
        db.execute("DROP TABLE advisory_portfolio_edits")
    restored = AdvisoryStore(scheduler.store.path)
    assert restored.portfolio()["tracking_mode"] == "white_horse"
    assert restored.signal(legacy["id"]) == legacy
    second = AdvisoryStore(scheduler.store.path)
    assert len(second.portfolios()) == 1
    assert len(second.signals(PORTFOLIO_ID)) == 1
    assert second.signal(legacy["id"])["feishu_status"] == "accepted"
