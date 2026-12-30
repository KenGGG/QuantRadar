"""Check decision boundaries using synthetic data with no QMT installation."""

from pathlib import Path
from runpy import run_path

import pandas as pd
import pytest

review = run_path(str(Path(__file__).resolve().parents[2] / "scripts/after_close/review.py"))


def test_group_demo_separates_the_plan_from_future_paper_fills():
    html = (Path(__file__).resolve().parents[2] / "scripts/after_close/preview.html").read_text(encoding="utf8")
    cards = {
        part.split('"', 1)[0]: part.split("</article>", 1)[0]
        for part in html.split('<article class="')[1:]
    }
    assert set(cards) == {"idle", "plan", "check", "alert"}
    assert all("模拟仓" in card and "白马冷热切换" in card for card in cards.values())
    assert "17,200 股" in cards["idle"] and "17,200 股" in cards["plan"]
    assert "603893.SH" in cards["plan"] and "603893.SH" in cards["check"]
    for value in ("3,000 股", "28.5714 元", "178.1780 元"):
        assert value in cards["check"] and value not in cards["plan"]
    assert ".SZ" not in cards["alert"] and ".SH" not in cards["alert"]
    assert "<script" not in html and "<form" not in html


def test_sessions_across_year_keep_initial_entry_separate():
    dates = ["2026-12-28", "2026-12-29", "2026-12-30", "2026-12-31", "2027-01-04", "2027-01-05"]
    assert list(review["reviews"](dates)) == [("2026-12-28", "2026-12-29"), ("2026-12-31", "2027-01-04")]
    with pytest.raises(ValueError):
        list(review["reviews"](dates + dates[-1:]))


def test_temperature_preserves_memory():
    regime = review["regime"]
    mixed = [100, 110] + [105] * 218
    assert regime(mixed, "cold") == "cold"
    assert regime(mixed, "hot") == "hot"
    assert regime(mixed[:-5] + [100] * 5, "hot") == "cold"
    assert regime(mixed[:-5] + [110] * 5, "cold") == "hot"
    assert regime([100] * 160 + [125] * 55 + [113] * 5, "cold") == "warm"
    with pytest.raises(ValueError):
        regime(mixed[:-1], "warm")
    with pytest.raises(ValueError):
        regime(mixed[:-1] + [float("nan")], "warm")


def test_only_published_facts_and_pinned_pb_rule():
    common = {
        "publication_date": 20261022,
        "quarterly_adjusted_profit": 10,
        "quarterly_operating_inflow": 30,
        "quarterly_roe": 5,
        "quarterly_profit_growth": 25,
        "quarterly_roa": 1,
    }
    data = pd.DataFrame(
        [dict(common, code=k, pb_mrq=pb) for k, pb in [("C", 0.996), ("B", 0.8), ("A", 0.8), ("D", 3.5)]]
    )
    rank = review["shortlist"]
    assert rank(data, "cold", "2026-11-30") == ["A", "B"]
    assert rank(data, "warm", "2026-11-30") == ["A", "B", "C"]
    assert rank(data, "hot", "2026-11-30") == ["D"]
    with pytest.raises(ValueError, match="Future publication"):
        rank(data, "warm", "2026-10-21")


def test_sixth_rank_and_previous_limit_protection():
    plan = review["preview"]({"A", "F", "G", "H"}, list("ABCDEF"), {"G"})
    assert plan["exits"] == ["H"]
    assert plan["keep"] == ["A", "F", "G"]
    assert plan["watch"] == ["B", "C", "D", "E"]
    assert plan["slots"] == 2 and plan["confirm_limit"]
    full = review["preview"](set("ABCDF"), list("ABCDEF"), set())
    assert not full["watch"] and not full["exits"]


def test_no_fill_is_not_an_executed_purchase():
    row = {
        "execution": "2024-10-08",
        "before": ["A"],
        "after": ["B"],
        "preview": {"watch": ["B", "C"], "exits": ["A"]},
    }
    assert review["compare_changes"]([row]) == [{"execution": "2024-10-08", "buys": ["C"], "exits": []}]


def test_fills_cannot_appear_on_non_review_days(tmp_path):
    file = tmp_path / "trades.csv"
    ledger = "时间,方向,标的\n2026-06-01 09:31,买入,B\n2026-06-01 09:31,卖出,A\n"
    file.write_text(ledger, encoding="utf-8")
    rows = [{"execution": "2026-06-01", "before": ["A"], "after": ["B"]}]
    assert review["verify_fills"](file, rows) == {"entries": 1, "exits": 1}
    file.write_text(ledger + "2026-06-02 09:31,买入,C\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Unexpected fills"):
        review["verify_fills"](file, rows)
