import json
import uuid

import psutil
import pytest
from fastapi.testclient import TestClient

from quantradar2.api import create_app
from quantradar2.projects import MARKET, WEEKLY
from quantradar2 import projects
from quantradar2.runtime import Runtime


def test_project_registration_link_and_original_market_gate(tmp_path):
    app = create_app(Runtime(tmp_path, tmp_path / "unused.env"), worker=False)
    with TestClient(app) as client:
        base = "/api/v2/projects"
        ids = [p["id"] for p in client.get(base).json()]
        assert ids[:2] == [WEEKLY, MARKET]
        market = client.get(f"{base}/{MARKET}").json()
        assert len(market["checks"]) == 4 and all(not c["ok"] for c in market["checks"])
        assert client.post(f"{base}/{MARKET}/runs").status_code == 400
        assert client.get("/api/v2/project-runs").json() == []
        assert client.get(f"{base}/{MARKET}/evidence").is_success
        created = client.post(base, json={"title": "Sample", "source": "Paper", "question": "Table 1"})
        assert created.status_code == 201
        project = base + "/" + created.json()["id"]
        assert client.get(project).json()["question"] == "Table 1"
        assert client.post(project + "/runs").status_code == 404
        strategy = app.state.store.save_strategy("sample", "pass")
        study = app.state.research.create_study("study", "question", "hypothesis", strategy["revision_id"], {})
        url = f"{project}/studies/{study['id']}"
        assert client.put(url).is_success and client.put(url).is_success
        assert client.get(project).json()["studies"] == [
            dict(id=study["id"], title="study", revision=strategy["revision_id"], runs=[])]
        assert client.get(base + "/missing").status_code == 404


def test_missing_source_and_incomplete_runs_block_downloads(tmp_path, monkeypatch):
    monkeypatch.setenv("QUANTRADAR2_MAISIE_SOURCE", str(tmp_path / "missing"))
    app = create_app(Runtime(tmp_path, tmp_path / "unused.env"), worker=False)
    identity = uuid.uuid4().hex
    with TestClient(app) as client:
        assert client.post(f"/api/v2/projects/{WEEKLY}/runs").status_code == 400
        assert client.get("/api/v2/project-runs").json() == []
        with app.state.store.connection() as db:
            db.execute("INSERT INTO reproduction_runs VALUES (?,?,?,'running',?,?,NULL)",
                       (identity, WEEKLY, "2026-12-04", psutil.Process().pid, -1))
        folder = tmp_path / "project-runs" / identity
        folder.mkdir(parents=True)
        (folder / "metrics.csv").write_text("unfinished")
        prefix = f"/api/v2/project-runs/{identity}/files/"
        assert client.get(prefix + "metrics.csv").status_code == 404
        assert client.get("/api/v2/project-runs").json()[0]["status"] == "failed"
        assert client.get(prefix + "execution.log").status_code == 404


def test_frozen_snapshot_rechecks_file_contents(tmp_path, monkeypatch):
    runtime = Runtime(tmp_path, tmp_path / "unused.env")
    directory = projects.snapshot_dir(runtime)
    directory.mkdir(parents=True)
    monkeypatch.setattr(projects, "daily_files", lambda: iter([]))
    actions = directory / "corporate-actions.json"
    actions.write_text("original")
    (directory / "manifest.json").write_text(json.dumps({actions.name: projects.digest(actions)}))
    assert projects.freeze(runtime) == directory
    actions.write_text("changed")
    with pytest.raises(ValueError, match="冻结输入校验失败"):
        projects.freeze(runtime)
