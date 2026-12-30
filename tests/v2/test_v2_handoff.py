"""Exercise real binds and graceful hand-off without changing Windows tasks."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

import httpx
import pytest

from quantradar2.advisory.store import AdvisoryStore
from scripts.ops import v2_api


def test_abandoned_or_recycled_login_never_closes_boot(tmp_path):
    import psutil

    request = tmp_path / "api-login.request"
    proc = psutil.Process()
    for record in (dict(pid=proc.pid, process_created=proc.create_time() - 1, target="boot"),
                   dict(pid=proc.pid, process_created=proc.create_time(), target="old"),
                   dict(target="boot")):
        request.write_text(json.dumps(record), encoding="ascii")
        assert not v2_api.pending_login(tmp_path, "boot")
    request.write_text(json.dumps(dict(pid=proc.pid, process_created=proc.create_time(), target="boot")))
    assert v2_api.pending_login(tmp_path, "boot")
    assert not v2_api.pending_login(tmp_path, "boot")


def test_preserve_foreign_listener(tmp_path):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        address, port = listener.getsockname()
        with pytest.raises(SystemExit, match="unavailable"):
            v2_api.claim(address, port, tmp_path, "manual")
        with socket.create_connection((address, port), timeout=1):
            pass


def test_boot_hands_off_one_socket_and_one_scheduler(tmp_path):
    root = tmp_path / "runtime"
    store = AdvisoryStore(root, import_legacy=False)
    store.update_portfolio("white-horse-default", {"auto_push_enabled": False})
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    marker = root / "api-process.json"
    env = dict(os.environ, QUANTRADAR2_RUNTIME=str(root), QUANTRADAR2_DATA_CONFIG=str(root / "none"),
               LOCALAPPDATA=str(tmp_path / "local"), PYTHONUTF8="1")
    rootdir = Path(__file__).resolve().parents[2]
    env["PYTHONPATH"] = os.pathsep.join((str(rootdir / "backend"), str(rootdir)))
    processes = []

    def launch(mode):
        command = ("from scripts.ops.v2_api import serve; from quantradar2.runtime import Runtime; "
                   f"serve(Runtime.from_env(), '127.0.0.1', {port}, '{mode}')")
        proc = subprocess.Popen([sys.executable, "-B", "-c", command], env=env, cwd=rootdir,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        processes.append(proc)
        return proc

    def ready(mode):
        with httpx.Client(timeout=2, trust_env=False) as web:
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                if marker.is_file() and json.loads(marker.read_bytes())["mode"] == mode:
                    try:
                        response = web.get(f"http://127.0.0.1:{port}/api/v2/advisory/overview")
                        if response.status_code == 200:
                            return response.json()["scheduler"]
                    except httpx.HTTPError:
                        pass
                time.sleep(.1)
        pytest.fail(f"{mode} did not start")

    try:
        boot = launch("boot")
        assert not ready("boot")["running"]
        login = launch("login")
        assert ready("login")["running"]
        assert boot.wait(timeout=5) == 0
        assert launch("boot").wait(timeout=12) == 0
        assert launch("login").wait(timeout=12) == 0
        assert ready("login")["running"]
        (root / "api-stop.request").write_text(json.loads(marker.read_bytes())["instance"], encoding="ascii")
        assert login.wait(timeout=25) == 0
    finally:
        for proc in processes:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=8)
