import importlib.util
from pathlib import Path
import sys

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'backend'))
from quantradar2.etf_exit_research import simulate, audit, exit_reason


def sample(closes, opens=None):
    days = pd.bdate_range('2020-01-01', periods=len(closes)).strftime('%Y-%m-%d').tolist()
    return days, pd.DataFrame(dict(open=opens if opens is not None else closes,
        close=closes, amount=np.ones(len(days))*10000, volume=np.ones(len(days))*10000000), index=days)


def test_exact_parity_with_inherited_exit_decisions():
    spec = importlib.util.spec_from_file_location('inherited_exit', ROOT/'examples/v2/hj_etf_exit_discovery.py')
    old = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(old)
    for rule in ['hold_20','trail_0.08','profit_0.2','nohigh_10','ma_20','stall_1.5']:
        for wealth in [.8, .93, 1.05, 1.3]:
            for age in [1, 20, 500]:
                args = (rule, age, wealth, 1.2, age-1, 100, 101, True)
                assert exit_reason(*args) == old.decide(*args)


def test_exit_executes_next_open_and_does_not_reenter_same_open():
    days, f = sample([100,90,95,96], [100,100,80,96])
    s,d,t,_,e = simulate(f, [], days[:3], days, days[0],days[-1], 'trail_0.05')
    assert t.iloc[1].date == days[2] and t.iloc[1].time == 'open'
    assert t.iloc[1].price == 80
    assert s['buy_fills'] == 1
    assert audit(d,t,e)


def test_expiry_counts_entry_as_day_one_and_executes_close():
    days, f = sample([100,101,102])
    _,d,t,trades,e = simulate(f, [], [days[0]],days,days[0],days[-1], 'hold_2')
    assert trades[0]['holding_sessions'] == 2
    assert t.iloc[1].date == days[1] and t.iloc[1].time == 'close'
    assert audit(d,t,e)


def test_unknown_dividend_payment_never_becomes_spendable():
    days,f = sample([100,99,99,99])
    actions = [dict(date=days[1],cash_per_share=1,scale_factor=1,qmt_dr=100/99)]
    _,d,t,_,e = simulate(f,actions,[days[0]],days,days[0],days[-1],'hold_3')
    assert d.iloc[-1].receivable > 0
    assert not any(x['kind']=='payment' for x in e)
    assert audit(d,t,e)


def test_known_payment_moves_receivable_to_cash_without_creating_nav():
    days,f = sample([100,99,99,99])
    actions = [dict(date=days[1],payment_date=days[2],cash_per_share=1,scale_factor=1,qmt_dr=100/99)]
    _,d,t,_,e = simulate(f,actions,[days[0]],days,days[0],days[-1],'hold_10')
    assert d.iloc[1].receivable > 0 and d.iloc[2].receivable == 0
    assert d.iloc[1].total_value == pytest.approx(d.iloc[2].total_value)
    assert audit(d,t,e)


def test_future_bars_and_future_actions_do_not_change_past_decisions():
    days,f = sample([100,101,103,99,98,97,96])
    _,d,t,_,_ = simulate(f,[],[days[0]],days,days[0],days[-1],'trail_0.02')
    altered = f.copy()
    altered.loc[days[5]:,'close'] *= 10
    future = [dict(date=days[6],cash_per_share=50,scale_factor=2,qmt_dr=2)]
    _,d2,t2,_,_ = simulate(altered,future,[days[0]],days,days[0],days[-1],'trail_0.02')
    pd.testing.assert_frame_equal(d.iloc[:5],d2.iloc[:5])
    pd.testing.assert_frame_equal(t[t.date<=days[4]],t2[t2.date<=days[4]])


def test_no_blanket_holding_cap_and_open_end_not_reported_as_sold():
    days,f = sample([100]*300)
    s,_,t,_,_ = simulate(f,[],[days[0]],days,days[0],days[-1],'trail_0.08')
    assert s['terminal_shares'] > 0 and s['closed_trades'] == 0 and len(t) == 1


def test_missing_held_session_fails_instead_of_skipping():
    days,f = sample([100]*5)
    with pytest.raises(ValueError, match='Missing held-market'):
        simulate(f.drop(days[2]),[],[days[0]],days,days[0],days[-1],'hold_4')


def test_declared_gap_marks_only_and_pending_exit_waits_for_observed_open():
    days,f = sample([100,90,80,70,70])
    _,d,t,_,e = simulate(f.drop(days[2]),[],[days[0]],days,days[0],days[-1],
                        'trail_0.05',valuation_gaps=[days[2]])
    assert t.iloc[1].date == days[3]
    assert d.iloc[2].positions_value == d.iloc[1].positions_value
    assert audit(d,t,e)
