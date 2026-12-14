"""Start an isolated local decision workbench; never restart the regular 7242 service."""
import argparse
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=7258)
    args = parser.parse_args()
    if not (1024 <= args.port <= 65535) or args.port in {7242, 5174, 58621}:
        parser.error("Choose a free port outside the normal services.")
    preview = ROOT / "var" / "decision-preview"
    build = preview / "web"
    if not (build / "v2.html").is_file():
        parser.error("Build first: npm.cmd --prefix frontend run build -- --outDir ../var/decision-preview/web")
    database = preview / "runtime"
    database.mkdir(parents=True, exist_ok=True)
    os.environ["QUANTRADAR2_RUNTIME"] = str(database)
    os.environ["LOG_DIR"] = str(database / "logs")
    os.environ["QUANTRADAR2_DATA_CONFIG"] = str(database / "no-connection.env")
    os.environ["QUANTRADAR2_KRONOS_ROOT"] = str(ROOT / "var" / "kronos")

    import uvicorn
    from quantradar2.api import create_app
    from quantradar2.runtime import Runtime

    # Never point this process at the regular metadata, task queue or QMT credentials.
    app = create_app(Runtime.from_env(), worker=True, ui_build=build)
    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
