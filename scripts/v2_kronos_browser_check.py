"""Compatibility entry point for scripts/research/kronos/v2_kronos_browser_check.py."""
import runpy
from pathlib import Path

if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).parent / "research/kronos/v2_kronos_browser_check.py"), run_name="__main__")
