import hashlib
import json
import sqlite3
import stat
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from quantradar2.research import Research
from quantradar2.runtime import Runtime
from quantradar2.storage import Store, encode, now
from quantradar2.validation_ledger import build_router

URL = "/api/v2/validation/ledger"
MANUAL = "manual-" + "1" * 32
REQUEST = {"start_date": "2024-01-01", "end_date": "2024-01-31", "data_mode": "prepared", "extras": {}}
SOURCE = "# private strategy code\ndef initialize(context):\n    pass\n"
UNSAFE_TEXT = "C:/users/person/private_key.pem token=mock-secret person@example.test"


def sha(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def workspace(tmp_path):
    runtime = Runtime(tmp_path / "runtime", tmp_path / "absent.env")
    store = Store(runtime.root / "metadata.sqlite3")
    research = Research(store, runtime)
    revision = store.save_strategy(UNSAFE_TEXT, SOURCE)["revision_id"]
    app = FastAPI()
    app.include_router(build_router(runtime, tmp_path, store, research))
    with TestClient(app) as client:
        yield client, runtime, store, research, revision


def publish(runtime, store, revision, request=None, *, replay_origin=None, strategy_file=None, cached=False,
            queued_id=None):
    request = store.run(queued_id)["request"] if queued_id else request if request is not None else dict(REQUEST)
    run_id = queued_id or store.create_run(revision, request)["id"]
    assert store.claim_next()["id"] == run_id
    directory = runtime.run_dir(run_id)
    prepared = directory / "prepared"
    prepared.mkdir(parents=True)
    effective = {"request": request, "engine_policy": {"strict_data": True}}
    environment = {"python": UNSAFE_TEXT}
    files = {
        "request.json": encode(request).encode(),
        "strategy.py": SOURCE.replace("\n", "\r\n").encode() if strategy_file is None else strategy_file,
        "effective_config.json": encode(effective).encode(),
        "environment.json": encode(environment).encode(),
        "daily_records.csv": b"date,returns_pct\n2024-01-02,10\n2024-01-03,-1\n",
        "unsafe-private-filename.txt": UNSAFE_TEXT.encode(),
    }
    if replay_origin:
        files["replay_validation.json"] = encode({"source_run": replay_origin, "network_fallback": False}).encode()
    else:
        if cached:
            from quantradar2.prepared import canonical, materialize, publish_cache

            cache_identity = {"version": 1, "start": request["start_date"], "end": request["end_date"]}
            key = sha(canonical(cache_identity))
            cache = runtime.root / "data-cache" / key
            metadata = publish_cache(cache, {"observations": [101, 111, 99]}, cache_identity)
            materialize(cache, prepared, metadata, {"reference_date": request.get("reference_date")})
            files["data_preparation.json"] = encode({"dataset_key": key, "network_fallback": False}).encode()
        else:
            dataset = b'{"observations": [101, 111, 99]}'
            manifest = encode({"version": 1, "sha256": sha(dataset)}).encode()
            (prepared / "dataset.json").write_bytes(dataset)
            (prepared / "dataset-manifest.json").write_bytes(manifest)
        files["prepared_archive.json"] = encode({
            f"prepared/{name}": sha((prepared / name).read_bytes())
            for name in ("dataset.json", "dataset-manifest.json")
        }).encode()
    for name, raw in files.items():
        (directory / name).write_bytes(raw)
    store.register_artifacts(run_id, [{"name": name, "sha256": sha(raw), "bytes": len(raw)}
                                      for name, raw in files.items()])
    store.transition(run_id, "SUCCEEDED", effective_json=encode(effective), environment_json=encode(environment))
    return run_id, directory


def study_fixture(research, revision, *, blocked=False):
    request = dict(REQUEST, data_check={"status": "blocked", "reasons": [UNSAFE_TEXT]}) if blocked else REQUEST
    study = research.create_study(UNSAFE_TEXT, UNSAFE_TEXT, UNSAFE_TEXT, revision, request)
    experiment = research.create_experiment(study["id"], UNSAFE_TEXT, UNSAFE_TEXT, {}, "one")
    return study["id"], experiment["id"]


def check_no_private_material(content):
    for item in ("private_key.pem", "mock-secret", "person@example.test", "private strategy code", "unsafe-private-filename"):
        assert item not in content


def test_empty_workspace_and_manual_existing_run_history_and_export(workspace):
    client, runtime, store, _, revision = workspace
    assert client.get(URL + "/studies").json() == []
    assert client.get(URL).json() == {"total": 0, "items": []}
    assert client.post(URL + "/studies", json={}).json() == {"items": []}
    assert not (runtime.root / "validation").exists()
    assert client.post(URL + "/manual", json={"family_id": MANUAL, "run_ids": ["f" * 32]}).status_code == 404
    run_id, directory = publish(runtime, store, revision, dict(REQUEST, strategy_name=UNSAFE_TEXT))
    missing_id = "a" * 32
    body = {"family_id": MANUAL, "run_ids": [run_id], "unrun": [
        {"trial_id": missing_id, "state": "missing", "reason": "data_gap"},
    ], "decisions": {run_id: {"status": "selected"}, missing_id: {"status": "rejected", "reason": "data_gap"}}}
    response = client.post(URL + "/manual", json=body)
    assert response.status_code == 200, response.text
    record = response.json()
    assert record["counts"] == {"total": 2, "observed": 1, "states": {"verified": 1, "missing": 1}}
    assert record["conclusion"]["selected_trial_id"] == run_id
    assert record["trials"][0]["metrics"]["total_return"] == pytest.approx(-.01)
    assert record["trials"][0]["metrics"]["max_drawdown"] == pytest.approx(.1)
    assert record["trials"][0]["run"]["frozen_input"]["members"] == {"verified": 2}
    assert client.post(URL + "/manual", json=body).json()["id"] == record["id"]
    location = URL + "/" + record["id"]
    assert client.get(location + "/verify").json()["source"] == "same"
    for path in (URL, URL + "/studies", location, location + "/export", location + "/results", location + "/verify"):
        response = client.get(path)
        assert response.status_code == 200
        check_no_private_material(response.text)
    assert client.get(location + "/export").headers["content-disposition"].startswith("attachment;")
    assert client.get(location + "/results").json()["trials"][1]["state"] == "missing"

    (directory / "prepared" / "dataset.json").write_text("altered", encoding="utf8")
    changed = client.get(location + "/verify").json()
    assert changed["archive"] == "verified" and changed["source"] == "changed"
    assert changed["trials"][0]["current_state"] == "insufficient"
    assert client.get(location).json() == record
    assert client.post(URL + "/manual", json=body | {"previous_snapshot_id": record["id"]}).status_code == 400
    followup = client.post(URL + "/manual", json={"family_id": MANUAL, "previous_snapshot_id": record["id"]}).json()
    assert followup["previous_sha256"] == record["sha256"]
    assert followup["trials"][0]["decision"] == {"status": "insufficient", "reason": "data_gap"}
    assert client.get(URL + "/" + followup["id"] + "/verify").json()["archive"] == "verified"
    assert client.get(URL + "?limit=1&offset=1").json()["items"][0]["id"] == record["id"]


def test_study_batch_covers_all_experiments_and_tracks_new_source(workspace):
    client, runtime, store, research, revision = workspace
    study_id, draft_id = study_fixture(research, revision)
    blocked_id, _ = study_fixture(research, revision, blocked=True)
    empty_id = research.create_study("Empty", "q", "h", revision, REQUEST)["id"]
    run_id, directory = publish(runtime, store, revision)
    baseline = research.create_experiment(study_id, "Baseline", "control", {}, "baseline")["id"]
    research.attach(baseline, run_id)
    failed_id = research.create_experiment(study_id, "Failure", "test", {}, "failure")["id"]
    failed_run = store.create_run(revision, REQUEST)["id"]
    store.claim_next()
    store.transition(failed_run, "FAILED", error=UNSAFE_TEXT)
    research.attach(failed_id, failed_run)
    pending_id = research.create_experiment(study_id, "Pending", "test", {}, "pending")["id"]
    pending_run = store.create_run(revision, REQUEST)["id"]
    research.attach(pending_id, pending_run)
    # A broken historical attachment remains part of the study snapshot.
    broken = research.create_experiment(study_id, "Missing", "test", {}, "absent")["id"]
    with sqlite3.connect(store.path) as db:
        db.execute("UPDATE research_experiments SET run_id=? WHERE id=?", ("b" * 32, broken))
        db.execute("UPDATE research_studies SET body_json=json_insert(body_json,'$.notes[#]',json(?)) WHERE id=?",
                   (encode({"conclusion": UNSAFE_TEXT, "experiment_ids": [failed_id]}), study_id))

    by_study = {item["family_id"]: item for item in client.post(URL + "/studies", json={}).json()["items"]}
    assert len(by_study) == 3
    assert by_study["study-" + blocked_id]["counts"]["states"] == {"rejected": 1}
    assert by_study["study-" + empty_id]["counts"]["total"] == 0
    first = by_study["study-" + study_id]
    assert first["counts"]["states"] == {"verified": 1, "failed": 1, "pending": 1, "not_run": 1, "missing": 1}
    assert first["counts"]["observed"] == 3
    path = URL + "/" + first["id"]
    record = client.get(path).json()
    assert record["trials"][0]["id"] == draft_id
    assert record["study"]["notes"][0]["experiment_ids"] == [failed_id]
    check_no_private_material(json.dumps(record))

    reviewed = client.post(URL + "/studies/" + study_id, json={
        "previous_snapshot_id": first["id"], "decisions": {baseline: {"status": "selected"}},
    }).json()
    assert reviewed["conclusion"]["selected_trial_id"] == baseline
    same = client.post(URL + "/studies", json={"study_ids": [study_id]}).json()["items"][0]
    assert same["id"] == reviewed["id"]
    store.transition(pending_run, "CANCELLED")
    (directory / "daily_records.csv").unlink()
    added = "c" * 32
    with store.connection() as db:
        db.execute("INSERT INTO research_experiments VALUES (?,?,?,NULL,?,?)",
                   (added, study_id, encode({"label": "New", "reason": "test", "parameters": {}}), "new", now()))
    verification = client.get(path + "/verify").json()
    assert verification["added_trial_ids"] == [added]
    assert {trial["id"]: trial["current_state"] for trial in verification["trials"]}[pending_id] == "cancelled"
    assert client.get(path).json()["trials"][1]["state"] == "verified"
    newest = client.post(URL + "/studies/" + study_id, json={}).json()
    assert newest["counts"]["states"] == {"insufficient": 1, "failed": 1, "cancelled": 1, "not_run": 2, "missing": 1}


def test_read_only_verification_blocks_untrusted_paths_and_snapshot_mutation(workspace, tmp_path):
    client, runtime, store, _, revision = workspace
    run_id, directory = publish(runtime, store, revision)
    external = tmp_path / "external.txt"
    external.write_text(UNSAFE_TEXT, encoding="utf8")
    manifest = directory / "prepared_archive.json"
    spec = json.loads(manifest.read_bytes())
    spec["prepared/../../external.txt"] = sha(external.read_bytes())
    manifest.write_bytes(encode(spec).encode())
    store.register_artifacts(run_id, [{"name": manifest.name, "bytes": manifest.stat().st_size,
                                      "sha256": sha(manifest.read_bytes())}])
    response = client.post(URL + "/manual", json={"family_id": MANUAL, "run_ids": [run_id]})
    record = response.json()
    assert record["trials"][0]["run"]["frozen_input"]["status"] == "invalid"
    assert record["trials"][0]["state"] == "insufficient"
    assert client.post(URL + "/manual", json={"family_id": MANUAL, "run_ids": [str(external)]}).status_code == 400
    bad = client.post(URL + "/manual", json={"family_id": str(external), "run_ids": [UNSAFE_TEXT]})
    check_no_private_material(bad.text)
    assert str(external) not in bad.text
    db_path = runtime.root / "validation" / "experiment-ledger.sqlite3"
    with sqlite3.connect(db_path) as db:
        for sql in ("UPDATE snapshots SET sha256=''", "DELETE FROM snapshots",
                    "INSERT OR REPLACE INTO snapshots SELECT id, family_id, sequence, sha256, '{}' FROM snapshots"):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(sql)
        # Simulate out-of-band damage and assert history does not export the corrupted contents.
        db.execute("DROP TRIGGER snapshots_no_update")
        db.execute("UPDATE snapshots SET body='{}'")
    assert client.get(URL + "/" + record["id"] + "/export").status_code == 409


def test_replay_follows_only_matching_workbench_origin_and_compares_again(workspace):
    client, runtime, store, _, revision = workspace
    original, directory = publish(runtime, store, revision)
    replay_request = dict(REQUEST, data_mode="replay", frozen_source_run_id=original)
    replay, _ = publish(runtime, store, revision, replay_request, replay_origin=original)
    mismatch, _ = publish(runtime, store, revision, dict(replay_request, benchmark="000300.XSHG"), replay_origin=original)
    record = client.post(URL + "/manual", json={"family_id": MANUAL, "run_ids": [replay, mismatch]}).json()
    assert record["trials"][0]["state"] == "verified"
    assert record["trials"][0]["run"]["frozen_input"]["source_run_id"] == original
    assert record["trials"][1]["state"] == "insufficient"
    (directory / "prepared" / "dataset.json").unlink()
    verified = client.get(URL + "/" + record["id"] + "/verify").json()
    assert verified["trials"][0]["current_state"] == "insufficient"


def test_concurrent_manual_append_cannot_overwrite_or_lose_prior_attempts(workspace):
    client, runtime, store, _, revision = workspace
    run_id, _ = publish(runtime, store, revision)
    base = client.post(URL + "/manual", json={"family_id": MANUAL, "run_ids": [run_id]}).json()

    def append(letter):
        return client.post(URL + "/manual", json={"family_id": MANUAL, "previous_snapshot_id": base["id"],
            "unrun": [{"trial_id": letter * 32, "state": "not_run", "reason": "not_planned"}]})

    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(append, ("a", "b")))
    assert sorted(response.status_code for response in responses) == [200, 409]
    assert client.get(URL).json()["total"] == 2
    selected = next(response.json() for response in responses if response.status_code == 200)
    assert selected["counts"]["total"] == 2 and selected["previous_id"] == base["id"]


def test_windows_compatible_fixed_member_hardlink_is_unavailable(workspace, tmp_path):
    client, runtime, store, _, revision = workspace
    run_id, directory = publish(runtime, store, revision)
    target = tmp_path / "outside.csv"
    daily = directory / "daily_records.csv"
    target.write_bytes(daily.read_bytes())
    daily.unlink()
    try:
        Path(daily).hardlink_to(target)
    except OSError as error:
        pytest.skip(f"Hardlinks unavailable: {error}")
    trial = client.post(URL + "/manual", json={"family_id": MANUAL, "run_ids": [run_id]}).json()["trials"][0]
    assert trial["run"]["artifacts"]["daily_records.csv"]["status"] == "unsafe"
    assert trial["metrics"] is None


def test_windows_text_write_expands_crlf_without_accepting_other_strategy_changes(workspace):
    client, runtime, store, _, _ = workspace
    stored_crlf = SOURCE.replace("\n", "\r\n")
    revision = store.save_strategy("CRLF strategy", stored_crlf)["revision_id"]
    variants = (
        stored_crlf.encode(), stored_crlf.replace("\n", "\r\n").encode(), SOURCE.encode(),
    )
    run_ids = [publish(runtime, store, revision, strategy_file=content)[0] for content in variants]
    trials = client.post(URL + "/manual", json={"family_id": MANUAL, "run_ids": run_ids}).json()["trials"]
    assert [trial["state"] for trial in trials] == ["verified", "verified", "insufficient"]
    assert trials[2]["issues"] == ["runtime_strategy_unverified"]


def test_packed_request_schedule_is_verified_without_exposing_its_content(workspace):
    client, runtime, store, _, revision = workspace
    request = dict(REQUEST, extras={"schedule": [UNSAFE_TEXT] * 1500})
    run, _ = publish(runtime, store, revision, request)
    response = client.post(URL + "/manual", json={"family_id": MANUAL, "run_ids": [run]})
    check_no_private_material(response.text)
    record = response.json()
    assert record["trials"][0]["state"] == "verified"
    schedule, = (runtime.root / "run-inputs").iterdir()
    schedule.write_bytes(b"[]")
    checked = client.get(URL + "/" + record["id"] + "/verify").json()["trials"][0]
    assert checked["current_state"] == "insufficient"
    assert "request_unavailable" in checked["current_issues"]


@pytest.mark.parametrize("replay", [False, True])
def test_registered_static_cache_hardlink_is_selectable_and_tampering_blocks_it(workspace, replay):
    client, runtime, store, research, revision = workspace
    original, directory = publish(runtime, store, revision, cached=True)
    dataset = directory / "prepared" / "dataset.json"
    assert dataset.stat().st_nlink >= 2
    run_id = original
    if replay:
        run_id, _ = publish(runtime, store, revision, dict(REQUEST, data_mode="replay", frozen_source_run_id=original),
                            replay_origin=original)
    study_id, experiment_id = study_fixture(research, revision)
    research.attach(experiment_id, run_id)
    try:
        manual = {"family_id": MANUAL, "run_ids": [run_id], "decisions": {run_id: {"status": "selected"}}}
        response = client.post(URL + "/manual", json=manual)
        assert response.status_code == 200, response.text
        record = response.json()
        assert record["trials"][0]["state"] == "verified"
        assert record["trials"][0]["run"]["frozen_input"]["members"] == {"verified": 2}
        first = client.post(URL + "/studies", json={"study_ids": [study_id]}).json()["items"][0]
        assert first["counts"]["states"] == {"verified": 1}
        selection = {"previous_snapshot_id": first["id"], "decisions": {experiment_id: {"status": "selected"}}}
        reviewed = client.post(URL + "/studies/" + study_id, json=selection)
        assert reviewed.json()["conclusion"]["selected_trial_id"] == experiment_id
        dataset.chmod(stat.S_IREAD | stat.S_IWRITE)
        dataset.write_bytes(b"altered")
        dataset.chmod(stat.S_IREAD)
        changed = client.get(URL + "/" + record["id"] + "/verify").json()
        assert changed["trials"][0]["current_state"] == "insufficient"
        assert client.post(URL + "/manual", json=manual | {"previous_snapshot_id": record["id"]}).status_code == 400
        assert client.post(URL + "/studies/" + study_id, json=selection | {
            "previous_snapshot_id": reviewed.json()["id"],
        }).status_code == 400
    finally:
        dataset.chmod(stat.S_IREAD | stat.S_IWRITE)


@pytest.mark.parametrize("tamper", ["external_link", "manifest_disagrees", "manifest_tampered", "archive_tampered"])
def test_static_cache_link_exception_requires_registered_manifests_and_exact_object(workspace, tmp_path, tamper):
    client, runtime, store, _, revision = workspace
    run_id, directory = publish(runtime, store, revision, cached=True)
    dataset = directory / "prepared" / "dataset.json"
    manifest = dataset.with_name("dataset-manifest.json")
    archive = directory / "prepared_archive.json"
    cache_obj, = runtime.root.glob("data-cache/*/" + sha(dataset.read_bytes()))
    try:
        if tamper == "external_link":
            external = tmp_path / "external.json"
            external.write_bytes(dataset.read_bytes())
            dataset.chmod(stat.S_IREAD | stat.S_IWRITE)
            dataset.unlink()
            dataset.hardlink_to(external)
            dataset.chmod(stat.S_IREAD)
            cache_obj.chmod(stat.S_IREAD)
        elif tamper == "archive_tampered":
            archive.write_bytes(archive.read_bytes() + b"\n")
        else:
            manifest.write_bytes(encode({"version": 1, "sha256": "f" * 64}).encode())
            if tamper == "manifest_disagrees":
                member_shas = json.loads(archive.read_bytes())
                member_shas["prepared/dataset-manifest.json"] = sha(manifest.read_bytes())
                archive.write_bytes(encode(member_shas).encode())
                store.register_artifacts(run_id, [{"name": archive.name, "bytes": archive.stat().st_size,
                                                  "sha256": sha(archive.read_bytes())}])
        body = {"family_id": MANUAL, "run_ids": [run_id]}
        record = client.post(URL + "/manual", json=body).json()
        trial = record["trials"][0]
        assert trial["state"] == "insufficient"
        frozen = trial["run"]["frozen_input"]
        if tamper == "archive_tampered":
            assert frozen["status"] == "mismatch"
        else:
            assert frozen["members"]["unsafe"] == 1
        assert client.post(URL + "/manual", json=body | {
            "previous_snapshot_id": record["id"], "decisions": {run_id: {"status": "selected"}},
        }).status_code == 400
    finally:
        dataset.chmod(stat.S_IREAD | stat.S_IWRITE)
        cache_obj.chmod(stat.S_IREAD | stat.S_IWRITE)


@pytest.mark.parametrize(("gate", "planned", "origin", "cash_changed", "differs", "has_notice"), [
    ("pending", None, "automatic", False, [], True),
    ("blocked", None, "declared", False, [], True),
    ("pending", {"securities": ["old"]}, "automatic", False, ["data_requirements"], False),
    ("limited", None, "automatic", False, ["data_requirements"], False),
    ("pending", None, None, False, ["data_requirements"], False),
    ("pending", None, "automatic", True, ["initial_cash"], True),
])
def test_started_draft_plan_completion_is_distinct_from_research_mismatch(
    workspace, monkeypatch, gate, planned, origin, cash_changed, differs, has_notice,
):
    client, runtime, store, research, revision = workspace
    from quantradar2 import research_check

    monkeypatch.setattr(research_check, "assess", lambda *args: {"status": "limited"})
    draft = dict(REQUEST, data_requirements=planned, data_check={"status": gate}, initial_cash=10000)
    study_id = research.create_study("Study", "Question", "Hypothesis", revision, draft)["id"]
    experiment_id = research.create_experiment(study_id, "Baseline", "Control", {}, "baseline")["id"]

    def prepare(request):
        return dict(request, data_requirements={"securities": ["510300.XSHG"], "warmup_bars": 40},
                    data_requirements_origin=origin, data_check={"status": "limited"},
                    initial_cash=20000 if cash_changed else 10000)

    run_id = research.start(experiment_id, prepare)["run_id"]
    publish(runtime, store, revision, queued_id=run_id)
    record = client.post(URL + "/studies/" + study_id, json={}).json()
    trial = record["trials"][0]
    assert trial["run"]["configuration_differences"] == differs
    assert trial.get("notices", []) == (["study_data_plan_completed"] if has_notice else [])
    assert trial["state"] == ("insufficient" if differs else "verified")
    assert ("study_config_differs" in trial["issues"]) == bool(differs)
    export = client.get(URL + "/" + record["id"] + "/results").json()
    assert export["trials"][0].get("notices") == trial.get("notices")
