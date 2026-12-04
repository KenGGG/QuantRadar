import hashlib
import json
import zipfile
from pathlib import Path

import pytest

from quantradar2.exports import prepared_download


def test_on_demand_archive_verifies_bytes_and_removes_temporary_file(tmp_path):
    source = tmp_path/"prepared"/"data.json"
    source.parent.mkdir()
    source.write_bytes(b"frozen")
    manifest = json.dumps({"prepared/data.json": hashlib.sha256(b"frozen").hexdigest()}).encode()
    (tmp_path/"prepared_archive.json").write_bytes(manifest)
    digest = hashlib.sha256(manifest).hexdigest()
    response = prepared_download(tmp_path, digest)
    try:
        with zipfile.ZipFile(response.path) as archive:
            assert archive.read("prepared/data.json") == b"frozen"
    finally:
        response.background.func(*response.background.args, **response.background.kwargs)
    assert not Path(response.path).exists()
    source.write_bytes(b"changed")
    with pytest.raises(ValueError, match="member checksum mismatch"):
        prepared_download(tmp_path, digest)


def test_registered_archive_download_works_without_visiting_workbench(tmp_path):
    from fastapi.testclient import TestClient
    from quantradar2.api import create_app
    from quantradar2.runtime import Runtime

    runtime = Runtime(tmp_path, tmp_path/"none.env")
    app = create_app(runtime, worker=False)
    store = app.state.store
    strategy = store.save_strategy("export", "pass")
    run = store.create_run(strategy["revision_id"], {})
    directory = runtime.run_dir(run["id"])
    frozen = directory/"prepared"/"daily.csv"
    frozen.parent.mkdir(parents=True)
    frozen.write_bytes(b"date,value")
    manifest = json.dumps({"prepared/daily.csv": hashlib.sha256(frozen.read_bytes()).hexdigest()}).encode()
    (directory/"prepared_archive.json").write_bytes(manifest)
    store.register_artifacts(run["id"], [{"name":"prepared_archive.json",
        "bytes":len(manifest), "sha256":hashlib.sha256(manifest).hexdigest()}])
    import io
    with TestClient(app) as client:
        result = client.get("/api/v2/runs/"+run["id"]+"/artifacts/frozen_data.zip")
        assert result.status_code == 200
        with zipfile.ZipFile(io.BytesIO(result.content)) as archive:
            assert archive.read("prepared/daily.csv") == frozen.read_bytes()
    assert not (directory/"frozen_data.zip").exists()
