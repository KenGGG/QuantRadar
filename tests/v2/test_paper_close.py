from datetime import UTC, date, datetime
from types import SimpleNamespace

import httpx
import pandas as pd
import pytest

from scripts.after_close import live, paper, snapshot, state


def facts():
    return pd.DataFrame(
        [
            {
                "code": f"60000{n}.XSHG",
                "report_period": 20260930,
                "publication_date": 20261028,
                "pb_mrq": 0.5,
                "quarterly_roa": 10 - n,
                "quarterly_roe": 6,
                "quarterly_adjusted_profit": 100,
                "quarterly_operating_inflow": 400,
                "quarterly_profit_growth": 30,
            }
            for n in range(1, 7)
        ]
    )


def report(day, frame=None):
    audit = {"temperature": "cold", "pool": 6, "complete": 6, "date": "2026-12-01"}
    return paper.render(
        day,
        "x",
        {"600009.XSHG": 100},
        audit,
        facts() if frame is None else frame,
        [100, 110] + [105] * 218,
        set(),
    )


def test_china_close_cross_year_and_holiday():
    assert not paper.eligible(datetime(2026, 12, 29, 6, 59, tzinfo=UTC))
    assert paper.eligible(datetime(2026, 12, 29, 7, tzinfo=UTC))
    assert not paper.eligible(datetime(2027, 1, 1, 10, tzinfo=UTC))
    assert paper.next_session(date(2026, 12, 31)) == date(2027, 1, 4)
    assert paper.next_session(date(2027, 2, 4)) == date(2027, 2, 15)
    with pytest.raises(paper.Gap):
        paper.next_session(date(2027, 12, 31))


def test_pinned_monthly_plan_and_no_future_fills():
    r = report("2026-12-29")
    assert r.kind == "hold" and "2026-12-30 非调仓日" in r.text
    assert "600001" not in r.text and "600009.SH 100 股" in r.text
    plan = report("2026-12-31")
    assert plan.kind == "plan" and "2027-01-04" in plan.text
    assert "拟调出  600009.SH 100 股" in plan.text and "待复核调入  600001.SH" in plan.text
    assert "600006" not in plan.text and "今日模拟成交" not in plan.text


@pytest.mark.parametrize(
    "field,value",
    [
        ("quarterly_roa", float("nan")),
        ("pb_mrq", float("inf")),
        ("publication_date", 20270101),
        ("report_period", 20260630),
    ],
)
def test_missing_or_stale_data_suppresses_all_positions(field, value):
    f = facts()
    f[field] = f[field].astype(float)
    f.loc[1, field] = value
    with pytest.raises(paper.Gap) as gap:
        report("2026-12-29", f)
    warning = paper.warning("2026-12-29", str(gap.value))
    assert "数据预警" in warning.text and "60000" not in warning.text and "调入" not in warning.text
    assert "模拟仓" in warning.text


def test_guard_market_before_any_calls():
    p = SimpleNamespace(
        _connection=SimpleNamespace(
            request=lambda *a, **k: {
                "features": ["data", "other"],
                "backend_type": "big_qmt",
            }
        )
    )
    with pytest.raises(paper.Gap, match="只读"):
        live.fetch_market(p, "2026-12-29", {})


def test_even_a_hold_requires_complete_input_columns():
    with pytest.raises(paper.Gap, match="字段缺失"):
        report("2026-12-29", facts().drop(columns="quarterly_profit_growth"))


def test_submit_fresh_run_once_and_validate_returned_session(monkeypatch):
    monkeypatch.setattr(live, "validate_revision", lambda _: None)
    monkeypatch.setattr(live.clock, "sleep", lambda _: None)
    events = []
    ids = []
    statuses = iter(["QUEUED", "RUNNING", "SUCCEEDED", "SUCCEEDED"])
    frozen = datetime(2026, 12, 29, 17, 30, tzinfo=paper.CHINA)
    day = "2026-12-29"

    def handle(req):
        nonlocal frozen
        run_id = "1" * 32
        events.append(req.method)
        if req.method == "POST":
            assert req.url.path == "/api/v2/runs"
            return httpx.Response(202, json={"id": run_id})
        assert req.url.path == f"/api/v2/runs/{run_id}"
        payload = paper.request_for(day)
        revision = payload.pop("revision_id")
        payload["data_check"] = {"checked_at": frozen.isoformat()}
        return httpx.Response(
            200, json={"id": run_id, "request": payload, "revision_id": revision, "status": next(statuses)}
        )

    with httpx.Client(transport=httpx.MockTransport(handle), base_url=live.API) as c:
        run = live.native_run(c, day, save_id=ids.append)
        assert ids == [run] and events == ["POST", "GET", "GET", "GET"]
        frozen = frozen.replace(hour=14)
        with pytest.raises(paper.Gap, match="盘后数据"):
            live.native_run(c, day, existing=run)
        assert events.count("POST") == 1


def test_no_replay_with_unapproved_revision():
    def handle(req):
        assert req.method == "GET"
        return httpx.Response(200, json={"id": paper.REVISION, "source": "new code"})

    with (
        httpx.Client(transport=httpx.MockTransport(handle), base_url=live.API) as c,
        pytest.raises(paper.Gap, match="策略修订"),
    ):
        live.native_run(c, "2026-12-29")


def test_failed_remote_does_not_leak_diagnostics(monkeypatch, tmp_path):
    monkeypatch.setattr(snapshot, "baseline", lambda _: [{}, 1000, "2026-12-01", "cold"])

    def fail(*a):
        raise ValueError("do not put a provider error in a chat")

    monkeypatch.setattr(live, "market_for", fail)
    msg = live.calculate(tmp_path, "2026-12-29")
    assert msg.kind == "warning" and "QMT" in msg.text and "provider error" not in msg.text


def test_existing_paper_run_reused_and_no_checkpoint_on_gap(monkeypatch, tmp_path):
    invocations = []

    def fake(project, day, prior, existing, save_id):
        invocations.append(existing)
        if not existing:
            save_id("a" * 32)
        return paper.warning(day, "缺项。")

    monkeypatch.setattr(live, "calculate", fake)
    for i in range(2):
        with state.exclusive(tmp_path) as db:
            with pytest.raises(RuntimeError, match="正在运行"), state.exclusive(tmp_path):
                pytest.fail("overlapping workers")
            assert state.compute(db, tmp_path, "2026-12-29").kind == "warning"
            assert db.execute("SELECT checkpoint FROM runs").fetchone() == (None,)
    assert invocations == [None, "a" * 32]


def test_ledger_value_and_no_duplicate_symbol(tmp_path):
    (tmp_path / "daily_records.csv").write_text(
        "date,cash,positions_value,total_value\n2026-12-29,300,1000,1300\n", encoding="utf-8"
    )
    rows = "date,code,amount,price,value\n2026-12-29,600001.XSHG,100,10,1000\n"
    data = tmp_path / "daily_positions.csv"
    data.write_text(rows, encoding="utf-8")
    assert snapshot.ledger(tmp_path, "2026-12-29")[0] == {"600001.XSHG": 100}
    data.write_text(rows + rows.splitlines()[1], encoding="utf-8")
    with pytest.raises(paper.Gap):
        snapshot.ledger(tmp_path, "2026-12-29")
