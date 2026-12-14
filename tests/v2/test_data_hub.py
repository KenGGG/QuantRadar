"""HTTP boundary, time cutoffs and reference provenance without a real data service."""
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pandas as pd
import pytest

from quantradar2 import hub_sources as src
from quantradar2.api import create_app
from quantradar2.hub_client import ResearchData
from quantradar2.runtime import Runtime

CODE = "600519.SH"
A = "2024-01-02"
B = "2024-01-03"
URL = "/api/v2/hub/"
QUERY = dict(symbol="600519.XSHG", frequency="daily", source="qmt_file", start=A, end=B)


def row(day):
    return dict(date=day, open=10, high=11, low=8, close=9, volume=120, amount=1000)


@pytest.fixture
def lab(tmp_path, monkeypatch):
    runtime = Runtime(tmp_path / "research", tmp_path / "absent.env")
    root = tmp_path / "qmt"
    path = root / "datadir/SH/86400/600519.DAT"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"fixture")
    path.with_name("000300.DAT").write_bytes(b"independent-calendar")
    monkeypatch.setenv("QUANTRADAR2_QMT_ROOT", str(root))
    monkeypatch.delenv("HITHINK_FINANCE_API_KEY", raising=False)
    calls = []
    rows = [row(A), row(B)]
    monkeypatch.setattr(src.qmt_files, "read_file", lambda p, f: rows)
    client = SimpleNamespace()
    client._connection = SimpleNamespace(close=lambda: calls.append("close"))
    client._connection.request = lambda method, args, **kw: {"events": []}
    client.get_trade_days = lambda **kw: [A, B]

    def price(code, **kwargs):
        assert code == "600519.XSHG" and kwargs["fq"] == "none" and kwargs["skip_paused"]
        return pd.DataFrame([dict(row(d), money=100000, volume=12000) for d in (A, B)],
                            index=pd.to_datetime([A, B]))

    client.get_price = price
    monkeypatch.setattr(src, "connect", lambda runtime: calls.append("connect") or client)
    hub = ResearchData(runtime)
    with TestClient(create_app(runtime, worker=False)) as http:
        yield SimpleNamespace(hub=hub, http=http, calls=calls, client=client, rows=rows, path=path)


def test_status_local_only_and_history_version(lab):
    http = lab.http
    s = http.get(URL+"status").json()
    assert not s["trading"] and s["sources"][-1]["state"] == "needs_key"
    assert sum(x["files"] for x in s["inventory"]) == 2
    assert http.get(URL+"bars", params=QUERY).json()["count"] == 2
    assert http.get(URL+"bars", params=dict(QUERY, stored=True)).status_code == 409
    assert http.get(URL+"versions", params=QUERY).json() == []
    assert not lab.hub.root.exists()
    assert http.post(URL+"sync", json=QUERY).json()["inserted"] == 2
    lab.rows[-1]["close"] = 11
    assert http.post(URL+"sync", json=QUERY).json()["corrected"] == 1
    assert http.post(URL+"sync", json=QUERY).json()["unchanged"] == 2
    q = {k: QUERY[k] for k in ("source", "symbol", "frequency")}
    versions = http.get(URL+"versions", params=q).json()
    assert [v["version"] for v in versions] == [1, 2]
    bars = http.get(URL+"bars", params=dict(QUERY, version=1, stored=True)).json()
    assert bars["rows"][-1]["close"] == 9
    assert http.get(URL+"bars", params=dict(QUERY, version=1)).status_code == 409
    lab.path.unlink()
    df = lab.hub.get_price(CODE, A, B, fields=["close"])
    assert df.attrs["version"] == 2 and df["close"].tolist() == [9, 11]
    assert lab.hub.get_price(CODE, A, B, version=1).iloc[-1]["close"] == 9
    with pytest.raises(ValueError):
        lab.hub.get_price(CODE, A, B, fq="pre")
    assert http.get(URL+"bars", params=QUERY).status_code == 409
    assert lab.calls == []


def test_separate_source_and_compare(lab):
    q = dict(symbol=CODE, start=A, end=B)
    result = lab.http.get(URL+"compare", params=q).json()
    assert result["matched"] == 2 and not result["issues"]
    assert "100" in result["notes"][1]
    assert lab.http.get(URL+"health").status_code == 200
    online = dict(QUERY, source="qmt_online")
    assert lab.http.post(URL+"sync", json=online).json()["source"] == "qmt_online"
    assert lab.hub.get_price(CODE, A, B, source="qmt_online")["volume"].tolist() == [12000]*2
    lab.rows[0]["open"] = 9.5
    result = lab.http.get(URL+"compare", params=q).json()
    assert result["matched"] == 1 and result["differences"][0]["field"] == "open"
    assert lab.calls == ["connect", "close"]*4


def test_reference_and_coverage(lab):
    q = dict(symbol=CODE, start=A, end=B)
    check = dict(q, needs="daily,calendar,events,universe,industry")
    assert lab.http.get(URL+"check", params=check).json()["items"][0]["state"] == "partial"
    assert not lab.calls
    r = lab.http.post(URL+"reference", json=q).json()
    assert r["actions"] == 0 and r["sessions"] == 2
    assert lab.hub.get_trade_days(A, B, snapshot=r["calendar"]) == [A, B]
    assert lab.hub.get_split_dividend(CODE, A, B, snapshot=r["events"]) == []
    items = lab.http.get(URL+"check", params=check).json()["items"]
    assert [x["state"] for x in items] == ["ready", "ready", "ready", "missing", "missing"]
    with pytest.raises(src.Missing):
        lab.hub.get_trade_days(A, "2024-01-04")
    with pytest.raises(ValueError):
        lab.hub.get_trade_days(A, B, snapshot="../outside")
    (lab.hub.root/"calendar"/(r["calendar"]+".json")).write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError):
        lab.hub.get_trade_days(A, B)
    assert lab.calls == ["connect", "close"]


@pytest.mark.parametrize("reply", [{}, None, {"events": None}, {"events": [1]},
                                    {"events": [], "error": "no permission"},
                                    {"events": [{"date": "2024-01-04"}]}])
def test_empty_is_not_an_error_response(lab, reply):
    lab.client._connection.request = lambda *a, **kw: reply
    r = lab.http.post(URL+"reference", json=dict(symbol=CODE, start=A, end=B))
    assert r.status_code == 409
    with pytest.raises(src.Missing):
        lab.hub.get_split_dividend(CODE, A, B)
    assert lab.calls == ["connect", "close"]


@pytest.mark.parametrize("reported", [[A], [B]])
def test_truncated_reference_and_bars_cannot_validate_each_other(lab, reported):
    lab.client.get_trade_days = lambda **kw: reported
    lab.client.get_price = lambda *a, **kw: pd.DataFrame(
        [dict(row(d), money=100000) for d in reported], index=pd.to_datetime(reported))
    query = dict(symbol=CODE, start=A, end=B)
    assert lab.http.post(URL+"reference", json=query).status_code == 409
    check = lab.http.get(URL+"check", params=dict(query, needs="calendar,daily,events"))
    assert all(i["state"] != "ready" for i in check.json()["items"])
    assert not (lab.hub.root/"calendar").exists()


def test_no_reference_beyond_local_benchmark(lab):
    lab.client.get_trade_days = lambda **kw: [A, B]
    query = dict(symbol=CODE, start=A, end="2024-01-04")
    assert lab.http.post(URL+"reference", json=query).status_code == 409
    lab.path.with_name("000300.DAT").unlink()
    with pytest.raises(src.Missing):
        lab.hub.sync_reference(A, B)


def test_legacy_snapshots_cannot_signal_complete_coverage(lab):
    from quantradar2.hub_client import _save_reference
    old = dict(start=A, end=B, source="qmt_online")
    _save_reference(lab.hub.root/"calendar", dict(old, days=[B]))
    _save_reference(lab.hub.root/"events"/CODE, dict(old, symbol=CODE, events=[]))
    check = lab.http.get(URL+"check", params=dict(symbol=CODE, start=A, end=B,
                                                   needs="calendar,daily,events"))
    assert all(i["state"] != "ready" for i in check.json()["items"])


def test_replay_reads_through_requested_end_with_truncated_calendar(lab):
    import runpy
    from pathlib import Path
    script = Path(__file__).resolve().parents[2]/"scripts"/"v2_hub_acceptance.py"
    check = runpy.run_path(str(script))["round_trip"]
    with pytest.raises(ValueError, match="truncated calendar"):
        check(lab.hub, CODE, "qmt_file", [A], A, B)
    assert not lab.hub.store.catalog()


def test_empty_actions_require_independent_ticker_evidence(lab):
    query = dict(symbol=CODE, start=A, end=B)
    lab.client.get_price = lambda *a, **kw: pd.DataFrame()
    result = lab.http.post(URL+"reference", json=query)
    assert result.status_code == 409
    with pytest.raises(src.Missing):
        lab.hub.get_split_dividend(CODE, A, B)


def test_reference_checks_event_security_and_calendar(lab):
    request = dict(symbol=CODE, start=A, end=B)
    event = dict(security="600036.XSHG", date=B)
    lab.client._connection.request = lambda *a, **kw: {"events": [event]}
    assert lab.http.post(URL+"reference", json=request).status_code == 409
    event["security"] = "600519.XSHG"
    assert lab.http.post(URL+"reference", json=request).json()["actions"] == 1
    assert lab.hub.get_split_dividend(CODE, A, B) == [event]
    lab.client.get_trade_days = lambda **kw: [A]
    assert lab.http.post(URL+"reference", json=request).status_code == 409
    assert lab.hub.get_split_dividend(CODE, A, B) == [event]


def test_validation_blocks_writes_and_no_network_fallback(lab):
    for bad in (dict(symbol="../600519.SH"), dict(start=B, end=A), dict(end="2999-01-01"),
                dict(frequency="minute"), dict(source="hithink"), dict(host="127.0.0.1")):
        assert lab.http.post(URL+"sync", json=dict(QUERY, **bad)).status_code in (409, 422)
    assert lab.http.get(URL+"bars", params=dict(QUERY, source="hithink")).status_code == 409
    assert lab.http.get(URL+"history", params=dict(symbol=CODE, kind="finance", as_of="2999-01-01")).status_code == 409
    assert not lab.calls and not lab.hub.store.catalog()


@pytest.mark.parametrize("change", [dict(volume=-1), dict(high=9), dict(low=True),
                                     dict(open=None), dict(amount=float("inf")), dict(close=0)])
def test_invalid_data_never_ingested(lab, change):
    lab.rows[0].update(change)
    with pytest.raises(ValueError):
        lab.hub.sync(**QUERY)
    assert not lab.hub.store.catalog()


def test_dual_local_roots_and_unavailable_service(lab, monkeypatch):
    second = lab.hub.roots[1]/"SH/86400/600519.DAT"
    second.parent.mkdir(parents=True)
    second.touch()
    monkeypatch.setattr(src.qmt_files, "read_file", lambda p, f: lab.rows[:1] if p == second else lab.rows)
    with pytest.raises(ValueError, match="不一致"):
        lab.hub.sync(**QUERY)
    monkeypatch.setattr(src, "connect", lambda r: (_ for _ in ()).throw(RuntimeError("secret")))
    r = lab.http.get(URL+"bars", params=dict(QUERY, source="qmt_online"))
    assert r.status_code == 409 and "secret" not in r.text
    assert lab.http.get(URL+"health").status_code == 503


def test_pinned_delist_and_industry_visibility(lab):
    hub = lab.hub
    records = [dict(kind="stock", symbol=CODE, listed="2023-12-01", delisted=B)]
    m = dict(kind="stock", records=records, coverage_start=A, coverage_end=B, evidence="fixture",
             complete=True, includes_delisted=True)
    with pytest.raises(ValueError):
        hub.import_universe(dict(m, includes_delisted=False))
    version = hub.import_universe(m)
    assert hub.get_all_securities("stock", A, snapshot=version) == ["600519.XSHG"]
    assert not hub.get_all_securities("stock", B, snapshot=version)
    industry = [dict(industry="分类示例", effective=A, announced=A)]
    key = hub.import_industry(CODE, industry, evidence="fixture", through=B)
    with pytest.raises(src.Missing):
        hub.get_industry(CODE, A, snapshot=key)
    assert hub.get_industry(CODE, B, snapshot=key)["industry"] == "分类示例"
    with pytest.raises(src.Missing):
        hub.get_industry(CODE, "2024-01-04")
