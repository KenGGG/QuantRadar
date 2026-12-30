"""Start V2. A boot-only instance yields the socket to the signed-in user."""
import argparse
import json
import os
from pathlib import Path
import socket
import sys
import time
from uuid import uuid4

import psutil

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))


def live_owner(record):
    try:
        return abs(psutil.Process(record["pid"]).create_time() - record["process_created"]) < 0.001
    except (psutil.Error, KeyError, TypeError, ValueError):
        return False


def pending_login(root, instance):
    """Ignore stale requests from timed-out, stopped or recycled login processes."""
    request = root / "api-login.request"
    try:
        record = json.loads(request.read_bytes())
        if record["target"] != instance or not live_owner(record):
            return False
        request.unlink(missing_ok=True)
        return True
    except (OSError, ValueError, TypeError, KeyError):
        return False


def claim(host, port, root, mode):
    """Never stop an unrelated listener or a normal V2 process."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    # On a cold Windows boot a first import may exceed 40 s before the temporary
    # listener can consume a hand-off request. Keep the login launch alive.
    deadline = time.monotonic() + (180 if mode == "login" else 40)
    requested = None
    request = root / "api-login.request"
    while True:
        try:
            sock.bind((host, port))
            sock.listen(16)
            return sock
        except OSError as error:
            if mode == "manual" or time.monotonic() >= deadline:
                sock.close()
                if requested is not None:
                    try:
                        if json.loads(request.read_bytes()) == requested:
                            request.unlink(missing_ok=True)
                    except (OSError, ValueError):
                        pass
                raise SystemExit(f"V2 port {port} is unavailable: {error}") from error
        try:
            owner = json.loads((root / "api-process.json").read_bytes())
            if owner["port"] == port and owner["host"] == host and live_owner(owner):
                if mode == "boot" or owner.get("mode") != "boot":
                    sock.close()
                    return None
                if requested is None or requested["target"] != owner["instance"]:
                    record = dict(target=owner["instance"], pid=os.getpid(),
                                  process_created=psutil.Process().create_time())
                    temp = root / f"api-login-{os.getpid()}.tmp"
                    temp.write_text(json.dumps(record), encoding="ascii")
                    temp.replace(request)
                    requested = record
        except (OSError, psutil.Error, KeyError, ValueError):
            pass  # Another launch may be between bind() and writing its marker.
        time.sleep(0.25)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--startup", choices=("boot", "login"), default="manual")
    mode = parser.parse_args().startup
    if (ROOT / ".git").is_file() and "QUANTRADAR2_BULLETTRADE_SOURCE" not in os.environ:
        import subprocess
        common = subprocess.check_output(
            ["git", "-C", str(ROOT), "rev-parse", "--path-format=absolute", "--git-common-dir"],
            text=True,
        )
        project = Path(common.strip()).parent
        os.environ["QUANTRADAR2_BULLETTRADE_SOURCE"] = str(project.parents[1] / "BulletTrade")
    if mode != "manual":
        # The two existing Windows entries have one fixed installation and data directory.
        os.environ.update(QUANTRADAR2_RUNTIME=str(ROOT / "var/quantradar2"),
                          QUANTRADAR2_DATA_CONFIG=str(ROOT / "var/quantradar2/data-service.env"),
                          QUANTRADAR2_HOST="0.0.0.0", QUANTRADAR2_PORT="7242")
    from quantradar2.runtime import Runtime
    runtime = Runtime.from_env()
    host = os.environ.get("QUANTRADAR2_HOST", "0.0.0.0")
    port = int(os.environ.get("QUANTRADAR2_PORT", "7242"))
    serve(runtime, host, port, mode)


def serve(runtime, host, port, mode):
    logs = runtime.root / "logs" / "api"
    logs.mkdir(parents=True, exist_ok=True)
    os.environ["LOG_DIR"] = str(logs)
    if sys.stdout is None or sys.stderr is None:  # pythonw has no console
        sys.stderr = sys.stdout = (logs / f"startup-{mode}.log").open("a", encoding="utf-8", buffering=1)

    sock = claim(host, port, runtime.root, mode)
    if sock is None:
        return
    with sock:
        instance = uuid4().hex
        marker = runtime.root / "api-process.json"
        tmp = marker.with_suffix(f".{instance}.tmp")
        tmp.write_text(json.dumps(dict(pid=os.getpid(), process_created=psutil.Process().create_time(),
                                       port=port, host=host, mode=mode, instance=instance)), encoding="utf-8")
        tmp.replace(marker)

        import uvicorn
        from quantradar2.api import create_app

        class Server(uvicorn.Server):
            async def on_tick(self, counter):
                if counter % 5 == 0:
                    if mode == "boot" and pending_login(runtime.root, instance):
                        return True
                    request = runtime.root / "api-stop.request"
                    try:
                        if request.read_text(encoding="ascii") == instance:
                            request.unlink(missing_ok=True)
                            return True
                    except (OSError, UnicodeError):
                        pass
                return await super().on_tick(counter)

        # S4U can serve the UI before login. Only the interactive user owns DPAPI and workers.
        app = create_app(runtime, worker=mode != "boot")
        if mode == "boot" and pending_login(runtime.root, instance):
            return
        Server(uvicorn.Config(app, host=host, port=port, log_level="info", access_log=mode == "manual",
                              proxy_headers=False, timeout_graceful_shutdown=20)).run(sockets=[sock])


if __name__ == "__main__":
    main()
