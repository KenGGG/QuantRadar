"""Compatibility entry point for scripts/research/small_three/v2_small_three_evaluation_browser.py."""
import runpy
from pathlib import Path

if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).parent / "research/small_three/v2_small_three_evaluation_browser.py"), run_name="__main__")
