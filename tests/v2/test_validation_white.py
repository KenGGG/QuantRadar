from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from hashlib import sha256
import gzip
import json
import os

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pandas as pd
import pytest

from quantradar2.validation_white import (
    CACHE, SCHEMA, aggregate, build_cache, build_router, describe_month, generator_sha, rank_ic,
)
from quantradar2.validation_white_replay import (
    WhiteEvidenceError, adjacent_changes, classify, forward_return, json_bytes, resolve_fact_values, schedule, score_facts,
)


def facts(**overrides):
    return dict(
        pb_mrq=.9, quarterly_roa=1.5, quarterly_roe=3.1, quarterly_profit_growth=21,
        quarterly_adjusted_profit=100, quarterly_operating_inflow=201, report_period=20250331,
        publication_date=20250430,
    ) | overrides


def test_month_schedule_and_point_in_time_inputs():
    days = ["2026-01-28", "2026-01-29", "2026-01-30", "2026-02-02", "2026-02-03", "2026-03-02"]
    assert schedule(days, days[0], days[-1]) == [1, 3, 5]
    assert schedule(days, days[2], days[-1]) == [3, 5]
    assert resolve_fact_values(facts(), "2025-04-30")["publication_date"] == 20250430
    with pytest.raises(WhiteEvidenceError):
        resolve_fact_values(facts(), "2025-04-29")
    with pytest.raises(WhiteEvidenceError):
        resolve_fact_values(facts(report_period=20250430, publication_date=20250331), "2025-04-30")
    closes = [10.] * 215 + [11.] * 5
    assert classify(closes, "warm")[0] == "hot"
    assert classify([10.] * 220, "cold") == ("cold", .5, 1.)


def test_scoring_rules_apply_strict_cutoffs_rounding_and_missing_flags():
    assert score_facts(facts(pb_mrq=.997), "cold", 1)["status"] == "rejected"
    assert score_facts(facts(pb_mrq=.997), "warm", 1)["status"] == "qualified"
    assert score_facts(facts(quarterly_operating_inflow=200), "cold", .9)["rejection"] == ["cash_ratio"]
    hot = score_facts(facts(pb_mrq=3.1), "hot", 3.1)
    assert hot["status"] == "qualified"
    assert hot["factor_score"] == hot["roa"] == 1.5
    assert hot["roa_pb"] == pytest.approx(1.5 / 3.1)
    missing = score_facts(facts(pb_mrq=None), "cold", float("nan"))
    assert missing["status"] == "missing_facts"
    assert missing["pb_used"] is None
    assert missing["factor_score"] is None
    assert missing["missing_facts"] == ["pb_mrq"]
    json_bytes(missing)


def event(day, cash=0., bonus=0., allot=0.):
    return dict(date=day, interest=cash, stock_bonus=bonus, stock_gift=0., allot_num=allot, gugai=0.)


def test_return_uses_exact_endpoints_and_observed_corporate_actions():
    days = [(date(2025, 7, 1) + timedelta(days=i)).isoformat() for i in range(8)]
    prices = pd.DataFrame(dict(open=[10.] * 8, close=[8.] * 8, paused=[False] * 8, volume=[100.] * 8))
    prices.loc[2, ["paused", "volume"]] = [True, 0.]
    actions = [event(days[0], cash=99.), event(days[1], cash=.5, bonus=.5),
               event(days[5], cash=.2), event(days[6], cash=99.)]
    out = forward_return(days, 0, 5, prices, actions)
    assert out["return_pct"] == pytest.approx((1.5 * 8 + .8) / 10 - 1)
    assert out["action_dates"] == [days[1], days[5]]
    assert out["interim_paused_or_missing"] == 1
    assert out["end_date"] == days[5]
    assert forward_return(days, 3, 5, prices, actions)["status"] == "unmatured"
    assert forward_return(days, 0, 5, prices, None)["status"] == "missing_actions"
    assert forward_return(days, 0, 5, prices, actions + [event(days[3], allot=.1)])["status"] == "unsupported_action"
    assert forward_return(days, 0, 5, prices, actions + [event(days[1], cash=.1)])["status"] == "unsupported_action"
    prices.loc[5, ["paused", "volume"]] = [True, 0.]
    assert forward_return(days, 0, 5, prices, actions)["status"] == "close_paused_or_missing"
    prices.loc[5, "close"] = float("nan")
    assert forward_return(days, 0, 5, prices, actions)["status"] == "missing_close"
    prices.loc[0, "open"] = float("nan")
    assert forward_return(days, 0, 5, prices, actions)["status"] == "missing_open"


def stock(rank=None, status="qualified", **values):
    return {"rank": rank, "facts": {}, "status": status} | values


def test_migration_uses_previous_calendar_month_and_marks_incomplete_facts():
    previous = {
        "a": stock(3), "b": stock(4), "c": stock(status="rejected"),
        "d": stock(status="missing_facts"), "e": stock(7), "f": stock(9),
    }
    rows = {"a": stock(1), "b": stock(status="rejected"), "c": stock(3),
            "d": stock(2), "e": {"status": "st"}, "f": stock(10), "g": stock(6)}
    value = adjacent_changes("2025-07-01", ("2025-06-03", previous), rows, ["a", "b", "c", "d", "f", "g"])
    assert value == {"previous_date": "2025-06-03", "left_pool": ["e"]}
    assert [(rows[key]["change"], rows[key]["rank_delta"]) for key in ("a", "b", "c", "d", "f", "g")] == [
        ("up", 2), ("exited_rank", None), ("entered_rank", None), ("missing_facts", None),
        ("down", -1), ("new_pool", None),
    ]
    assert adjacent_changes("2025-08-01", ("2025-06-03", previous), rows, ["a"])["previous_date"] is None
    assert rows["a"]["prior_rank"] is None


def test_ic_uses_average_ties_and_leaves_undefined_panels_null():
    assert rank_ic([(1, .5), (1, .6), (2, .8)])["value"] == pytest.approx(3**.5 / 2)
    assert rank_ic([(1, .5), (1, .6), (1, .8)]) == {"value": None, "n": 3}
    assert rank_ic([(1, .5), (2, .5), (3, .5)]) == {"value": None, "n": 3}
    assert rank_ic([(1, .5), (2, .7)]) == {"value": None, "n": 2}


def tiny_month():
    def row(code, rank, change, status, ret, score):
        return stock(rank, code=code, change=change, factor_score=score, roa=score, roa_pb=score,
                     returns={"20": {"status": status, "return_pct": ret}})

    return dict(
        date="2021-10-18", asof="2021-10-15", temperature="cold", pool=4, complete=3, qualified=2,
        rows=[row("a", 1, "up", "observed", .2, 4), row("b", 6, "down", "observed", .05, 3),
              row("c", None, "unranked", "observed", -.1, 2), row("d", None, "missing_facts", "unmatured", None, None)],
        targets={"20": "2021-11-15"}, audit={"matched": True}, migration={"left_pool": ["e"]},
    )


def test_cohorts_and_paired_factor_panels_keep_denominators():
    month = describe_month(tiny_month(), "20")
    assert month["spread"] == pytest.approx(.15)
    assert month["cohorts"]["full_pool"]["mean_return"] == pytest.approx(.05)
    assert month["cohorts"]["full_pool"]["statuses"] == {"observed": 3, "unmatured": 1}
    assert month["ic"]["full_pool"]["strategy"] == {"n": 3, "value": 1.}
    assert month["ic"]["qualified"]["roa"] == {"n": 2, "value": None}
    assert month["changes"]["missing_facts"]["statuses"] == {"unmatured": 1}
    assert aggregate([month], "cold")["left_pool"] == 1
    assert aggregate([], "hot")["cohorts"]["top_five"]["mean_return"] is None


def api_at(folder):
    app = FastAPI()
    app.include_router(build_router(SimpleNamespace(root=folder), folder.parent, None, None))
    return TestClient(app)


def test_router_checks_cache_filters_and_downloads(tmp_path):
    client = api_at(tmp_path)
    base = "/api/v2/validation/white"
    assert client.get(base).json()["status"] == "missing"
    assert client.get(base + "/evidence").status_code == 404
    cache = tmp_path / CACHE
    cache.parent.mkdir()
    cache.write_bytes(b"tampered")
    assert client.get(base).status_code == 409
    source = dict.fromkeys(("run_id", "snapshot_key", "run_start", "run_end", "price_cutoff", "files_verified",
                            "limitations", "missing_input_counts"))
    source.update(generator_sha256=generator_sha(), after_close_warnings=[])
    encoded = json_bytes(dict(schema=SCHEMA, evidence=source, months=[tiny_month()]))
    checksum = sha256(encoded).hexdigest()
    cache.write_bytes(gzip.compress(checksum.encode() + b"\n" + encoded))
    assert client.get(base).json()["groups"][0]["qualified"] == 2
    assert client.get(base + "?temperature=hot").json()["months"] == []
    assert client.get(base + "?start=2021-10-19").json()["months"] == []
    assert client.get(base + "?start=2021-10-19&end=2021-10-18").status_code == 422
    assert client.get(base + "?horizon=6").status_code == 422
    assert client.get(base + "/months/2021-10-18").json()["result_sha256"] == checksum
    assert client.get(base + "/months/2021-10-19").status_code == 404
    report = client.get(base + "/results")
    assert report.headers["cache-control"] == "private, no-store"
    assert report.headers["content-disposition"] == 'attachment; filename="white-horse-results.json"'
    assert report.json()["cross_sections"][0]["date"] == "2021-10-18"
    assert client.get(base + "/evidence").json()["result_sha256"] == checksum
    cache.write_bytes(gzip.compress(b"0" * 64 + b"\n" + encoded))
    assert client.get(base).status_code == 409


@pytest.mark.skipif(not os.environ.get("QUANTRADAR2_WHITE_SAMPLE"), reason="requires the accepted local frozen run")
def test_accepted_archive_matches_all_months_and_produces_distinct_coverage(tmp_path):
    source = Path(os.environ["QUANTRADAR2_WHITE_SAMPLE"])
    original = (source / "selection_audit.json").read_bytes()
    warnings = [Path(p) for p in os.environ.get("QUANTRADAR2_WHITE_WORKPAPERS", "").split(os.pathsep) if p]
    _, digest, count, warning_count = build_cache(source, tmp_path, warnings)
    client = api_at(tmp_path)
    base = "/api/v2/validation/white"
    audits = json.loads(original)
    assert count == len(audits) == 61
    assert warning_count == len(warnings)
    details = []
    for initial in (audits[0], audits[18], audits[-1]):
        result = client.get(f"{base}/months/{initial['date']}").json()
        details.append(result)
        ranked = sorted([row for row in result["rows"] if row["rank"] is not None], key=lambda row: row["rank"])
        assert len(result["rows"]) == 300
        assert result["result_sha256"] == digest
        assert len(ranked) == initial["qualified"]
        assert [row["code"] for row in ranked[:10]] == [row["code"] for row in initial["top"]]
        assert result["temperature"] == initial["temperature"]
    assert details[-1]["targets"] == {"5": None, "20": None, "60": None}
    assert all(row["returns"]["5"]["status"] == "unmatured" for row in details[-1]["rows"] if "returns" in row)
    for horizon in (5, 20, 60):
        summary = client.get(base, params={"horizon": horizon}).json()
        full = summary["groups"][0]["cohorts"]["full_pool"]
        assert sum(full["statuses"].values()) == full["total"]
        assert full["statuses"]["observed"] > 0 and full["statuses"]["unmatured"] > 0
        assert all(month["audit_matched"] for month in summary["months"])
        assert all(paper["kind"] == "warning" and not paper["complete_for_delivery"] for paper in summary["warnings"])
    assert (source / "selection_audit.json").read_bytes() == original
