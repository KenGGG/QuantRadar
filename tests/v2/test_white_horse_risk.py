"""Closed-form, broker-free cases for the White Horse risk experiment."""

import sys
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.white_horse_long.sim import Case, Research, metrics
from scripts.white_horse_risk.audit import check, events, future, loss_path, worst
from scripts.white_horse_risk.engine import Engine, Position
from scripts.white_horse_risk.rules import INDEX, Execution, Rule
from scripts.white_horse_risk.uncertainty import path_stats, sample_paths


def panel():
    a = 280
    day = date(2019, 12, 31)
    before = []
    while len(before) <= a:
        if day.weekday() < 5:
            before.append(day)
        day -= timedelta(days=1)
    day = date(2020, 1, 1)
    days = before[::-1]
    while len(days) < 500:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    t = len(days)
    p = SimpleNamespace(
        start=a,
        days=np.array([str(d) for d in days]),
        codes=np.array([f"60000{j}.SH" for j in range(7)]),
        month=np.array([d.year * 12 + d.month - 1 for d in days]),
        day=np.array([d.day for d in days]),
        ordinal=np.array([d.toordinal() for d in days]),
        csi=np.full(t, 100.0),
    )
    shape = (t, 7)
    p.opening = np.full(shape, 10.0)
    p.close = p.opening.copy()
    p.fin = np.zeros((*shape, 8))
    p.fin[:, :, :6] = [0.75, 5.0, 5.0, 10.0, 100.0, 400.0]
    p.fin[:, :, 1] = np.arange(7, 0, -1)
    for k in ["buy", "sell", "pool", "valid"]:
        setattr(p, k, np.ones(shape, bool))
    for k in ["action", "paused"]:
        setattr(p, k, np.zeros(shape, bool))
    p.dividends = np.zeros(shape)
    p.split = np.ones(shape)
    p.allot = np.zeros(shape)
    p.volume = np.full(shape, 1.0e7)
    return p


def simulate(p, k="half12", duration=12, **kw):
    rule = INDEX[k] if isinstance(k, str) else k
    r = Engine(p).run(p.start, p.start + duration, rule, ex=Execution(**kw), detail=True)
    assert check(r) < 1.0e-6
    return r


@pytest.mark.parametrize("k", ["hold", "eq100", "cap20", "half12", "loss5"])
def test_no_spurious_exits_when_prices_are_flat(k):
    p = panel()
    r = simulate(p, k, 100)
    assert not r.stops and not r.pending
    if k != "cap20":
        base = Research(p).run(Case(size="equal" if k == "eq100" else "strict"), p.start, p.start + 100)
        assert np.array_equal(base.nav, r.nav)


def test_close_then_next_open_one_half_only():
    p = panel()
    t = p.start + 1
    p.close[t:, 0] = 8.0
    p.opening[t + 1 :, 0] = 7.0
    r = simulate(p)
    assert len(r.stops) == 1
    e = r.stops[0]
    assert e["signal"] == t and e["t"] == t + 1
    assert e["fill"] == pytest.approx(6.993)
    assert e["exit_ret"] < -30
    assert e["qty"] == r.positions[0][0] // 200 * 100
    assert r.positions[-1][0] == r.positions[0][0] - e["qty"]


def test_paused_and_blocked_retry_even_if_price_rebounds():
    p = panel()
    t = p.start + 2
    p.close[t : t + 2, 0] = 8.0
    p.paused[t, 0] = True
    p.sell[t + 2 : t + 5, 0] = False
    r = simulate(p, "loss12")
    e = r.stops[0]
    assert (e["signal"], e["blocked"], e["t"]) == (t + 1, 3, t + 5)
    assert 0 not in r.positions[-1]
    assert simulate(p, "loss12", 4).pending[0]["signal"] == t + 1


def test_same_open_rank_exit_takes_priority_and_retained_stop_is_not_refilled():
    p = panel()
    t = int(np.flatnonzero(p.days == "2020-02-03")[0])
    p.close[t - 1, 0:2] = 8
    p.valid[t, 0] = False
    r = simulate(p, "loss12", duration=t - p.start + 1)
    assert r.overlap == 1 and len(r.stops) == 1
    assert [(j, why) for day, j, n, _, _, why in r.orders if n < 0 and day == t] == [
        (0, "rank"),
        (1, "stop"),
    ]
    assert len(r.positions[-1]) == 4 and 1 not in r.positions[-1]
    assert r.level[-1, 5] >= r.stops[0]["net"] - 1.0e-7


def test_half_does_not_top_up_by_accident():
    p = panel()
    t = p.start + 1
    p.close[t + 1 :, 0] = p.opening[t + 1 :, 0] = 8.0
    r = simulate(p, Rule("eq", "test", "", loss=12, half=True, equal=100), duration=70)
    assert len(r.stops) == 1
    assert all(n <= 0 or d == t or j != 0 for d, j, n, _, _, _ in r.orders)


def test_streak_starts_after_entry_skips_pauses_and_resets_on_flat():
    p = panel()
    t = p.start + 1
    p.close[t : t + 8, 0] = [9.9, 9.8, 9.7, 9.7, 9.6, 9.0, 9.4, 9.3]
    p.paused[t + 5, 0] = True
    r = simulate(p, "down3")
    assert r.stops[0]["signal"] == t + 7
    assert r.stops[0]["streak_loss"] == pytest.approx(100 * (1 - 9.3 / 9.7))
    q = simulate(p, "down3", count_entry=True)
    assert q.stops[0]["signal"] == t + 2


def test_price_run_is_not_loss_since_purchase():
    p = panel()
    a = p.start
    p.close[a + 1 : a + 5, 0] = [12.0, 11.7, 11.5, 11.1]
    a_rule = Rule("x", "x", "", streak=3, run_loss=5)
    r = simulate(p, a_rule)
    assert r.stops[0]["streak_loss"] == pytest.approx(7.5)
    assert r.stops[0]["trigger_ret"] > 0 and not simulate(p, "both3_5").stops


def test_dividend_and_split_are_not_price_crashes():
    p = panel()
    t = p.start + 2
    p.action[t, 0] = True
    p.dividends[t, 0] = 1
    p.split[t, 0] = 2
    p.opening[t:, 0] = p.close[t:, 0] = 4.5
    r = simulate(p, "loss5")
    assert not r.stops and r.positions[-1][0] == 2 * r.positions[0][0]
    assert future(r, 0, t - 1, t + 3) == pytest.approx(0.0)
    assert not simulate(p, "trail5").stops
    assert simulate(p, "loss5", dividend_tax=1.0).stops[0]["signal"] == t


def test_odd_lot_after_split_rounds_incremental_buy():
    p = panel()
    a = p.start
    p.split[a + 2, 0] = 1.3
    p.action[a + 2, 0] = True
    p.opening[a + 2 :, 0] = p.close[a + 2 :, 0] = 6.0
    r = simulate(p, "eq100", duration=35)
    assert r.positions[1][0] % 100
    assert all(n % 100 == 0 for _, _, n, *_ in r.orders if n > 0)


def test_followup_review_reentry_and_new_stop_allowed():
    p = panel()
    t = p.start + 2
    p.close[t:, 0] = 8
    r = simulate(p, "loss12", duration=40)
    assert len(r.stops) == 2 and r.stops[1]["entry"] > r.stops[0]["t"]
    q = simulate(p, "loss12", duration=40, cooldown=25)
    assert len(q.stops) == 1


def test_delayed_entry_signal_and_close_confirmation():
    p = panel()
    a = p.start
    p.close[a + 1 : a + 3, 0] = 8
    r = simulate(p, confirm=2, stop_lag=2)
    assert r.stops[0]["t"] == a + 5
    assert not simulate(p, confirm=3).stops


def test_trail_tracks_close_not_intraday_or_cost():
    p = panel()
    a = p.start
    p.close[a + 1 : a + 4, 0] = [12.0, 15.0, 13.0]
    r = simulate(p, "trail12")
    e = r.stops[0]
    assert e["peak_day"] == a + 2 and e["signal"] == a + 3 and e["trigger_ret"] > 0
    assert not simulate(p, "loss12").stops


def test_weighing_after_partial_sale():
    h = Position(1000, 30, 10000, payouts=500)
    mark = h.value(7.8)
    h.reduce(500)
    assert h.value(7.8) == pytest.approx(mark)
    with pytest.raises(ValueError):
        h.reduce(500)


def test_account_drawdown_switch_lag_and_recovery():
    p = panel()
    t = p.start + 1
    p.close[t, :] = 8.8
    p.opening[t + 1, :] = 8.8
    p.close[t + 1, :] = 11.9
    r = simulate(p, "dd8")
    assert r.flips[0]["at"] == t + 1 and r.flips[0]["reduce"]
    assert not r.flips[1]["reduce"] and r.flips[1]["at"] == t + 2
    assert r.level[2, 5] > 400000


def test_future_changes_do_not_move_past_orders_or_vol_targets():
    p = panel()
    a = p.start
    p.close[a + 1 : a + 151] = np.array([8.0, 12.0] * 75)[:, None]
    s = Engine(p)
    r = s.run(a, a + 150, INDEX["target15"], detail=True)
    q = simulate(p, "half12", duration=150)
    cutoff = a + 98
    p.close[cutoff:] = 100
    p.fin[cutoff:] = 0
    for k, old in [("target15", r), ("half12", q)]:
        other = simulate(p, k, duration=150)
        assert np.array_equal(old.nav[:98], other.nav[:98])
        assert [x for x in old.orders if x[0] < cutoff] == [x for x in other.orders if x[0] < cutoff]
    assert r.level[95, 5] > 500000


def test_calendar_placebo_and_yearly_freeze_do_not_change_observed_mode():
    p = panel()
    t = p.start + 1
    p.close[t, 0] = 8
    r = Engine(p)
    a, b = t - 1, t + 8
    one = r.run(a, b, INDEX["half12"])
    assert np.array_equal(one.nav, r.run(a, b, INDEX["half12"], prescribed={(t, 0)}).nav)
    assert np.array_equal(one.nav, r.run(a, b, INDEX["half12"], annual_limits={2020: 12}).nav)
    assert np.array_equal(r.run(a, b).nav, r.run(a, b, INDEX["half12"], annual_limits={2020: 0}).nav)


def test_missed_rebound_and_daily_loss_accounting():
    p = panel()
    t = p.start + 1
    p.close[t, 0] = 8
    p.opening[t + 1, 0] = 7
    r = simulate(p)
    e = next(events(r))
    assert e["after5"] == pytest.approx((10 / 7 - 1) * 100)
    assert e["next_ret"] is None
    pnl = loss_path(r, *worst(r))
    assert pnl["change"] == pytest.approx(r.stats()["dd"])
    assert sum(x["points"] for x in pnl["stocks"]) == pytest.approx(pnl["change"])


def test_paired_paths_preserve_first_day_loss_and_ties():
    nav = np.array([1.0, 0.75, 0.8, 0.6, 0.9])
    x = metrics(nav)
    ret, dd = path_stats(np.diff(np.log(nav))[None, :])
    assert ret[0] == pytest.approx(x["cagr"]) and dd[0] == pytest.approx(-40.0)
    v = sample_paths(dict(hold=nav, clone=nav), block=2, n=90)
    assert v["clone"]["ann_hi"] == v["clone"]["dd_lo"] == 0
    assert not v["clone"]["both"]


def test_invalid_settings_rejected():
    p = panel()
    with pytest.raises(ValueError):
        simulate(p, cost=-1)
    with pytest.raises(ValueError):
        simulate(p, confirm=0)
    with pytest.raises(ValueError):
        simulate(p, Rule("x", "x", "", half=True))
    with pytest.raises(ValueError):
        simulate(p, Rule("x", "x", "", loss=10, equal=70))


def test_intraday_low_retracement_and_no_entry_day_sales():
    from scripts.white_horse_risk.intraday import scenario

    p = panel()
    a = p.start
    low = p.close.copy()
    low[a + 1, 0] = 8.5
    low[a + 2, 1] = 8.6
    rule = INDEX["half12"]
    s = Engine(p)
    r = s.run(a, a + 5, rule, trigger_lows=low, detail=True)
    assert check(r) < 1e-6 and len(r.stops) == 2
    assert not s.run(a, a + 5, rule).stops
    x, log = scenario(s, low, a, a + 5, rule, "conditional")
    assert x["signals"] == x["recovered"] == 2
    assert log[0]["at_entry"] and not log[0]["intraday"] and log[0]["sold"] == p.days[a + 2]
    assert log[1]["intraday"] and log[1]["sold"] == p.days[a + 2]
    y, delayed = scenario(s, low, a, a + 5, rule, "low_next")
    assert delayed[1]["sold"] == p.days[a + 3] and y["intraday"] == 0
    assert y["dd"] == pytest.approx(r.stats()["dd"])


def test_open_gap_is_not_filled_at_higher_threshold_and_limit_retries():
    from scripts.white_horse_risk.intraday import scenario

    p = panel()
    a = p.start
    p.opening[a + 2, :2] = 7.5
    p.sell[a + 2, 1] = False
    low = np.minimum(p.close, p.opening)
    r, log = scenario(Engine(p), low, a, a + 5, INDEX["loss12"], "conditional")
    assert r["gap"] == 2 and log[0]["price"] == pytest.approx(7.5 * 0.999)
    assert log[1]["sold"] == p.days[a + 3] and not log[1]["intraday"]


def test_low_trigger_rejects_bad_data_and_unrelated_rules():
    from scripts.white_horse_risk.intraday import scenario, trigger

    p = panel()
    a = p.start
    bad = p.close.copy()
    bad[a + 1, 0] = float("nan")
    assert trigger(10000, 200, 2000, 12) == 4.3
    with pytest.raises(ValueError):
        scenario(Engine(p), bad, a, a + 5, INDEX["loss5"], "low_next")
    with pytest.raises(ValueError):
        Engine(p).run(a, a + 5, INDEX["down5"], trigger_lows=p.close)
