from collections import Counter

import pytest
from fastapi.testclient import TestClient

from quantradar2.api import create_app
from quantradar2.core.errors import DomainValidationError
from quantradar2.runtime import ROOT, Runtime
from quantradar2.validation_etf import EVIDENCE, study
from quantradar2.validation_robustness_history import history


def test_archived_etf_comparison_has_distinct_control_and_followup(tmp_path):
    app = create_app(Runtime(tmp_path, tmp_path / "absent.env"), worker=False)
    with TestClient(app) as client:
        response = client.get("/api/v2/validation/etf")
        assert response.status_code == 200
        evidence = response.json()
        assert evidence["retrospective"] is True
        assert Counter(row["group"] for row in evidence["rows"]) == {
            "original": 1, "control": 6, "sensitivity": 8, "cost": 2, "start": 1, "review": 7,
        }
        rows = {r["key"]: r for r in evidence["rows"]}
        assert len({r["run_id"] for r in rows.values()}) == 25
        assert rows["cost_3x"]["annual_delta_pp"] == pytest.approx(-5.558841, abs=1e-5)
        assert rows["cost_3x"]["costs"] == dict(
            commission_rate=.0009, minimum_cny=15, fixed_slippage_cny_per_share=.003,
        )
        assert rows["original_full"]["warmup_bars"] == 84
        assert rows["equal_monthly"]["earliest"] == "2019-05-29"
        assert rows["followup_momentum_25"]["anchor"] == "followup_original"
        assert rows["original_start_2022"]["annual_delta_pp"] is None
        assert rows["original_start_2022"]["anchor"] is None
        assert client.get("/api/v2/validation/white").json()["status"] == "missing"


@pytest.mark.parametrize("name", EVIDENCE)
def test_immutable_archive_tolerates_checkout_line_endings_only(tmp_path, name):
    for key in EVIDENCE:
        source = ROOT / "docs/acceptance/quantradar2-etf-evidence" / f"{key}.json"
        content = source.read_bytes().replace(b"\r\n", b"\n")
        (tmp_path / source.name).write_bytes(content.replace(b"\n", b"\r\n"))
    assert study(tmp_path)["evidence_sha256_lf"] == EVIDENCE
    target = tmp_path / f"{name}.json"
    target.write_bytes(target.read_bytes() + b" ")
    with pytest.raises(DomainValidationError, match="校验失败"):
        study(tmp_path)
    target.unlink()
    with pytest.raises(DomainValidationError, match="不完整"):
        study(tmp_path)


def test_changed_fee_archive_falls_back_to_report_without_inventing_fees(tmp_path):
    folder = "docs/research/etf-exit-phase3-close"
    target = tmp_path / folder
    target.mkdir(parents=True)
    for name in ("CANDIDATE_FREEZE.json", "CROSS_FUND.json", "REPORT.md", "VALIDATION.csv"):
        (target / name).write_bytes((ROOT / folder / name).read_bytes())
    fees = target / "VALIDATION.csv"
    fees.write_bytes(fees.read_bytes() + b"\n")
    stage = history(tmp_path)["stages"][1]
    assert any("摘要不符" in s for s in stage["missing"])
    assert stage["metrics"]
    assert all(row["fees_total"] is None and row["source"] == "REPORT.md" for row in stage["metrics"])


def test_research_views_and_actions_require_existing_lan_auth(tmp_path, monkeypatch):
    monkeypatch.setenv("QUANTRADAR2_ADMIN_PASSWORD", "local-test-only-password")
    app = create_app(Runtime(tmp_path, tmp_path / "absent.env"), worker=False)
    with TestClient(app, base_url="http://192.168.8.118:7242", client=("127.0.0.1", 1234)) as client:
        for view in ("etf", "white", "book/sources", "execution", "ledger", "robustness"):
            assert client.get(f"/api/v2/validation/{view}").status_code == 401
        for action in ("book", "execution", "ledger/manual", "robustness/seals"):
            assert client.post(f"/api/v2/validation/{action}", json={}).status_code == 401
