import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from quantradar2.hmm_timing import PUBLISHED_FEATURES,timing_features,causal_viterbi_states,profitable_states,virtual_state_wealth,ahp_weights,state_pool_signals,timing_book


def test_published_feature_set_uses_br_not_ar():
    targets_path=Path(__file__).resolve().parents[2]/'docs/research/hmm-papers/targets.json'
    targets=json.loads(targets_path.read_text(encoding='utf-8'))['targets']
    table1={t['row']:t['displayed_value'] for t in targets if t['paper']==2 and t['table']=='table1'}
    table2={t['row'] for t in targets if t['paper']==2 and t['table']=='table2' and t['metric']=='star_state_count'}
    assert table1['BR']==12.9 and table1['AR']==6.9
    assert set(PUBLISHED_FEATURES)==table2=={'ATR14','efficiency20','return1','MACD','BR','MFI'}


def bars():
    c=100+np.arange(100)*.1+np.sin(np.arange(100))
    return pd.DataFrame({'open':c-.2,'high':c+1,'low':c-1,'close':c,'volume':np.arange(100)+100})


def test_all18_indicators_preserve_prefix_under_future_perturbation():
    source=bars();expected=timing_features(source)
    changed=source.copy();changed.iloc[80:,:4]*=10;changed.loc[80:,'volume']*=1000
    actual=timing_features(changed)
    assert expected.shape==(100,18)
    pd.testing.assert_frame_equal(expected.iloc[:80],actual.iloc[:80])
    assert expected.iloc[40:].notna().all().all()
    zero_volume=source.copy();zero_volume.volume=0
    assert timing_features(zero_volume).MFI.isna().all()


def test_terminal_viterbi_matches_each_library_prefix_not_future_path():
    from hmmlearn.hmm import GaussianHMM
    model=GaussianHMM(n_components=2,covariance_type='diag')
    model.startprob_=np.array([.6,.4]);model.transmat_=np.array([[.95,.05],[.1,.9]])
    model.means_=np.array([[0.],[3.]]);model.covars_=np.array([[1.],[1.]])
    x=np.array([[0.],[.5],[1.],[3.],[4.],[4.]])
    state=causal_viterbi_states(model,x)
    assert state.tolist()==[int(model.predict(x[:i+1])[-1]) for i in range(len(x))]
    np.testing.assert_array_equal(state[:3],causal_viterbi_states(model,np.r_[x[:3],np.full((3,1),-100)])[:3])


def test_equation10_floor_and_literal_quantifier_are_explicitly_different():
    nav=np.array([1.1,1.16,.9]);minimum=np.array([-.04,-.2,-.2]);maximum=np.array([.1,.16,0])
    assert profitable_states(nav,minimum,maximum).tolist()==[False,True,False]
    assert profitable_states(nav,minimum,maximum,interpretation='literal_exists').tolist()==[True,True,False]
    assert profitable_states([1.05,1.15],[0,-.1],[0,0]).tolist()==[False,False]


def test_virtual_state_account_has_no_same_day_forecast_earnings():
    nav,low,high=virtual_state_wealth([10,10,11],[10,15,11],[0,1,1],2,cost=0)
    # Forecast0 made on day0 enters at day1 open; a day1 forecast changes day2.
    np.testing.assert_allclose(nav,[[1,1],[1.5,1],[1.1,1]])
    np.testing.assert_array_equal(high[0],[0,0])
    assert np.all(low<=nav-1) and np.all(high>=nav-1)


def test_AHP_judgment_matrix_recovers_published_weights():
    matrix,weights=ahp_weights()
    np.testing.assert_allclose(weights,[.3,.25,.2,.15,.1],atol=1e-14)
    assert matrix[0,1]==pytest.approx(6/5)


def test_dynamic_state_pool_adds_removes_without_future_thresholds():
    wealth=np.array([[1.,1.],[1.16,1.],[.9,1.2]])
    low=np.minimum.accumulate(wealth-1,axis=0);high=np.maximum.accumulate(wealth-1,axis=0)
    signal,masks=state_pool_signals([0,0,0],wealth,low,high,0)
    assert signal.tolist()==[0,1,0]
    assert masks[-1].tolist()==[False,True]
    changed=wealth.copy();changed[-1]=10
    np.testing.assert_array_equal(signal[:2],state_pool_signals([0,0,0],changed,low,high,0)[0][:2])


def test_timing_cash_units_and_next_open_transaction_fees():
    frame=pd.DataFrame({'open':[10.,10.,12.],'close':[10.,15.,12.]},index=['2014-01-02','2014-01-03','2014-01-06'])
    signals=pd.Series([1,0,0],index=frame.index)
    ledger,trades=timing_book(frame,signals,start='2014-01-03',cost=.0015)
    units=100000/(1.0015*10)
    assert ledger.equity_cny.iloc[0]==pytest.approx(units*15)
    assert ledger.equity_cny.iloc[-1]==pytest.approx(units*12*.9985)
    assert trades.signal_date.tolist()==['2014-01-02','2014-01-03']
    assert ledger.cash_cny.iloc[0]==0 and ledger.units.iloc[-1]==0
