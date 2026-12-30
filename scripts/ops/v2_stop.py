"""Stop only the recorded V2 API. Data service and QMT remain separate."""
import json
import os
from pathlib import Path
import psutil

ROOT = Path(__file__).resolve().parents[2]


def stop(root):
    info = json.loads((root / "api-process.json").read_bytes())
    try:
        process = psutil.Process(info["pid"])
    except psutil.NoSuchProcess:
        raise SystemExit("V2 API is already stopped") from None
    if abs(process.create_time() - info["process_created"]) > 0.001:
        raise SystemExit("PID identity mismatch; no process stopped")
    if not any(Path(arg).name == "v2_api.py" for arg in process.cmdline()):
        raise SystemExit("Command identity mismatch; no process stopped")
    if info.get("instance"):
        (root / "api-stop.request").write_text(info["instance"], encoding="ascii")
        process.wait(180)
    else:  # Compatibility with pre-handoff installations.
        process.terminate()
        process.wait(5)
    print("V2 API stopped.")


if __name__ == "__main__":
    stop(Path(os.environ.get("QUANTRADAR2_RUNTIME", ROOT / "var/quantradar2")).resolve())
