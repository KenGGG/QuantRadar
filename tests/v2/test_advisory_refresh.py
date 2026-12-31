"""Data service tests are offline. The delivery test double only records prepared cards."""
from datetime import datetime
from hashlib import sha256
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pandas as pd
import pytest

from quantradar2 import auto_plan, data_service, research_check
from quantradar2.advisory import PORTFOLIO_ID, REVISION_ID, STRATEGY_ID, engine, feishu, filing_gaps
from quantradar2.advisory import calendar_rules as calendar
from quantradar2.advisory.scheduler import AdvisoryScheduler
from quantradar2.advisory.store import AdvisoryStore
from quantradar2.runtime import Runtime

DAY = "2026-12-31"
NOW = datetime.fromisoformat(DAY + "T17:16:00+08:00")


def gateway_error(code):
    exc = RuntimeError("raw untrusted response: password=DUMMY, https://invalid.example")
    exc.code = code
    return exc


def run_record(status="SUCCEEDED"):
    request = engine.RUN_INPUTS | dict(end_date=DAY, data_check={"checked_at": NOW.isoformat()})
    return dict(revision_id=REVISION_ID, request=request, id="run1", status=status,
                created_at=DAY + "T15:01:00+08:00", finished_at=DAY + "T16:01:00+08:00")


@pytest.fixture
def tick(tmp_path, monkeypatch):
    runtime = Runtime(tmp_path, tmp_path / "fake.env")
    runtime.data_config.touch()
    store = AdvisoryStore(tmp_path, import_legacy=False)
    scheduler = AdvisoryScheduler(store, runtime)
    monkeypatch.setattr(calendar, "index_days", lambda: frozenset())
    monkeypatch.setattr(engine, "SOURCE_SHA", sha256(b"# pinned").hexdigest())
    monkeypatch.setattr(auto_plan, "resolve_requirements", lambda *_: ({}, "test"))
    monkeypatch.setattr(research_check, "assess", lambda *_: {"status": "limited", "checked_at": NOW.isoformat()})
    fake = Mock()
    fake.revision.return_value = {"strategy_id": STRATEGY_ID, "source": "# pinned"}
    fake.strategy.return_value = {"name": "白马冷热切换"}
    fake.revision_runs.return_value = []
    fake.create_run.return_value = {"id": "run1"}
    scheduler.engine.research_store = fake
    client = Mock()
    client._connection.request.return_value = {"features": ["data"], "backend_type": "big_qmt"}
    client.get_trade_days.return_value = [DAY]
    client.get_index_stocks.return_value = [f"60{i:04}.XSHG" for i in range(300)]
    client.get_price.side_effect = lambda batch, **kw: pd.DataFrame({"code": batch, "time": DAY})
    connector = Mock(return_value=client)
    monkeypatch.setattr(data_service, "connect", connector)
    monkeypatch.setattr(feishu, "load_binding", lambda: object())
    post = Mock(return_value=("accepted", 0))
    monkeypatch.setattr(feishu, "post", post)
    return SimpleNamespace(scheduler=scheduler, run=scheduler.tick, store=store, engine=scheduler.engine,
                           post=post, client=client, research=fake, connector=connector)


def test_calendar_timeout_then_recovery_keeps_the_real_warning_slot(tick, monkeypatch):
    # Regression for the 17:16 BIG_QMT_GATEWAY_TIMEOUT. Next minute succeeded.
    tick.client.get_trade_days.side_effect = [gateway_error("BIG_QMT_GATEWAY_TIMEOUT"), [DAY]]
    assert "交易日历查询超时" in tick.run(NOW)
    assert tick.store.signals(PORTFOLIO_ID) == []
    tick.post.assert_not_called()
    tick.client.get_price.assert_not_called()
    assert tick.run(NOW) == "warning · pending_run"
    assert tick.connector.call_count == tick.client._connection.close.call_count == 2
    tick.research.create_run.assert_called_once()
    assert not tick.store.signals(PORTFOLIO_ID)
    tick.research.revision_runs.return_value = [run_record()]
    def real_gap(*_, **kw):
        raise engine.FinancialGap({}, ["001248.XSHE"], 242)
    monkeypatch.setattr(engine, "calculate", real_gap)
    assert tick.run(NOW) == "warning · accepted"
    tick.run(NOW)
    assert tick.post.call_count == 1
    first = tick.post.call_args.args[1].text
    assert "241/242" in first and "001248" in first and "超时" not in first and "排名变化原因" not in first
    monkeypatch.setattr(engine, "calculate", lambda *_, **kw: dict(
        kind="hold", title="白马", body="白马 · 模拟仓 · 日期\n评分前五 · 示例", items=[], run_id="run1"))
    assert tick.run(NOW) == "hold · accepted"
    tick.run(NOW)
    assert tick.post.call_count == 2 and "数据补齐更新" in tick.post.call_args.args[1].text


@pytest.mark.parametrize(("exc", "message"), [
    (TimeoutError("DUMMY token"), "交易日历查询超时"),
    (gateway_error("REQUEST_TIMEOUT"), "交易日历查询超时"),
    (gateway_error("BIG_QMT_GATEWAY_UNAVAILABLE"), "服务暂不可用"),
    (ConnectionResetError(), "服务暂不可用"),
])
def test_outage_waits_two_ticks_and_then_sends_once_without_raw_errors(tick, exc, message):
    tick.client.get_trade_days.side_effect = exc
    for _ in range(2):
        assert "下一轮自动重试" in tick.run(NOW)
        tick.post.assert_not_called()
    for _ in range(3):
        tick.run(NOW)
    tick.post.assert_called_once()
    text = tick.post.call_args.args[1].text
    assert "连续 3 次" in text and message in text
    assert all(s not in text for s in ("DUMMY", "invalid.example", "文件缺失", "排名变化原因"))
    assert len(tick.store.signals(PORTFOLIO_ID)) == 1
    tick.research.create_run.assert_not_called()
    assert tick.connector.call_count == 3
    tick.client.get_trade_days.side_effect = None
    tick.client.get_index_stocks.side_effect = TimeoutError("other stage")
    assert "再核验" in tick.run(NOW + engine.FEED_COOLDOWN)
    assert tick.connector.call_count == 4 and len(tick.store.signals(PORTFOLIO_ID)) == 1
    tick.client.get_index_stocks.side_effect = None
    assert tick.run(NOW + 2 * engine.FEED_COOLDOWN) == "warning · pending_run"
    tick.research.create_run.assert_called_once()


def test_invalid_calendar_and_validation_errors_warn_immediately(tick):
    tick.client.get_trade_days.return_value = ["2026-12-30"]
    assert tick.run(NOW) == "warning · accepted"
    assert "行情日历未覆盖当日" in tick.post.call_args.args[1].text
    tick.client.get_trade_days.side_effect = gateway_error("BAD_REQUEST")
    signal = tick.engine.run(refresh_data=True, now=NOW)
    assert "交易日历查询失败" in signal["body"] and "DUMMY" not in signal["body"]
    tick.research.create_run.assert_not_called()


def test_post_commit_error_does_not_replay_a_submission_within_a_tick(tick):
    tick.research.create_run.side_effect = TimeoutError("DUMMY")
    assert tick.run(NOW) == "warning · accepted"
    tick.research.create_run.assert_called_once()
    first = tick.post.call_args.args[1].text
    assert "任务提交失败" in first and "DUMMY" not in first
    tick.research.revision_runs.return_value = [run_record("RUNNING")]
    assert tick.run(NOW) == "warning · pending_run"
    tick.research.create_run.assert_called_once()


def test_held_outside_index_is_read_even_when_index_is_already_current(tick, monkeypatch):
    prior = dict(strategy_sha256=engine.SOURCE_SHA, holdings=[dict(symbol="601117.SH")],
                 trade_date="2026-12-30", rows=[])
    monkeypatch.setattr(tick.store, "latest_observation", lambda *_: prior)
    tick.engine._warm_quotes(DAY, True)
    symbols = [s for request in tick.client.get_price.call_args_list for s in request.args[0]]
    assert "601117.XSHG" in symbols and len(symbols) == len(set(symbols)) == 303
    monkeypatch.setattr(calendar, "index_days", lambda: {DAY})
    monkeypatch.setattr(engine, "_has_bar", lambda s, _: s == engine.INDEX)
    tick.client.get_price.reset_mock()
    tick.engine._warm_quotes(DAY, True)
    assert tick.client.get_price.call_args.args == (["601117.XSHG"],)
    monkeypatch.setattr(engine, "_has_bar", lambda *_: True)
    tick.engine._warm_quotes(DAY, True)
    assert tick.client.get_price.call_count == 1


def test_half_read_does_not_trust_new_index_file(tick, monkeypatch):
    normal = tick.client.get_price.side_effect
    def partial(batch, **kwargs):
        if tick.client.get_price.call_count == 2:
            raise TimeoutError("DUMMY")
        return normal(batch)
    tick.client.get_price.side_effect = partial
    assert "日线查询（第 2 批）超时" in tick.run(NOW)
    monkeypatch.setattr(calendar, "index_days", lambda: {DAY})
    monkeypatch.setattr(engine, "_has_bar", lambda *_: True)
    assert tick.run(NOW) == "warning · pending_run"
    assert tick.client.get_index_stocks.call_count == 2
    assert tick.client.get_price.call_count == 10
    tick.research.create_run.assert_called_once()


def test_wire_error_and_disconnect_with_installed_bullet_trade(tick):
    import asyncio
    from bullet_trade.remote.connection import RemoteQmtConnection
    from bullet_trade.server.protocol import encode_message

    async def errors():
        # Exercise the installed decoder with an in-memory stream. start() is never called.
        client = RemoteQmtConnection("127.0.0.1", 1, "disabled")
        client._reader = asyncio.StreamReader()
        timeout, disconnect = [asyncio.get_running_loop().create_future() for _ in range(2)]
        client._pending.update(calendar=timeout, second=disconnect)
        client._reader.feed_data(encode_message(dict(
            type="error", id="calendar", code="BIG_QMT_GATEWAY_TIMEOUT", message="big QMT gateway 请求超时（>10.0s）")))
        client._reader.feed_eof()
        await client._reader_loop()
        return timeout.exception(), disconnect.exception()

    first, second = asyncio.run(errors())
    tick.client.get_trade_days.side_effect = [first, second, [DAY]]
    assert "查询超时" in tick.run(NOW)
    assert "服务暂不可用" in tick.run(NOW)
    assert tick.run(NOW) == "warning · pending_run"
    tick.post.assert_not_called()


def test_empty_off_index_batch_requires_raw_suspension_bar(tick, monkeypatch):
    from bullet_trade.data.providers.remote_qmt import _dataframe_from_payload
    symbol = "601117.XSHG"
    tick.client.get_price.side_effect = None
    tick.client.get_price.return_value = _dataframe_from_payload(dict(dtype="dataframe", records=[], columns=[]))
    monkeypatch.setattr(engine.workpaper, "zero_volume_bar", lambda s, d: s == symbol and d == DAY)
    engine.read_close_quotes(tick.engine.runtime, DAY, only={symbol})
    monkeypatch.setattr(engine.workpaper, "zero_volume_bar", lambda *_: False)
    with pytest.raises(engine.DataGap, match="日线未覆盖"):
        engine.read_close_quotes(tick.engine.runtime, DAY, only={symbol})


def test_invalid_middle_batch_cannot_certify_the_rest_of_the_index(tick, monkeypatch):
    normal = tick.client.get_price.side_effect
    def incomplete(batch, **kwargs):
        if tick.client.get_price.call_count == 2:
            return pd.DataFrame({"code": batch, "time": "2026-12-30"})
        return normal(batch)
    tick.client.get_price.side_effect = incomplete
    assert tick.run(NOW) == "warning · accepted"
    monkeypatch.setattr(calendar, "index_days", lambda: {DAY})
    monkeypatch.setattr(engine, "_has_bar", lambda *_: True)
    assert tick.run(NOW) == "warning · pending_run"
    assert tick.client.get_price.call_count == 10
    tick.research.create_run.assert_called_once()


def test_retry_filter_ignores_unrelated_runs_and_respects_cancellation_and_daily_limit(tick):
    wrong = run_record()
    wrong["id"] = "unrelated"
    wrong["request"]["frequency"] = "minute"
    tick.research.revision_runs.return_value = [wrong, run_record("FAILED")]
    tick.engine._retry_stale_run(DAY, NOW.isoformat(), "run1")
    tick.research.create_run.assert_called_once()
    for records in ([run_record("CANCELLED")], [run_record("FAILED")] * engine.MAX_DAILY_RUNS):
        tick.research.revision_runs.return_value = records
        tick.engine._retry_stale_run(DAY, NOW.isoformat(), "run1")
    tick.research.create_run.assert_called_once()
    tick.research.revision_runs.return_value = [run_record()] * engine.MAX_DAILY_RUNS
    tick.engine._retry_stale_run(DAY, NOW.isoformat(), "run1", new_filings=True)
    assert tick.research.create_run.call_count == 2


def test_income_reason_only_from_hash_matched_statements(monkeypatch, tmp_path):
    from quantradar2 import data_health, qmt_quarterly
    monkeypatch.setattr(data_health, "qmt_roots", lambda: [tmp_path])
    monkeypatch.setattr(engine.qmt_files, "read_file", lambda *_: [])
    path = tmp_path / "Finance" / "SZ" / "86400" / "001248_7002.DAT"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"financial fixture")
    data = {"source_hashes": {str(path): sha256(path.read_bytes()).hexdigest()}}
    rows = [("2026-10-30", 7002, "2026-09-30", []), ("2026-08-31", 7002, "2026-06-30", [])]
    monkeypatch.setattr(qmt_quarterly, "records", lambda *_: rows)
    def reasons():
        return filing_gaps.details(data, ["001248.XSHE"], "2026-11-30")
    assert "缺 2025-09-30" in reasons()[0]
    rows[0] = ("2026-12-03", 7002, "2026-09-30", [])
    assert "晚于取数日 2026-11-30" in reasons()[0]
    path.write_bytes(b"changed")
    # Only the symbol-level gap is still supported. No attribution using the newer file.
    assert reasons() == ["001248 · 财报或估值未通过核验"]


def test_monthly_gaps_must_match_archived_query_and_cutoff(tmp_path):
    audit = dict(pool=2, complete=1, asof="2026-11-30")
    path = tmp_path / "financial_queries.json"
    path.write_text(json.dumps([dict(asof=audit["asof"], codes=["A", "B"], rows=2, missing_rows=1)]))
    (tmp_path / "completion.json").write_text(json.dumps(dict(status="SUCCEEDED", artifacts=[
        dict(name=path.name, sha256=sha256(path.read_bytes()).hexdigest())])))
    feed = SimpleNamespace(dataset={"features": engine.FIELDS, "financial_calendar": ["2026-11-30", DAY]},
                           symbol_index={"A": 0, "B": 1},
                           financial={(0, 0): [1.] * 8, (1, 0): [float("nan")] * 8, (1, 1): [1.] * 8})
    assert filing_gaps.rebalance_missing(feed, tmp_path, audit) == ["B"]
    path.write_text("[]")
    assert filing_gaps.rebalance_missing(feed, tmp_path, audit) == []
