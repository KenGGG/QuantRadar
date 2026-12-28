"""Calendar boundaries, order sizing and native-engine comparability."""
import ast
from datetime import date, datetime
from types import SimpleNamespace as Obj

import pandas as pd
import pytest

from quantradar2.auto_plan import resolve_requirements
from scripts.v2_white_horse_frequency import CASES, DIAGNOSTIC, OMITTED, source_for
from scripts.v2_white_horse_frequency_report import expected_days


def module(case):
    m = type('Strategy', (), {})()
    exec(compile(source_for(case), case + '.py', 'exec'), m.__dict__)
    return m


def test_week_diff_is_only_the_schedule_and_documentation():
    src = source_for('weekly')
    adjusted = src.replace('today.isocalendar()[:2] == asof.isocalendar()[:2]', 'today.month == asof.month')
    for s in [src, source_for('monthly_equal'), source_for('weekly_equal')]:
        plan, _ = resolve_requirements(s, benchmark='000001.XSHG')
        assert plan['warmup_bars'] == 220
        assert plan['indexes'] == ['000300.XSHG']
        assert plan['financial_profile'] == 'main_board_quarterly'
        assert not any(t in s for t in ['read_csv', '.csv', 'open('])
    assert [ast.dump(node) for node in ast.parse(adjusted).body[1:]] == [
        ast.dump(node) for node in ast.parse(source_for('monthly')).body[1:]]


@pytest.mark.parametrize('name', CASES)
def test_review_matches_calendar_and_only_uses_previous_session(name):
    m = module(name)
    m.g = Obj(sessions=0)
    observed = []
    # Friday inception, midweek year boundary, holiday Monday, missing full week.
    days = ['2024-12-27', '2024-12-30', '2024-12-31', '2025-01-02', '2025-01-03',
            '2025-01-07', '2025-01-08', '2025-01-09', '2025-01-10', '2025-01-20',
            '2025-01-22', '2025-01-24', '2025-02-05', '2025-02-06', '2025-02-07']

    class StopAfterCutoff(Exception):
        pass

    def quote(code, end_date, count, **kwargs):
        assert code == '000300.XSHG' and count == 220
        assert end_date == ctx.previous_date
        observed.append(ctx.current_dt.date().isoformat())
        raise StopAfterCutoff

    m.get_price = quote
    for i, day in enumerate(days):
        ctx = Obj(current_dt=datetime.fromisoformat(day),
                  previous_date=date.fromisoformat(days[i-1] if i else '2024-12-26'))
        try:
            m.rebalance(ctx)
        except StopAfterCutoff:
            pass
    schedule = name.removeprefix('omit_').split('_')[0]
    assert observed == expected_days(days, schedule)
    if schedule == 'weekly':
        assert observed == ['2024-12-30', '2025-01-07', '2025-01-20', '2025-02-05']
    if schedule == 'monthly':
        assert observed == ['2024-12-30', '2025-01-02', '2025-02-05']
    assert (OMITTED in source_for(name)) == (name in DIAGNOSTIC)


def test_different_year_with_same_iso_week_number():
    m = module('weekly')
    m.g = Obj(sessions=2)

    def quote(*args, **kwargs):
        raise LookupError('new year')

    m.get_price = quote
    with pytest.raises(LookupError, match='new year'):
        m.rebalance(Obj(current_dt=datetime(2024, 12, 30), previous_date=date(2024, 1, 5)))
    assert expected_days(['2024-01-04', '2024-01-05', '2024-01-08'], 'weekly') == ['2024-01-05', '2024-01-08']


@pytest.mark.parametrize('case', ['monthly_equal', 'weekly_equal'])
def test_equal_weight_trims_tops_up_and_keeps_sixth_place(case):
    m = module(case)
    pf = Obj(positions={s: Obj(total_amount=n) for s, n in zip('ABCFX', (35000, 5000, 20000, 15000, 20000))},
             available_cash=50000.)
    ctx = Obj(portfolio=pf, previous_date=date(2024, 12, 27))
    quotes = {s: Obj(last_price=10., paused=False, high_limit=11., low_limit=9.) for s in 'ABCDEFX'}
    m.get_price = lambda *a, **k: pd.DataFrame([{'close': 10., 'high_limit': 11.}])
    trades = []

    def fill(s, n):
        assert n % 100 == 0
        position = pf.positions.setdefault(s, Obj(total_amount=0))
        position.total_amount += n
        value = n * (10.01 if n > 0 else 9.99)
        pf.available_cash -= value + max(5, abs(value) * .00025) + max(0., -value * .001)
        assert position.total_amount >= 0 and pf.available_cash >= 0
        trades.append((s, n))

    m.order_target = lambda s, q: fill(s, q - pf.positions[s].total_amount)
    m.order = fill
    audit = m.trade(ctx, quotes, list('ABCDEF'))
    assert audit['budget'] == 198000.
    assert audit['after'] == {s: 19700 for s in 'ABCDF'}
    assert ('X', -20000) in trades and ('E', 19700) not in trades
    assert [s for s, n in trades if n > 0] == ['B', 'D', 'F']


def test_equal_weight_preserves_limit_protection_and_does_not_buy_a_sixth():
    m = module('weekly_equal')
    pf = Obj(positions={s: Obj(total_amount=20000) for s in 'ABCDX'}, available_cash=0.)
    ctx = Obj(portfolio=pf, previous_date=date(2024, 12, 27))
    q = Obj(last_price=10., paused=False, high_limit=11., low_limit=9.)
    m.get_price = lambda *a, **k: pd.DataFrame([{'close': 11., 'high_limit': 11.}])
    audit = m.trade(ctx, {s: q for s in 'ABCDEFX'}, list('ABCDEF'))
    assert set(audit['after']) == set('ABCDX')
    assert audit['skipped']['X'] == 'previous_limit_up'
