"""Compatibility entry point for scripts/ops/v2_stop.py."""
import runpy
from pathlib import Path

if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).parent / "ops/v2_stop.py"), run_name="__main__")
