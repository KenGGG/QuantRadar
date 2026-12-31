"""Point-in-time screening, audit archive and safe export contracts."""

import csv
import io
import json
from types import SimpleNamespace

import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from quantradar2.advisory import Conflict, PORTFOLIO_ID, engine, market, workpaper as wp
from quantradar2.advisory.store import AdvisoryStore
from quantradar2.advisory.workpaper_export import csv_cell
from quantradar2.routes.advisory import build_router
from quantradar2.runtime import Runtime

DAY = "2026-12-30"
STAMP = DAY + "T18:00:00+08:00"


def test_raw_constituents_and_short_circuit():
    from quantradar2.dynamic_prepared import jq

    raw = ["000001.SZ", "300001.SZ", "688001.SH", "689001.SH", "430001.BJ"]
    raw += [f"60{n:04d}.SH" for n in range(295)]
    requested = []
    history = SimpleNamespace(members=lambda _: raw)

    def frame(symbol):
        requested.append(symbol)
        return pd.DataFrame(dict(close=[16.0], volume=[100], paused=[False]), index=[DAY])

    provider = SimpleNamespace(indexes={engine.INDEX: history}, dataset={},
        st=SimpleNamespace(status=lambda s, _: {"600000.SH": "*ST", "600001.SH": "PT", "600002.SH": "ST"}.get(s, "")),
        get_index_stocks=lambda *_: [jq(s) for s in raw if not s.endswith(".BJ")], _frame=frame)
    members = wp.constituents(provider, engine.INDEX, DAY)
    rows = wp.base_screen(provider, DAY, members, {"430001.XBJE": (50, 12)}, {})
    assert len(rows) == 300 and len(requested) == 293
    assert all(rows[s]["base"] for s in requested)
    for key, value in (("300001.SZ", "创业板"), ("689001.SH", "科创板"), ("688001.SH", "科创板"),
                       ("430001.BJ", "北交所")):
        row = rows[jq(key)]
        assert row["reasons"] == [value] and row["st"] is None and row["paused"] is None
    assert rows["430001.XBJE"]["held_shares"] == 50
    assert [rows[f"60000{i}.XSHG"]["st"] for i in range(3)] == ["*ST", "PT", "ST"]
    raw[-1] = raw[-2]
    with pytest.raises(engine.DataGap, match="成分不完整"):
        wp.constituents(provider, engine.INDEX, DAY)


def test_paused_missing_and_invalid_daily_bars_stay_distinct(monkeypatch):
    monkeypatch.setattr(wp, "zero_volume_bar", lambda *_: True)
    symbols = [f"60000{i}.XSHG" for i in range(7)]
    bars = [(0, True, DAY), (100, False, DAY), (60, False, "2026-12-29"),
            (0, False, DAY), (float("nan"), False, DAY), (10, True, DAY), (1600, False, DAY)]

    def frame(s):
        volume, paused, day = bars[symbols.index(s)]
        return pd.DataFrame(dict(close=[7.8], volume=[volume], paused=[paused]), index=[day])

    provider = SimpleNamespace(st=SimpleNamespace(is_st=lambda *_: False), _frame=frame,
        dataset={"missing": [{"symbol": symbols[1], "kind": "daily"}]})
    trace = wp.base_screen(provider, DAY, symbols, {}, {})
    first = trace[symbols[0]]
    assert first["paused"] is True and first["close"] is None and first["status"] == "excluded"
    for s in symbols[1:6]:
        assert trace[s]["status"] == "unknown" and trace[s]["paused"] is None
    assert trace[symbols[6]]["base"] and trace[symbols[6]]["close"] == 7.8


def test_unfilled_day_and_changed_raw_quotes_are_not_suspensions(tmp_path, monkeypatch):
    from hashlib import sha256
    from quantradar2 import qmt_files
    from quantradar2.advisory import calendar_rules

    path = tmp_path / "600000.DAT"
    path.write_bytes(b"original")
    monkeypatch.setattr(calendar_rules, "daily_path", lambda _: path)
    provider = SimpleNamespace(dataset={"source_hashes": {str(path): sha256(b"original").hexdigest()}})
    records = [dict(date="2026-12-29", volume=10)]
    monkeypatch.setattr(qmt_files, "read_file", lambda _: records)
    assert not wp.zero_volume_bar("600000.XSHG", DAY, provider.dataset["source_hashes"])
    assert not wp.zero_volume_bar("600000.XSHG", DAY)
    records.append(dict(date=DAY, volume=0))
    assert wp.zero_volume_bar("600000.XSHG", DAY)
    assert wp.zero_volume_bar("600000.XSHG", DAY, provider.dataset["source_hashes"])
    path.write_bytes(b"changed")
    assert not wp.zero_volume_bar("600000.XSHG", DAY, provider.dataset["source_hashes"])


def test_filing_gaps_financial_checks_and_tie_breaks():
    values = [20260930, 20261030, .994, 8, 5, 10, 100, 300]
    symbols = [f"6000{i:02d}.XSHG" for i in range(12)]
    financial = {(i, 0): values.copy() for i in range(len(symbols))}
    for i, (col, val) in enumerate([(2, .996), (6, 0), (7, -1), (0, 20260630), (1, 20270101),
                                    (3, float("nan")), (4, float("inf")), (1, 20260229),
                                    (1, 20260901), (2, .985)]):
        financial[(i, 0)][col] = val
    provider = SimpleNamespace(dataset={"features": list(engine.FIELDS), "financial_calendar": [DAY]},
                               symbol_index={s: i for i, s in enumerate(symbols)}, financial=financial)
    trace = {s: dict(status="missing", score=None, rank=None) for s in symbols}
    facts = wp.current_facts(provider, list(reversed(symbols)), DAY, trace=trace)
    ordered = wp.rankings(facts, "cold", trace)
    assert [r["symbol"] for r in ordered] == symbols[9:]
    rows = list(trace.values())
    assert rows[9]["pb_used"] == .98 and rows[-1]["pb_used"] == .99
    assert rows[0]["pb_used"] == 1 and not rows[0]["checks"]["pb"]
    assert rows[1]["cash_ratio"] is None and rows[1]["checks"]["cash"] is None and not rows[1]["checks"]["profit"]
    assert not rows[2]["checks"]["inflow"] and not rows[2]["checks"]["cash"]
    assert [r["status"] for r in rows[3:9]] == ["missing"] * 6
    assert all(r["reasons"] and r["score"] is None and r["rank"] is None for r in rows[:9])
    assert rows[5]["facts"]["quarterly_roa"] is None
    assert rows[6]["facts"]["quarterly_roe"] is None
    assert rows[10]["score"] == pytest.approx(8/.99)
    json.dumps(rows, allow_nan=False)
    provider.dataset["financial_calendar"] = []
    assert not wp.current_facts(provider, symbols, DAY)


@pytest.mark.parametrize(("regime", "pb", "growth", "expected"), [
    ("cold", .996, 5, None), ("warm", .996, 5, 8/.996), ("hot", 3.01, 21, 8),
    ("hot", 3, 21, None), ("hot", 3.1, 20, None), ("warm", .5, 0, None),
])
def test_regime_boundaries(regime, pb, growth, expected):
    trace = {"a": {}}
    f = dict(zip(engine.FIELDS, [20260930, 20261030, pb, 8, 5, growth, 100, 300]))
    result = wp.rankings({"a": f}, regime, trace)
    if expected is None:
        assert not result and trace["a"]["status"] == "rejected"
    else:
        assert result[0]["score"] == pytest.approx(expected)
        assert trace["a"]["rank"] == 1 and trace["a"]["score"] == result[0]["score"]


def test_successful_names_cached_even_if_another_is_missing(tmp_path, monkeypatch):
    from quantradar2 import data_service

    calls = []
    runtime = Runtime(tmp_path, tmp_path / "qmt-config")
    runtime.data_config.touch()

    def info(symbol, date):
        calls.append(symbol)
        if symbol == "000002.XSHE" and calls.count(symbol) == 1:
            return {}
        return {"InstrumentID": symbol[:6], "InstrumentName": "简称"}

    connection = SimpleNamespace(request=lambda *args, **kwargs: dict(features=["data"], backend_type="big_qmt"),
                                 close=lambda: None)
    monkeypatch.setattr(data_service, "connect", lambda _: SimpleNamespace(_connection=connection, get_security_info=info))
    symbols = ["000001.XSHE", "000002.XSHE", "000003.XSHE"]
    assert len(market.quote_names(runtime, DAY, symbols)) == 2
    assert len(market.quote_names(runtime, DAY, symbols)) == 3
    assert calls == symbols + ["000002.XSHE"]


def fixture_report():
    row = dict(symbol="000001.SZ", name="  =6*7", board="深市主板", st="", paused=False, close=7.26,
               volume=500, base=True, status="missing", reasons=["缺少报告期"], facts={}, checks=None,
               pb_used=None, cash_ratio=None, score=None, rank=None, held_shares=0)
    paper = dict(rows=[row], counts={"base": 1}, trade_date=DAY, index={"regime": "cold"}, run_id="1"*32,
                 complete_for_delivery=False)
    return dict(kind="warning", run_id=paper["run_id"], body="预警", items=[], workpaper=paper)


def test_append_only_checked_workpaper_and_legacy(tmp_path, monkeypatch):
    runtime = Runtime(tmp_path, tmp_path / "missing-config")
    store = AdvisoryStore(runtime, import_legacy=False)
    portfolio = store.portfolio(PORTFOLIO_ID)
    legacy = store.add_signal(portfolio, DAY, STAMP, dict(kind="warning", body="旧版"))
    report = fixture_report()
    first = store.add_signal(portfolio, DAY, STAMP, report, automatic=True)
    second = store.add_signal(portfolio, DAY, STAMP, report, automatic=True)
    assert first["id"] == second["id"]
    extra = store.add_signal(portfolio, DAY, STAMP, report)
    assert first["id"] != extra["id"] and first["workpaper_digest"] == extra["workpaper_digest"]
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM advisory_workpapers").fetchone()[0] == 1
    app = FastAPI()
    app.include_router(build_router(store, runtime))
    prefix = "/api/v2/advisory/signals"
    url = f"{prefix}/{first['id']}/workpaper"
    with TestClient(app) as client:
        assert "workpaper" not in client.get(prefix).json()[0]
        assert client.get(f"{prefix}/{legacy['id']}/workpaper").status_code == 404
        assert client.get(f"{prefix}/{legacy['id']}/trends").status_code == 404
        for suffix in ("", "&download=json", "&download=csv", "&download=xlsx"):
            assert client.get(url + "?portfolio_id=wrong" + suffix).status_code == 404
        assert client.get(url + "?download=unknown").status_code == 422
        result = client.get(url).json()
        assert result["digest"] == first["workpaper_digest"]
        assert result["portfolio_id"] == PORTFOLIO_ID and result["rows"] == report["workpaper"]["rows"]
        response = client.get(url + "?download=csv")
        assert "no-store" in response.headers["Cache-Control"] and response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["Content-Disposition"].isascii() and response.content.startswith(b"\xef\xbb\xbf")
        rows = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
        assert len(rows) == 2 and rows[1][2] == "'  =6*7" and len(rows[0]) == len(rows[1])
        assert client.get(url + "?download=json").json() == result
        monkeypatch.setattr("quantradar2.routes.advisory.workbook_bytes", lambda rt, payload: b"PK-test")
        assert client.get(url + "?download=xlsx").content == b"PK-test"
        with store.connection(write=True) as db:
            db.execute("UPDATE advisory_signals SET data=json_set(data,'$.run_id','other') WHERE id=?", (first["id"],))
        assert client.get(url).status_code == 409
        assert client.get(f"{prefix}/{first['id']}/trends").status_code == 409
        with store.connection(write=True) as db:
            db.execute("UPDATE advisory_workpapers SET payload=?", (b"{}",))
        url2 = f"{prefix}/{extra['id']}/workpaper"
        assert client.get(f"{prefix}/{extra['id']}/trends").status_code == 409
        for suffix in ("", "?download=xlsx", "?download=csv"):
            assert client.get(url2 + suffix).status_code == 409
    with pytest.raises(Conflict):
        store.add_signal(portfolio, DAY, STAMP, report | {"kind": "hold"})


def test_failed_signal_insert_rolls_back_archive(tmp_path, monkeypatch):
    store = AdvisoryStore(tmp_path, import_legacy=False)
    def fail(*_):
        raise ValueError("rollback")
    monkeypatch.setattr(store, "_insert_signal", fail)
    with pytest.raises(ValueError, match="rollback"):
        store.add_signal(store.portfolio(PORTFOLIO_ID), DAY, STAMP, fixture_report())
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM advisory_workpapers").fetchone()


def test_csv_neutralizes_text_but_preserves_signed_numbers():
    for text in ("=1", "+3", "-3", " @test", "\t2", "\r2", "\n2"):
        assert csv_cell(text).startswith("'")
    assert csv_cell(-1.7) == -1.7


def test_excel_halfway_inputs_and_cached_rankings(tmp_path, monkeypatch):
    """Exercise the optional local renderer without a market or network connection."""
    from datetime import date, timedelta
    from hashlib import sha256
    from pathlib import Path
    from xml.etree import ElementTree
    from zipfile import ZipFile
    import os
    from quantradar2.advisory.workpaper_export import workbook_bytes

    runtime = Runtime(tmp_path, tmp_path / "unused.env")
    bundled = Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node"
    node = Path(os.environ.get("QUANTRADAR2_EXCEL_RUNTIME", bundled))
    if not (node / "node_modules/@oai/artifact-tool").is_dir():
        pytest.skip("Optional local workbook renderer unavailable")
    monkeypatch.setenv("QUANTRADAR2_EXCEL_RUNTIME", str(node))
    pb = [.285, .575, .585, .995, .985, .994, .996, .005, .535, .9951, .575]
    symbols = [f"60{i:04d}.XSHG" for i in range(len(pb))]
    members = symbols + [f"30{i:04d}.XSHE" for i in range(300-len(pb))]
    provider = SimpleNamespace(dataset={"features": list(engine.FIELDS), "financial_calendar": [DAY]},
        symbol_index={s: i for i, s in enumerate(symbols)}, st=SimpleNamespace(is_st=lambda *_: False),
        financial={(i, 0): [20260930, 20261030, v, 2, 5, 25, 10, 50] for i, v in enumerate(pb)},
        _frame=lambda _: pd.DataFrame(dict(close=[10], volume=[200], paused=[False]), index=[DAY]))
    trace = wp.base_screen(provider, DAY, members, {}, {})
    raw = wp.current_facts(provider, symbols, DAY, trace)
    ordered = wp.rankings(raw, "cold", trace)
    assert [trace[s]["pb_used"] for s in symbols[:3]] == [.28, .57, .58]
    assert ordered[1]["symbol"] == symbols[8]
    dates = [(date.fromisoformat(DAY)-timedelta(days=i)).isoformat() for i in reversed(range(220))]
    closes = [4100]*215 + [3300]*5
    metadata = dict(index=market.temperature(closes, "cold") | {"start": dates[0]}, score_formula="单季 ROA ÷ PB",
                    last_rebalance=dict(date=DAY, complete=len(pb), pool=len(pb)), next_session="2026-12-31",
                    next_rebalance_date="2027-01-04", holdings=[])
    paper = wp.assemble(trace, metadata, dates, closes, DAY, "a"*32, engine.SOURCE_SHA,
        {"prepared/dynamic-manifest.json": "b"*64, "prepared/task-identity.json": "c"*64}, "d"*64, [])
    paper.update(revision_id="e"*32, revision_number=1)
    paper["digest"] = sha256(json.dumps(paper).encode()).hexdigest()
    result = workbook_bytes(runtime, paper)
    assert result == workbook_bytes(runtime, paper)
    assert not any(path.is_dir() for path in (runtime.root / "workpaper-exports").iterdir())
    with ZipFile(io.BytesIO(result)) as book:
        for sheet in range(1, 8):
            tree = ElementTree.fromstring(book.read(f"xl/worksheets/sheet{sheet}.xml"))
            assert not tree.findall('.//{*}c[@t="e"]')
            if sheet == 4:
                for address, expected in [("L9", .28), ("L10", .57), ("L11", .58)]:
                    assert float(tree.find(f'.//{{*}}c[@r="{address}"]').findtext('{*}v')) == expected
