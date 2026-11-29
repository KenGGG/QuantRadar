"""Keep native dependency test logs inside the current runtime directory."""
import os
from pathlib import Path
os.environ.setdefault("LOG_DIR",str(Path(__file__).resolve().parents[2]/"var/quantradar2/logs"))


import pytest

# Explicit fast suite. New modules default to integration until classified.
UNIT_MODULES = {"test_storage", "test_hmm_study", "test_pattern_progress", "test_pattern_execution", "test_etf_three_factor", "test_hmm_accounts", "test_fund_adjustment", "test_auto_plan"}
SLOW_MODULES = {"test_hmm_reproduction", "test_manager", "test_runner"}


def pytest_collection_modifyitems(items):
    for item in items:
        module = item.path.stem
        item.add_marker(pytest.mark.unit if module in UNIT_MODULES else pytest.mark.integration)
        if module in SLOW_MODULES:
            item.add_marker(pytest.mark.slow)
