"""Checks for the opt-in white-horse factors, archived calendars and strategy."""
from datetime import date
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from quantradar2.auto_plan import resolve_requirements
from quantradar2.hub_sources import digest
from quantradar2.qmt_quarterly import (FEATURES, PROFILE, financial_series, operating_cash,
                                       previous_quarter, book_value)
from quantradar2.qmt_session_archive import archived_calendar
from quantradar2.research_check import assess


SOURCE = Path(__file__).resolve().parents[2] / 'examples/v2/white_horse_rotation.py'


@pytest.fixture
def strategy():
    spec = importlib.util.spec_from_file_location('rotation', SOURCE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_plan_prepares_both_indexes_and_preserves_other_strategies():
    source = SOURCE.read_text(encoding='utf-8')
    plan, _ = resolve_requirements(source, benchmark='000001.XSHG')
    assert plan['financial_profile'] == PROFILE and plan['warmup_bars'] == 220
    assert plan['indexes'] == ['000300.XSHG']
    assert plan['securities'] == ['000001.XSHG', '000300.XSHG']
    assert plan['financial_fields'] == FEATURES
    config = dict(execution_model='daily_open_approximation', frequency='day', benchmark='000001.XSHG')
    check = assess(source, config, plan)
    assert check['status'] == 'limited' and '主板' in check['limitations'][0]
    other, _ = resolve_requirements("get_index_stocks('000300.XSHG'); get_fundamentals(valuation.pb_ratio)")
    assert other['version'] == 1 and 'financial_profile' not in other
    assert 'read_csv' not in source and '.csv' not in source and 'open(' not in source


def test_cash_inflow_must_reconcile_and_is_not_the_mislabeled_slot():
    slots = [0.] * 111
    slots[30], slots[38], slots[39], slots[44] = 214386897209.37, 186215607808.88, 28171289400.49, 18018351950.59
    assert operating_cash(slots) == (slots[30], slots[39])
    slots[39] = slots[44]
    assert np.isnan(operating_cash(slots)).all()
    with pytest.raises(ValueError):
        operating_cash(slots[:-1])


def filings():
    q1, q2 = '2024-03-31', '2024-06-30'
    return [
        ('2023-04-25', 7002, '2023-03-31', (30., 20.)),
        ('2023-08-21', 7002, '2023-06-30', (20., 10.)),
        ('2024-04-25', 7001, q1, (900., 400.)), ('2024-04-25', 7002, q1, (22., 19.)),
        ('2024-04-25', 7003, q1, (50., 8.)), (q1, 7008, q1, (8., 8., 19., 18.)),
        ('2024-08-26', 7001, q2, (1100., 600.)), ('2024-08-27', 7002, q2, (42., 34.)),
        ('2024-08-28', 7003, q2, (130., 17.)), (q2, 7008, q2, (10., 17., 34., 28.)),
        ('2024-08-29', 7004, '2024-06-30', (100.,)),
        ('2024-09-01', 7004, '2024-09-01', (200.,)),
    ]


def test_quarter_alignment_differencing_negative_base_and_effective_capital():
    days = ['2024-08-26', '2024-08-27', '2024-08-28', '2024-08-29', '2024-09-01']
    data = financial_series(filings(), days, [9.] * len(days), [])
    assert np.isnan(data[:2]).all()
    # Q2 net 20, parent 15, adjusted 10 and inflow 80. Prior-year Q2 net -10.
    np.testing.assert_allclose(data[2], [.9, 2., 3., 300., 10., 80., 20240630, 20240828])
    np.testing.assert_allclose(data[3], data[2])
    assert data[-1, 0] == 1.8
    assert previous_quarter('2024-03-31') == '2023-12-31'


def test_future_revisions_and_unreleased_cash_cannot_enter_earlier_dates():
    days = ['2024-08-29', '2024-10-27', '2024-10-28', '2024-10-29']
    other = [
        ('2024-10-27', 7003, '2024-09-30', (300., 37.)),
        ('2024-10-28', 7002, '2024-09-30', (76., 45.)),
        ('2024-10-29', 7001, '2024-09-30', (1200., 800.)),
        ('2024-09-30', 7008, '2024-09-30', (17., 37., 45., 36.)),
        ('2024-11-15', 7001, '2024-06-30', (9000., 9100.)),
    ]
    values = financial_series(filings() + other, days, [9.] * 4, [])
    assert values[1, 6] == 20240630  # isolated early cash report
    assert np.isnan(values[2:]).all()  # incomplete, then missing prior-year quarter
    np.testing.assert_equal(values[:2], financial_series(filings(), days[:2], [9., 9.], []))
    bad = [('2024-08-29', 7008, '2024-06-30', (10., 17., 140., 28.))]
    assert np.isnan(financial_series(filings() + bad, days[:1], [9.], [])).all()


def test_ex_date_changes_only_once_even_when_capital_table_also_updates():
    events = [dict(date='2024-07-12', interest=.4, stock_bonus=0., stock_gift=.2,
                   allot_num=0., allot_price=0.)]
    assert book_value('2024-06-30', 10., '2024-07-11', events, {}) == 10.
    capitals = {'2024-06-30': ('2024-06-30', (100.,)), '2024-07-12': ('2024-07-12', (120.,))}
    assert book_value('2024-06-30', 10., '2024-07-12', events, capitals) == pytest.approx(8.)


def receipt(path, start, end, days):
    data = dict(source='qmt_online', benchmark='000300.SH', start=start, end=end,
                days=days, calendar_sha256=digest(days))
    target = path / (digest(data) + '.json')
    target.write_text(json.dumps(data), encoding='utf8')
    return target


def test_calendar_requires_verified_receipts_and_agreement(tmp_path):
    d1, d2, d3 = '2025-01-02', '2025-01-03', '2025-01-06'
    receipt(tmp_path, d1, d2, [d1, d2])
    assert archived_calendar(tmp_path, tmp_path, d1, d3) is None
    second = receipt(tmp_path, d2, d3, [d2, d3])
    days, evidence = archived_calendar(tmp_path, tmp_path, d1, d3)
    assert days == [d1, d2, d3] and len(evidence) == 2
    second.write_text(second.read_text().replace(d3, '2025-01-07'))
    with pytest.raises(ValueError, match='Corrupt'):
        archived_calendar(tmp_path, tmp_path, d1, d3)


def test_calendar_rejects_conflicting_overlap(tmp_path):
    d1, d2, d3 = '2025-01-02', '2025-01-03', '2025-01-06'
    receipt(tmp_path, d1, d2, [d1, d2])
    receipt(tmp_path, d2, d3, [d3])
    with pytest.raises(ValueError, match='Conflicting'):
        archived_calendar(tmp_path, tmp_path, d1, d3)


def test_temperature_uses_last_five_and_remembers_state(strategy):
    assert strategy.regime([100., 150.] + [101.] * 218, 'warm')[0] == 'cold'
    assert strategy.regime([100., 150.] + [149.] * 218, 'cold')[0] == 'hot'
    assert strategy.regime([100., 150.] + [125.] * 218, 'cold')[0] == 'warm'
    assert strategy.regime([100., 150.] + [115.] * 218, 'cold')[0] == 'cold'
    with pytest.raises(ValueError):
        strategy.regime([100.] * 219, 'warm')


def test_filter_precision_hot_growth_and_missing_fields(strategy):
    frame = pd.DataFrame(dict(code=['A','B','C','D','E'], pb_mrq=[.999, .6, 3.1, 4., .5],
                              quarterly_roe=[4., 3., 4., 4., 5.], quarterly_roa=[3., 1., 2., 5., 1.],
                              quarterly_adjusted_profit=[10.] * 5, quarterly_operating_inflow=[30.] * 4 + [np.nan],
                              quarterly_profit_growth=[9., 3., 21., 20., 1.]))
    assert strategy.rank(frame, 'cold').code.tolist() == ['B']
    assert strategy.rank(frame, 'warm').code.tolist() == ['A', 'B']
    assert strategy.rank(frame, 'hot').code.tolist() == ['C']
    assert strategy.rank(frame, 'cold', 'raw').code.tolist() == ['A', 'B']
    assert strategy.rank(frame, 'warm', 'rounded').code.tolist() == ['B']
    assert strategy.affordable_lot(7.75, 198000) == 25500
    assert strategy.affordable_lot(10., 1005.5) == 0


@pytest.mark.parametrize('strict,expected', [(False, 6), (True, 5)])
def test_retained_sixth_and_cash_limited_order(strategy, strict, expected):
    portfolio = SimpleNamespace(positions={s: SimpleNamespace(total_amount=100) for s in 'ABCF'},
                                available_cash=500000.)
    context = SimpleNamespace(portfolio=portfolio, previous_date=date(2024, 3, 29))
    quote = SimpleNamespace(paused=False, low_limit=9., high_limit=11., last_price=10.)
    strategy.g = SimpleNamespace(strict_five=strict)
    def fill(s, n):
        value = 10.01 * n
        portfolio.available_cash -= value + max(5., value * .00025)
        portfolio.positions[s] = SimpleNamespace(total_amount=n)
    strategy.order = fill
    audit = strategy.trade(context, {s: quote for s in 'ABCDEF'}, list('ABCDEF'))
    assert len(audit['after']) == expected and audit['after']['F'] == 100
    assert audit['cash_after_buys'] >= 0
    if not strict:
        assert 0 < audit['after']['E'] < audit['after']['D'] / 50


def test_limit_up_protection_and_blocked_buy_no_seventh_substitution(strategy):
    portfolio = SimpleNamespace(positions={'X': SimpleNamespace(total_amount=100)}, available_cash=50000.)
    context = SimpleNamespace(portfolio=portfolio, previous_date=date(2024, 3, 29))
    strategy.g = SimpleNamespace(strict_five=False)
    strategy.get_price = lambda *a, **k: pd.DataFrame([dict(close=11., high_limit=11.)])
    quote = SimpleNamespace(paused=False, low_limit=9., high_limit=11., last_price=11.)
    audit = strategy.trade(context, {s: quote for s in 'ABCDEFX'}, list('ABCDEF'))
    assert audit['after'] == {'X': 100} and audit['skipped']['X'] == 'previous_limit_up'
    assert 'F' not in audit['skipped']


def test_subtick_slippage_is_opt_in_and_still_constrained(monkeypatch):
    from quantradar2.compat_engine import JoinQuantBacktestEngine, get_settings
    engine = object.__new__(JoinQuantBacktestEngine)
    monkeypatch.setitem(get_settings().options, 'preserve_simulated_fill_precision', True)
    args = ('600000.XSHG', 7.75775, 7.75, 8.53, 6.98, True)
    assert engine._clamp_simulated_fill(*args) == pytest.approx(7.76)
    engine._quarterly_query_run = True
    assert engine._clamp_simulated_fill(*args) == pytest.approx(7.75775)
    assert engine._clamp_simulated_fill(args[0], 12., 7.75, 7.79, 6.98, True) <= 7.79
