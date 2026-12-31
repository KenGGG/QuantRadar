import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from quantradar2.advisory import PORTFOLIO_ID
from quantradar2.advisory import calendar_rules as calendar, engine, feishu
from quantradar2.advisory.scheduler import AdvisoryScheduler
from quantradar2.advisory.store import AdvisoryStore
from quantradar2.routes.advisory import build_router
from quantradar2.runtime import Runtime

URL = "/api/v2/advisory"
NOW = datetime.fromisoformat("2026-12-30T18:00:00+08:00")


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(calendar, "index_days", lambda: frozenset())
    actual_time = calendar.local_time
    monkeypatch.setattr(calendar, "local_time", lambda value=None: actual_time(NOW if value is None else value))
    monkeypatch.setattr(engine, "reference_closes", lambda _: {})
    monkeypatch.setattr(feishu, "load_binding", lambda: object())
    sends = []

    def post(binding, body, now):
        assert isinstance(body, feishu.PreparedCard)
        sends.append(body.text)
        return "accepted", 0

    monkeypatch.setattr(feishu, "post", post)
    runtime = Runtime(tmp_path, tmp_path / "data-service.env")
    store = AdvisoryStore(runtime.root / "advisory.sqlite3", import_legacy=False)
    scheduler = AdvisoryScheduler(store, runtime)
    mini = FastAPI()
    mini.include_router(build_router(store, runtime, scheduler))
    with TestClient(mini) as client:
        yield SimpleNamespace(client=client, store=store, scheduler=scheduler, engine=scheduler.engine, sends=sends)


@pytest.mark.parametrize(("stamp", "trading", "allowed", "next_day"), [
    ("2026-12-30T06:59:00+00:00", True, False, "2026-12-31"),
    ("2026-12-30T07:00:00+00:00", True, True, "2026-12-31"),
    ("2026-02-23T18:00:00+08:00", False, False, "2026-02-24"),
    ("2026-09-20T18:00:00+08:00", False, False, "2026-09-21"),
    ("2026-12-31T18:00:00+08:00", True, True, "2027-01-04"),
    ("2027-02-05T18:00:00+08:00", False, False, "2027-02-15"),
    ("2027-06-09T18:00:00+08:00", False, False, "2027-06-10"),
    ("2027-10-09T18:00:00+08:00", False, False, "2027-10-11"),
    ("2028-01-04T18:00:00+08:00", False, False, None),
])
def test_calendar(monkeypatch, stamp, trading, allowed, next_day):
    monkeypatch.setattr(calendar, "index_days", lambda: frozenset())
    result = calendar.market_status(datetime.fromisoformat(stamp))
    assert result["now"].endswith("+08:00")
    assert result["is_trading_day"] is trading
    assert result["can_push_now"] is allowed
    assert result["next_trading_day"] == next_day


def test_local_index_closure_never_overrides_exchange_holiday(monkeypatch):
    monkeypatch.setattr(calendar, "index_days", lambda: {"2026-12-28", "2026-12-30", "2027-01-01"})
    assert not calendar.market_status(datetime(2026, 12, 29, 18))["can_push_now"]
    assert not calendar.market_status(datetime(2027, 1, 1, 18))["can_push_now"]


def test_overview_and_settings(app):
    result = app.client.get(URL + "/overview").json()
    assert result["portfolio"]["id"] == PORTFOLIO_ID
    assert result["latest_signal"] is None
    assert result["performance"]["total_equity"] == 1_000_000
    assert result["feishu"] == {"bound": True, "group_name": "投资建议", "error": None}
    for value in ("14:59", "23:31", "15:99", "9:00"):
        assert app.client.patch(URL + "/portfolio", json={"push_time": value}).status_code == 422
    changed = app.client.patch(URL + "/portfolio", json=dict(
        name="实盘跟踪", initial_cash=10_000, auto_push_enabled=False, push_time="23:30")).json()
    assert changed["name"] == "实盘跟踪"
    assert changed["auto_push_enabled"] is False
    assert app.scheduler.tick(NOW) == "自动推送已关闭"
    assert app.client.get(URL + "/overview?portfolio_id=missing").status_code == 404


def report(kind):
    return dict(kind=kind, market_regime=None if kind == "warning" else "warm", title="盘后建议",
                run_id=None, body=f"建议正文 · {kind}", items=[] if kind == "warning" else [
                    dict(symbol="000807.SZ", name="云铝股份", action="HOLD",
                         suggested_shares=100, reference_price=10, reason="保留")])


def test_warning_recovery_and_duplicate_claim(app, monkeypatch):
    run = URL + "/signals/run"
    first = app.client.post(run, json={"send_feishu": True}).json()
    assert first["kind"] == "warning"
    assert first["feishu_status"] == "accepted"
    assert "本地尚无白马策略" in first["body"]
    assert "模拟仓" in first["body"]
    duplicate = app.client.post(run, json={"send_feishu": True}).json()
    assert duplicate["id"] == first["id"]
    assert len(app.sends) == 1
    monkeypatch.setattr(app.engine, "_report", lambda *_: report("hold"))
    formal = app.client.post(run, json={"send_feishu": True}).json()
    assert formal["kind"] == "hold"
    assert formal["feishu_status"] == "accepted"
    assert app.sends[-1] == "【数据补齐更新】\n" + formal["body"]
    assert app.client.post(run, json={"send_feishu": True}).json()["id"] == formal["id"]
    assert app.client.post(f"{URL}/signals/{formal['id']}/push").status_code == 409
    assert len(app.sends) == 2
    assert len(app.client.get(URL + "/signals").json()) == 4
    with app.store.connection() as db:
        assert [r[0] for r in db.execute("SELECT status FROM advisory_deliveries ORDER BY seq")] == [
            "sending", "accepted", "sending", "accepted"]


def test_calendar_blocks_manual_push_and_worker(app, monkeypatch):
    signal = app.client.post(URL + "/signals/run", json={}).json()
    actual = calendar.local_time
    for when in (datetime(2026, 12, 30, 6, 59, tzinfo=timezone.utc), datetime(2027, 1, 1, 18)):
        monkeypatch.setattr(calendar, "local_time", lambda value=None: actual(when if value is None else value))
        response = app.client.post(URL + "/signals/run", json={"send_feishu": True})
        assert response.status_code == 409
        assert response.json()["detail"] == calendar.BLOCKED
        assert app.client.post(f"{URL}/signals/{signal['id']}/push").status_code == 409
        app.scheduler.tick(when)
    assert app.scheduler.last_result == "非交易日，跳过"
    assert not app.sends
    assert app.scheduler.tick(datetime(2026, 12, 30, 17, 14)) == "未到盘后推送时间"
    with pytest.raises(ValueError, match="当日"):
        app.engine.push(signal["id"], now=datetime(2026, 12, 31, 18))


def test_retry_and_ambiguous_receipt(app, monkeypatch):
    monkeypatch.setattr(app.engine, "_report", lambda *_: report("plan"))
    signal = app.engine.run()
    push = f"{URL}/signals/{signal['id']}/push"
    monkeypatch.setattr(feishu, "post", lambda *args: ("rejected", 19001))
    assert app.client.post(push).json()["feishu_code"] == 19001
    monkeypatch.setattr(feishu, "post", lambda *args: ("unreachable", None))
    assert app.client.post(push).json()["feishu_status"] == "unreachable"
    monkeypatch.setattr(feishu, "post", lambda *args: ("unknown", None))
    assert app.client.post(push).json()["feishu_status"] == "unknown"
    assert app.client.post(push).status_code == 409
    with app.store.connection() as db:
        assert db.execute("SELECT COUNT(*) FROM advisory_deliveries").fetchone()[0] == 6


def test_concurrent_delivery_requests_claim_only_once(app, monkeypatch):
    monkeypatch.setattr(app.engine, "_report", lambda *_: report("plan"))
    first, second = app.engine.run(), app.engine.run()

    def push(signal):
        return app.client.post(f"{URL}/signals/{signal['id']}/push").status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(push, [first, second]))
    assert results == [200, 409]
    assert len(app.sends) == 1


def test_scheduler_rechecks_after_warning(app, monkeypatch):
    assert app.scheduler.tick(NOW) == "warning · accepted"
    app.scheduler.tick(NOW)
    assert len(app.sends) == 1
    monkeypatch.setattr(app.engine, "_report", lambda *_: report("plan"))
    assert app.scheduler.tick(NOW) == "plan · accepted"
    assert app.scheduler.tick(NOW) == "当日正式建议已推送"
    assert len(app.sends) == 2


def test_execution_edit_delete_and_signal_comparison(app, monkeypatch):
    monkeypatch.setattr(app.engine, "_report", lambda *_: report("hold"))
    signal = app.engine.run()
    link = signal["id"]
    url = URL + "/executions"
    buy = dict(executed_at="2026-12-28 09:35", side="BUY", symbol="000807.SZ", shares=100,
               price=10.5, name="云铝股份", signal_id=link)
    response = app.client.post(url, json=buy)
    assert response.status_code == 200
    record = response.json()["execution"]
    result = response.json()["performance"]
    assert record["fee"] == 5
    assert record["executed_at"] == "2026-12-28T09:35:00+08:00"
    assert record["price_difference_pct"] == 5
    assert result["holdings"][0]["avg_cost"] == 10.55
    assert result["price_source"] == "cost_fallback"
    detail = f"{url}/{record['id']}"
    edited = app.client.put(detail, json={"portfolio_id": PORTFOLIO_ID, "price": 9.5, "fee": 0}).json()
    assert edited["execution"]["edit_count"] == 1
    assert edited["execution"]["price_difference_pct"] == -5
    assert app.client.get(URL + "/signals").json()[0]["linked_execution_count"] == 1
    assert app.client.delete(detail).json()["deleted"]
    assert app.client.get(url).json() == []
    assert app.client.get(URL + "/signals").json()[0]["linked_execution_count"] == 0
    deletion, update = app.client.get(detail + "/history").json()
    assert (deletion["action"], deletion["before"]["price"], deletion["after"]) == ("DELETE", 9.5, None)
    assert (update["action"], update["before"]["price"], update["after"]["price"]) == ("UPDATE", 10.5, 9.5)
    assert app.client.get(url + "/missing/history").status_code == 404


def test_real_portfolio_marks_cash_movements_and_partial_sells(app, monkeypatch):
    app.client.patch(URL + "/portfolio", json={"initial_cash": 10000})
    monkeypatch.setattr(engine, "reference_closes", lambda _: {"2026-12-28": 11, "2026-12-29": 10, "2026-12-30": 12})
    url = URL + "/executions"

    def add(**fields):
        response = app.client.post(url, json=fields)
        assert response.status_code == 200, response.text
        return response.json()

    first = add(executed_at="2026-12-28 09:35", side="BUY", symbol="000807.SZ", shares=100, price=10, fee=5)
    add(executed_at="2026-12-29 09:30", side="CASH_IN", amount=500)
    add(executed_at="2026-12-29 09:35", side="BUY", symbol="000807.SZ", shares=100, price=12, fee=5)
    sale = add(executed_at="2026-12-30 09:35", side="SELL", symbol="000807.SZ", shares=50, price=13,
               execution_status="PARTIAL")
    add(executed_at="2026-12-30 10:00", side="DIVIDEND", amount=20, symbol="000807.SZ")
    add(executed_at="2026-12-30 11:00", side="SELL", symbol="000807.SZ", execution_status="SKIPPED")
    result = add(executed_at="2026-12-30 12:00", side="CASH_OUT", amount=200)["performance"]
    assert result["net_cash_flow"] == 300
    assert result["invested_capital"] == 10300
    assert sale["execution"]["fee"] == 5.33
    assert result["cash"] == pytest.approx(8754.67)
    assert result["total_equity"] == pytest.approx(10554.67)
    assert result["holdings"][0]["shares"] == 150
    assert result["holdings"][0]["avg_cost"] == 11.05
    assert result["unrealized_pnl"] == pytest.approx(142.50)
    assert result["realized_pnl"] == pytest.approx(112.17)
    assert result["win_rate_pct"] == 100
    assert result["trade_count"] == 3
    assert result["closed_trade_count"] == 1
    assert result["price_source"] == "qmt_local"
    assert result["max_drawdown_pct"] > 0
    assert [row["date"] for row in result["equity_curve"]] == ["2026-12-28", "2026-12-29", "2026-12-30"]
    edit = app.client.put(url + "/" + first["execution"]["id"], json={"executed_at": "2026-12-31 11:00"})
    assert edit.status_code == 422
    short = app.client.post(url, json=dict(executed_at="2026-12-28 10:00", side="SELL",
                                         symbol="000807.SZ", shares=101, price=13))
    assert short.status_code == 409
    assert len(app.client.get(url).json()) == 7


def test_invalid_execution_inputs(app):
    url = URL + "/executions"
    assert app.client.post(url, json=dict(executed_at="2026-12-30", side="DIVIDEND", amount=5)).status_code == 422
    assert app.client.post(url, json=dict(executed_at="2026-12-30 10:00", side="CASH_IN", amount=-1)).status_code == 422
    trade = dict(executed_at="2026-12-30 10:00", side="BUY", symbol="000807.SZ", price=1, shares=10)
    assert app.client.post(url, json=trade | {"shares": 1.5}).status_code == 422
    assert app.client.post(url, json=trade | {"symbol": "invalid"}).status_code == 422
    assert app.client.post(url, json=trade | {"signal_id": "missing"}).status_code == 422


def test_import_legacy_receipt_once(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    path = tmp_path / "QuantRadar2" / "after-close" / "paper.sqlite"
    path.parent.mkdir(parents=True)
    old_body = "历史收盘提醒"
    digest = sha256(old_body.encode()).hexdigest()
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE notifications (day, kind, digest, run_id, status, code, updated)")
        db.execute("CREATE TABLE reports (day, digest, body)")
        db.execute("INSERT INTO notifications VALUES (?,?,?,?,?,?,?)",
                   ("2026-12-30", "warning", digest, "", "accepted", 0, NOW.isoformat()))
        db.execute("INSERT INTO reports VALUES (?,?,?)", ("2026-12-30", digest, old_body))
    original = path.read_bytes()
    target = tmp_path / "new.sqlite3"
    first = AdvisoryStore(target).signals(PORTFOLIO_ID)
    assert len(first) == 1 and first[0]["body"] == old_body and first[0]["feishu_status"] == "accepted"
    assert AdvisoryStore(target).signals(PORTFOLIO_ID) == first
    assert path.read_bytes() == original


def test_feishu_receipt_and_binding_are_sanitized(tmp_path, monkeypatch):
    secret = "private-signature"
    from uuid import UUID
    url = f"https://open.feishu.cn/open-apis/bot/v2/hook/{UUID(int=0)}"
    path = tmp_path / "binding"
    path.write_bytes(b"sealed")
    monkeypatch.setattr(feishu, "legacy_path", lambda name: path)
    monkeypatch.setattr(feishu, "unprotect", lambda data: json.dumps(["投资建议", url, secret]).encode())
    assert feishu.load_binding().url == url
    assert url not in repr(feishu.load_binding())
    assert url not in json.dumps(feishu.binding_status())
    assert json.loads(feishu.payload("preview", secret, 123))["timestamp"] == "123"
    assert feishu.read_receipt(200, b'{"code":0,"StatusCode":0}') == ("accepted", 0)
    assert feishu.read_receipt(200, b'{"code":0,"StatusCode":3}') == ("unknown", None)
    assert feishu.read_receipt(400, b'{"code":19001}') == ("rejected", 19001)
    assert feishu.read_receipt(500, b'{"code":0}') == ("unknown", None)


def test_financial_gate_requires_all_242_and_publication_alignment():
    pool = [f"60{i:04d}.XSHG" for i in range(242)]
    values = [20260930, 20261030, 0.5, 8, 5, 10, 100, 300]
    provider = SimpleNamespace(
        dataset={"features": list(engine.FIELDS), "financial_calendar": ["2026-12-30"]},
        symbol_index={symbol: i for i, symbol in enumerate(pool)},
        financial={(i, 0): list(values) for i in range(len(pool))},
    )
    facts = engine.checked_facts(provider, pool, "2026-12-30")
    assert engine.shortlist(facts, "cold") == pool[:6]
    assert engine.shortlist(facts, "hot") == []
    provider.financial[241, 0][1] = 20261231
    with pytest.raises(engine.DataGap, match="241/242"):
        engine.checked_facts(provider, pool, "2026-12-30")


@pytest.mark.parametrize(("day", "kind"), [("2026-12-30", "hold"), ("2026-12-31", "plan")])
def test_verified_run_renders_typed_items(app, monkeypatch, tmp_path, day, kind):
    import pandas as pd
    from quantradar2 import dynamic_prepared

    run_id = "a" * 32
    runtime = Runtime(tmp_path, tmp_path / "data-service.env")
    path = runtime.run_dir(run_id)
    (path / "prepared").mkdir(parents=True)
    archive = {}
    for name in ("prepared/dynamic-manifest.json", "prepared/task-identity.json"):
        (path / name).write_bytes(b"{}")
        archive[name] = sha256(b"{}").hexdigest()
    held = ["600499.XSHG", "600498.XSHG"]
    members = [f"60{i:04d}.XSHG" for i in range(242)] + [f"30{i:04d}.XSHE" for i in range(58)]
    by_symbol = {symbol: i for i, symbol in enumerate(members[:242])}
    lookback = pd.date_range(end=day, periods=220)
    table = pd.DataFrame({"close": 10.0, "volume": 100, "paused": False}, index=lookback)
    data = {"run_end": day, "calendar": lookback.strftime("%Y-%m-%d").tolist(), "errors": [], "missing": [],
            "financial_calendar": [day], "features": list(engine.FIELDS)}
    provider = SimpleNamespace(dataset=data, symbol_index=by_symbol,
        financial={(i, 0): [20260930, 20261030, 0.5, 8, 5, 10, 100, 300] for i in range(242)},
        get_index_stocks=lambda *_: members, _frame=lambda _: table,
        st=SimpleNamespace(is_st=lambda *_: False), get_security_info=lambda symbol, _: {"display_name": symbol},
        get_price=lambda symbol, **_: pd.DataFrame({"high_limit": [10.0 if symbol == held[1] else 11.0]}))
    monkeypatch.setattr(dynamic_prepared, "DynamicProvider", lambda _: provider)
    source = b"# pinned strategy"
    monkeypatch.setattr(engine, "SOURCE_SHA", sha256(source).hexdigest())
    audit = dict(date="2026-12-01", pb_mode="cold_buffer", strict_five=False, temperature="cold",
                 pool=242, complete=242)
    artifacts = {
        "strategy.py": source,
        "request.json": json.dumps(engine.RUN_INPUTS | {"reference_date": day, "end_date": day,
            "data_check": {"checked_at": day + "T17:15:00+08:00"}}).encode(),
        "prepared_archive.json": json.dumps(archive).encode(),
        "effective_config.json": b'{"engine_policy":{"strict_data":true}}',
        "selection_audit.json": json.dumps([audit]).encode(),
        "daily_positions.csv": ("date,code,amount,price,value\n" + "\n".join(
            f"{stamp},{symbol},100,10,1000" for stamp in (engine.BASE_DATE, day) for symbol in held)).encode(),
        "daily_records.csv": ("date,cash,positions_value,total_value\n" + "\n".join(
            f"{stamp},1000,2000,3000" for stamp in (engine.BASE_DATE, day))).encode(),
    }

    def write_run(run, names):
        run.mkdir(parents=True, exist_ok=True)
        entries = []
        for name in names:
            raw = artifacts[name]
            (run / name).write_bytes(raw)
            entries.append({"name": name, "sha256": sha256(raw).hexdigest()})
        (run / "completion.json").write_text(json.dumps({"status": "SUCCEEDED", "artifacts": entries}), encoding="utf-8")

    write_run(path, artifacts)
    write_run(runtime.run_dir(engine.BASELINE_ID), ("selection_audit.json", "daily_positions.csv", "daily_records.csv"))
    result = engine.calculate(runtime, run_id, day, "盘后建议")
    assert result["kind"] == kind
    assert result["market_regime"] == "cold"
    assert all(item["reference_price"] == 10 and item["symbol"].endswith(".SH") for item in result["items"])
    if kind == "hold":
        assert [item["action"] for item in result["items"]] == ["HOLD", "HOLD"]
    else:
        assert {item["action"] for item in result["items"]} == {"SELL", "PROTECTED", "WATCH"}
    paper = result["workpaper"]
    assert paper["complete_for_delivery"] and len(paper["rows"]) == 300
    assert len(paper["closes"]) == 220
    assert [r["day"] for r in paper["closes"]] == data["calendar"]
    assert len(paper["holdings"]) == 2 and not any(r["held_shares"] for r in paper["rows"])
    assert paper["counts"]["base"] == paper["counts"]["ranked"] == 242
    assert [r["rank"] for r in paper["rows"] if r["rank"]] == list(range(1, 243))
    assert result["diagnostics"]["qualified_count"] == 242
    assert len(result["diagnostics"]["ranking"]) == 242
    assert result["diagnostics"]["index"]["position_pct"] == 50
    assert not result["diagnostics"]["partial"]
    assert result["diagnostics"]["next_rebalance_date"] == "2027-01-04"
    # Store a complete local comparison day with a different leader. An unsent
    # observation is not a delivered simulation checkpoint.
    from copy import deepcopy
    prior = deepcopy(paper)
    yesterday = data["calendar"][-2]
    prior.update(trade_date=yesterday, next_session=day, run_id="b" * 32,
                 closes=[dict(day=str(d.date()), close=10) for d in pd.date_range(end=yesterday, periods=220)])
    trace = {r["symbol"]: r for r in prior["rows"]}
    trace["600001.SH"]["facts"]["pb_mrq"] = 0.4
    engine.rankings({k: r["facts"] for k, r in trace.items() if r["base"]}, "cold", trace)
    assert trace["600001.SH"]["rank"] == 1
    app.store.add_signal(app.store.portfolio(), yesterday, yesterday + "T18:00:00+08:00",
                         report("hold") | dict(workpaper=prior, run_id=prior["run_id"]))
    provider.financial[(0, 0)][1] = 20270101
    with pytest.raises(engine.FinancialGap) as info:
        engine.calculate(runtime, run_id, day, "盘后建议")
    partial = info.value.diagnostics
    assert partial["partial"] and partial["complete_count"] == 241
    assert len(partial["ranking"]) == 241 and len(partial["holdings"]) == 2
    assert partial["missing"][0]["symbol"] == "600000.SH"
    assert partial["ranking"][0]["symbol"] == "600001.SH"
    simulated_run = dict(id=run_id, revision_id=engine.REVISION_ID, status="SUCCEEDED",
                         request=json.loads(artifacts["request.json"]))
    monkeypatch.setattr(app.engine, "_runs", lambda _: (None, [simulated_run]))
    stamp = datetime.fromisoformat(day + "T18:00:00+08:00")
    warning = app.engine.run(send_feishu=True, now=stamp)
    assert warning["kind"] == "warning" and not warning["items"]
    assert warning["diagnostics"]["partial"] and warning["market_regime"] == "cold"
    assert "workpaper" not in warning
    saved = app.store.workpaper(warning["id"], PORTFOLIO_ID)
    def first_main(paper):
        return next(r for r in paper["rows"] if r["symbol"] == "600000.SH")

    assert saved["counts"]["missing"] == 1 and first_main(saved)["score"] is None
    assert not saved["complete_for_delivery"] and first_main(saved)["reasons"] == ["公告日晚于计算日"]
    assert "241/242" in app.sends[0] and "600001" not in app.sends[0] and "评分前五" not in app.sends[0]
    assert "排名变化原因" not in app.sends[0] and "第 1 名" not in app.sends[0]
    assert warning["diagnostics"]["rank_changes"]["partial"]
    provider.financial[(0, 0)][1] = 20261030
    accepted = app.engine.run(send_feishu=True, now=stamp)
    assert accepted["kind"] == kind and accepted["feishu_status"] == "accepted"
    assert accepted["workpaper_digest"] != warning["workpaper_digest"]
    assert app.store.workpaper(warning["id"], PORTFOLIO_ID) == saved
    assert first_main(app.store.workpaper(accepted["id"], PORTFOLIO_ID))["rank"] == 1
    assert "数据补齐更新" in app.sends[-1] and "评分前五" in app.sends[-1]
    assert "排名变化原因" in app.sends[-1] and yesterday in app.sends[-1]
    assert "第 2 名→第 1 名" in app.sends[-1] and "PB 0.40→0.50" in app.sends[-1]
    preview = app.client.get(f"{URL}/signals/{accepted['id']}/card").json()
    assert preview == feishu.validate_card(app.sends[-1], accepted).preview
    assert [g["label"] for g in preview["groups"]].count("排名变化原因") == 1
    app.engine.run(send_feishu=True, now=stamp)
    assert len(app.sends) == 2
    if kind == "plan":
        assert len(paper["high_limits"]) == 2
        original = provider.get_price
        provider.get_price = lambda *_args, **_kwargs: pd.DataFrame({"high_limit": [float("nan")]})
        with pytest.raises(engine.DataGap, match="涨停保护") as limit_error:
            engine.calculate(runtime, run_id, day, "盘后建议")
        assert limit_error.value.workpaper["counts"]["ranked"] == 242
        assert not limit_error.value.workpaper["complete_for_delivery"]
        provider.get_price = original
    data["missing"] = [dict(symbol=members[0], kind="daily")]
    with pytest.raises(engine.DataGap) as bad:
        engine.calculate(runtime, run_id, day, "盘后建议")
    assert first_main(bad.value.workpaper)["status"] == "unknown" and bad.value.diagnostics["partial"]
    provider.financial[(1, 0)][1] = 20270101
    with pytest.raises(engine.DataGap, match="有效当日日线") as mixed:
        engine.calculate(runtime, run_id, day, "盘后建议")
    assert "财务及估值" in str(mixed.value) and not isinstance(mixed.value, engine.FinancialGap)
    provider.financial[(1, 0)][1] = 20261030
    data["missing"] = []
    paused = table.copy()
    paused.loc[paused.index[-1], ["volume", "paused"]] = [0, True]
    provider._frame = lambda symbol: paused if symbol == members[0] else table
    with pytest.raises(engine.DataGap, match="有效当日日线") as stale:
        engine.calculate(runtime, run_id, day, "盘后建议")
    assert first_main(stale.value.workpaper)["status"] == "unknown"
    monkeypatch.setattr(engine.workpaper, "zero_volume_bar", lambda *_: True)
    resumed = engine.calculate(runtime, run_id, day, "盘后建议")
    assert resumed["workpaper"]["exclusions"]["paused"] == 1
    assert resumed["diagnostics"]["pool_count"] == 241
    provider._frame = lambda symbol: paused if symbol in held else table
    with pytest.raises(engine.DataGap, match="模拟持仓") as blocked:
        engine.calculate(runtime, run_id, day, "盘后建议")
    assert not blocked.value.workpaper["complete_for_delivery"]
    provider._frame = lambda symbol: table.iloc[:-1] if symbol == engine.INDEX else table
    with pytest.raises(engine.DataGap, match="指数当日收盘"):
        engine.calculate(runtime, run_id, day, "盘后建议")
    (path / "daily_records.csv").write_bytes(b"tampered")
    with pytest.raises(engine.DataGap, match="文件校验失败"):
        engine.calculate(runtime, run_id, day, "盘后建议")


def test_auto_checks_reuse_receipts_and_changes_do_not_post_twice(app, monkeypatch):
    monkeypatch.setattr(app.engine, "_report", lambda *_: report("warning"))
    app.scheduler.tick(NOW)
    app.scheduler.tick(NOW)
    rows = app.store.signals(PORTFOLIO_ID)
    assert len(rows) == 1 and rows[0]["feishu_status"] == "accepted"
    monkeypatch.setattr(app.engine, "_report", lambda *_: report("warning") | {"body": "第二个数据缺口"})
    assert "最新核验结果仅更新到工作台" in app.scheduler.tick(NOW)
    rows = app.store.signals(PORTFOLIO_ID)
    assert len(rows) == 2 and rows[0]["body"] == "第二个数据缺口"
    assert rows[0]["feishu_status"] == "suppressed" and rows[0]["feishu_sent_at"] is None
    assert rows[1]["feishu_status"] == "accepted"
    assert len(app.sends) == 1
    assert app.client.post(f"{URL}/signals/{rows[0]['id']}/push").status_code == 409
    monkeypatch.setattr(app.engine, "_report", lambda *_: report("plan"))
    assert app.scheduler.tick(NOW) == "plan · accepted"
    assert len(app.sends) == 2 and app.sends[-1].startswith("【数据补齐更新】")
    monkeypatch.setattr(app.engine, "_report", lambda *_: report("hold"))
    app.engine.run(send_feishu=True)
    assert len(app.sends) == 2


def test_pending_backtest_cannot_be_pushed_manually_or_by_scheduler(app, monkeypatch):
    monkeypatch.setattr(app.engine, "_report", lambda *_: report("warning") | {"body": engine.PENDING})
    assert app.scheduler.tick(NOW) == "warning · pending_run"
    assert app.store.signals(PORTFOLIO_ID) == []
    pending = app.engine.run(send_feishu=True)
    assert pending["pending_run"]
    assert app.client.post(f"{URL}/signals/{pending['id']}/push").status_code == 409
    assert not app.sends


def test_previous_delivered_close_survives_many_unsent_previews(app):
    pf = app.store.portfolio()
    previous = app.store.add_signal(pf, "2026-12-29", "2026-12-29T17:15:00+08:00",
                                    report("plan") | {"run_id": "previous"})
    with app.store.connection(write=True) as db:
        db.execute("""INSERT INTO advisory_deliveries(attempt_id,signal_id,status,recorded_at,code)
                      VALUES ('old',?,'accepted',?,0)""", (previous["id"], previous["generated_at"]))
        for i in range(205):
            app.store._insert_signal(db, previous | {"id": str(i), "kind": "warning"})
    assert app.store.previous_close(PORTFOLIO_ID, "2026-12-28", "2026-12-30") == ("2026-12-29", "previous")
    assert app.store.previous_close(PORTFOLIO_ID, "2026-12-29", "2026-12-30") is None


def test_missing_filing_is_retried_when_the_source_changes(tmp_path, monkeypatch):
    from quantradar2 import data_health
    monkeypatch.setattr(data_health, "qmt_roots", lambda: [tmp_path])
    folder = tmp_path / "Finance" / "SZ" / "86400"
    folder.mkdir(parents=True)
    files = {str(folder / f"001248_{table}.DAT"): None for table in (7001, 7002, 7003, 7004, 7008)}
    gap = engine.FinancialGap({"source_spec": {"files": files}}, ["001248.XSHE"], 242)
    assert "241/242" in str(gap) and "001248" in str(gap)
    assert not gap.inputs_changed()
    (folder / "001248_7002.DAT").write_bytes(b"updated")
    assert gap.inputs_changed()


def test_close_read_uses_data_only_batches_and_rejects_outdated_day(app, monkeypatch):
    from unittest.mock import Mock
    from quantradar2 import data_service
    import pandas as pd
    p = Mock()
    monkeypatch.setattr(data_service, "connect", lambda runtime: p)
    day = "2026-12-30"
    p._connection.request.return_value = {"features": ["data", "other"], "backend_type": "big_qmt"}
    with pytest.raises(engine.DataGap, match="只读"):
        engine.read_close_quotes(app.engine.runtime, day)
    p.get_price.assert_not_called()
    p._connection.close.assert_called_once()
    p._connection.request.return_value = {"features": ["data"], "backend_type": "big_qmt"}
    p.get_trade_days.return_value = [day]
    p.get_index_stocks.return_value = [f"60{i:04d}.XSHG" for i in range(300)]
    p.get_price.side_effect = lambda batch, **kw: pd.DataFrame({"code": batch, "time": day})
    engine.read_close_quotes(app.engine.runtime, day)
    assert len(p.get_price.call_args_list) == 8
    assert all(len(c.args[0]) <= 40 and c.kwargs["fq"] == "none" for c in p.get_price.call_args_list)
    p.get_price.side_effect = lambda batch, **kw: pd.DataFrame({"code": batch, "time": "2026-12-29"})
    with pytest.raises(engine.DataGap, match="日线"):
        engine.read_close_quotes(app.engine.runtime, day)
    assert p._connection.close.call_count == 3
    target = "600001.XSHG"
    p.get_price.side_effect = lambda batch, **kw: pd.DataFrame({"code": [s for s in batch if s != target], "time": day})
    monkeypatch.setattr(engine.workpaper, "zero_volume_bar", lambda *_: False)
    with pytest.raises(engine.DataGap, match="日线"):
        engine.read_close_quotes(app.engine.runtime, day)
    monkeypatch.setattr(engine.workpaper, "zero_volume_bar", lambda s, d: s == target and d == day)
    engine.read_close_quotes(app.engine.runtime, day)
