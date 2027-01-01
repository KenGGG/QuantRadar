"""Generate a local White Horse factor cache from an existing frozen run."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys


PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "backend"))

from quantradar2.runtime import Runtime
from quantradar2.validation_white import SAMPLE_RUN_ID, build_cache
from quantradar2.validation_white_replay import WhiteEvidenceError


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    runtime = Runtime.from_env().root
    parser.add_argument("--source-run", type=Path, default=runtime / "runs" / SAMPLE_RUN_ID,
                        help="Existing frozen run directory. It is read only.")
    parser.add_argument("--workpaper", type=Path, action="append", default=[],
                        help="Optional exported advisory warning JSON. Repeat for each archived date.")
    args = parser.parse_args()
    try:
        path, digest, months, warnings = build_cache(args.source_run.resolve(), runtime, args.workpaper)
    except (WhiteEvidenceError, OSError, KeyError, ValueError, TypeError, RuntimeError) as error:
        parser.exit(1, f"白马研究缓存生成失败：{error}\n")
    print(f"{path}\nSHA-256 {digest}\n{months} 个已核对调仓截面，{warnings} 份经过摘要核验的盘后预警底稿")


if __name__ == "__main__":
    main()
