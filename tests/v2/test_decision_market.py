import copy
from datetime import date, timedelta
import gzip
import json

import pytest
from pydantic import ValidationError

from quantradar2.decision_market import (
    INSTRUMENTS, SnapshotError, _bars, generate_signals, load_snapshot,
)
from quantradar2.routes.decision import Budgets


def frames(count=75):
    day = date(2026, 1, 1)
    result = []
    while len(result) < count:
        if day.weekday() < 5:
            bars = {}
            for s in INSTRUMENTS:
                px = 10 + (0.05 * len(result) if s == "510300.SH" else 0)
                bars[s] = dict(open=px, close=px, volume=50000, dividend=0)
            result.append(dict(date=day.isoformat(), bars=bars, issues=[]))
        day += timedelta(days=1)
    return result


def test_monthly_decisions_are_prefix_stable_and_use_prior_history():
    data = frames()
    expected = generate_signals(data)
    selected = [d for d in expected if d["signals"]]
    assert selected[0]["date"] == "2026-02-02"
    assert all(d["signals"][0]["targets"] == {"510300.SH": 0.8} for d in selected)
    assert all(d["signals"][1]["targets"] == {"510300.SH": 0.8} for d in selected)
    assert selected[0]["signals"][2]["targets"] == {"511010.SH": 1.0}
    changed = copy.deepcopy(data)
    for row in changed[33:]:
        row["bars"]["510500.SH"]["close"] *= 1000
    assert expected[:33] == generate_signals(changed)[:33] == generate_signals(data[:33])


def test_dividend_affects_score_only_on_entitlement_date():
    data = frames()
    earlier = generate_signals(data)
    row = next(row for row in data if row["date"] == "2026-03-02")
    row["bars"]["510500.SH"]["dividend"] = 5
    after = generate_signals(data)
    assert earlier[:40] == after[:40]
    assert next(d for d in after if d["date"] == row["date"])["signals"][0]["targets"] == {"510500.SH": 0.8}


def test_empty_input_or_changed_bytes_block_replay(tmp_path):
    with pytest.raises(SnapshotError, match="缺少"):
        load_snapshot(tmp_path)
    from quantradar2.decision_market import CALENDAR
    f = tmp_path / CALENDAR
    f.parent.mkdir(parents=True)
    f.write_text("trade_date\n20260102\n")
    with pytest.raises(SnapshotError, match="校验"):
        load_snapshot(tmp_path)


def test_calendar_mismatch_and_unhandled_share_events_fail_closed():
    dates = [row["date"] for row in frames(25)]
    calendar = ("trade_date\n" + "\n".join(dates)).encode()
    head = ",open,open,open,close,close,close,volume,volume,volume\n," + ",".join(
        list(INSTRUMENTS) * 3
    ) + "\ndate\n"
    def prices(days):
        return gzip.compress((head + "".join(s + ",1,1,1,1,1,1,9,9,9\n" for s in days)).encode())
    parsed = _bars(calendar, prices(dates), b"{}")
    assert len(parsed) == len(dates)
    with pytest.raises(SnapshotError):
        _bars(calendar, prices(dates[1:]), b"{}")
    bad = {dates[0]: [["510300.SH", 0, 2]]}
    with pytest.raises(SnapshotError, match="权益"):
        _bars(calendar, prices(dates), json.dumps(bad).encode())


@pytest.mark.parametrize("extra", [
    {"trend": 1}, {"bond": -1}, {"bond": True}, {"rotation": "0.4"},
    {"bond": float("nan")}, {"bond": float("inf")}, {"x": 0},
])
def test_reject_unsupported_budgets(extra):
    with pytest.raises(ValidationError):
        Budgets.model_validate({"rotation": .7, "trend": 0, "bond": .3, **extra})
