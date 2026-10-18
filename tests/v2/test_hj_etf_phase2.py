"""Causal order timing, resource conflicts and stop/expiry edge cases."""
import importlib.util
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def strategy():
    spec = importlib.util.spec_from_file_location('hj_strategy', ROOT / 'examples/v2/hj_etf_phase2.py')
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    module.orders = []
    module.order_target_value = lambda s, v: module.orders.append(('buy', v))
    module.order_target = lambda s, v: module.orders.append(('sell', v))
    module.log = SimpleNamespace(info=lambda *a: None)
    return module


def context(mode='signal', held=False):
    sessions = [str(d.date()) for d in pd.bdate_range('2026-01-01', periods=90)]
    pos = SimpleNamespace(total_amount=100, avg_cost=10.)
    return SimpleNamespace(params={'mode': mode, 'threshold': 2., 'cooldown': 60, 'horizon': 20,
                                   'stop': 0., 'allocation': .99, 'entry_dates': []},
        sessions=sessions, current_dt=datetime.fromisoformat(sessions[0] + 'T09:30:00'),
        last_signal=-100000, entry_index=None, exit_pending=False, buy_pending=False,
        portfolio=SimpleNamespace(available_cash=500., positions={'510500.XSHG': pos} if held else {}))


def at(ctx, i, time='09:30:00'):
    ctx.current_dt = datetime.fromisoformat(ctx.sessions[i] + 'T' + time)


def test_morning_signal_uses_only_prior_money_and_reserves_cash(strategy):
    ctx = context()
    calls = []
    def history(*args, **kwargs):
        calls.append((args, kwargs))
        return pd.DataFrame({'money': [100.] * 20 + [200.]})
    strategy.attribute_history = history
    strategy.open_session(ctx)
    assert strategy.orders == [('buy', 495.)]
    assert calls[0][0][1] == 21
    assert calls[0][1]['fq'] == 'none'


def test_signal_cooldown_is_independent_of_holding_or_stop(strategy):
    ctx = context(held=True)
    strategy.attribute_history = lambda *a, **k: pd.DataFrame({'money': [100.] * 20 + [300.]})
    strategy.open_session(ctx)
    assert strategy.orders == []
    assert ctx.last_signal == -1
    ctx.portfolio.positions = {}
    at(ctx, 60); strategy.open_session(ctx)
    assert strategy.orders == []
    at(ctx, 61); strategy.open_session(ctx)
    assert strategy.orders == [('buy', 495.)]


def test_expiry_counts_entry_as_first_day_and_retries_partial_sale(strategy):
    ctx = context(held=True)
    at(ctx, 0, '15:00:00'); strategy.close_session(ctx)
    at(ctx, 18, '15:00:00'); strategy.close_session(ctx)
    assert strategy.orders == []
    at(ctx, 19, '15:00:00'); strategy.close_session(ctx)
    assert strategy.orders == [('sell', 0)]
    at(ctx, 20); strategy.open_session(ctx)
    assert strategy.orders == [('sell', 0), ('sell', 0)]


def test_stop_confirms_at_close_and_executes_next_open(strategy):
    ctx = context(held=True); ctx.params['stop'] = .08
    strategy.get_price = lambda *a, **k: pd.DataFrame({'close': [9.1]})
    at(ctx, 1, '15:00:00'); strategy.close_session(ctx)
    assert ctx.exit_pending and strategy.orders == []
    at(ctx, 2); strategy.open_session(ctx)
    assert strategy.orders == [('sell', 0)]


def test_rejected_entry_does_not_create_phantom_holding(strategy):
    ctx = context(mode='matched'); ctx.params['entry_dates'] = [ctx.sessions[0]]
    strategy.open_session(ctx)
    at(ctx, 0, '15:00:00'); strategy.close_session(ctx)
    assert ctx.entry_index is None and not ctx.buy_pending
    at(ctx, 1); strategy.open_session(ctx)
    assert len(strategy.orders) == 1


def test_missing_signal_history_fails_instead_of_imputing(strategy):
    strategy.attribute_history = lambda *a, **k: pd.DataFrame({'money': [100.] * 20})
    with pytest.raises(ValueError, match='21 valid'):
        strategy.open_session(context())


def test_forward_selection_is_invariant_to_unseen_future():
    spec = importlib.util.spec_from_file_location('hj_forward', ROOT / 'scripts/v2_hj_etf_forward.py')
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    rows = [{'date': str(d.date()), 'amount': 300. if i in [30, 70, 110] else 100.}
            for i, d in enumerate(pd.bdate_range('2019-01-01', periods=150))]
    prefix = module.selected_signals(rows[:80])
    full = module.selected_signals(rows)
    assert prefix == [r for r in full if r['record_index'] < 80]
    assert [r['record_index'] for r in full] == [30, 110]


def test_forward_invalid_money_never_becomes_a_signal():
    spec = importlib.util.spec_from_file_location('hj_forward', ROOT / 'scripts/v2_hj_etf_forward.py')
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    rows = [{'date': str(d.date()), 'amount': 100.} for d in pd.bdate_range('2019-01-01', periods=22)]
    rows[3]['amount'] = float('nan')
    with pytest.raises(ValueError, match='Invalid money'):
        module.selected_signals(rows)
