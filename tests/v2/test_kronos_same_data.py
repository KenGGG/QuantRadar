import numpy as np
import pandas as pd
from quantradar2.kronos_comparison import CONFIG, common_accounts, signals_from_sampler
from quantradar2.kronos_canonical import sample_identity


def bars():
    close=np.arange(100.,380.)
    return pd.DataFrame(dict(date=pd.bdate_range('2020-01-01',periods=len(close)).strftime('%Y-%m-%d'),
        open=close,high=close+1,low=close-1,close=close,volume=np.ones(len(close)),amount=close))


def test_scheduler_enters_next_close_exits_fifth_close_and_ignores_held_dates():
    frame=bars();calls=[]
    def sampler(i):
        calls.append(i)
        return [dict(horizon=5,signal_date=frame.date.iloc[i],target_date=frame.date.iloc[i+5],
                     predicted_close=frame.close.iloc[i]*1.01)]
    state,decisions,_=signals_from_sampler(frame,sampler)
    assert calls==list(range(249,len(frame)-5,5))
    assert state.iloc[249:254].tolist()==[1,1,1,1,0]
    summary,ledger=common_accounts(frame,state)[0]
    assert ledger.executed_weight.iloc[:6].tolist()==[0,1,1,1,1,0]
    assert ledger.held_weight.iloc[:6].tolist()==[0,0,1,1,1,1]
    assert summary['initial_cash']==100000 and decisions.enter.all()


def test_common_control_samples_and_costs_match_and_forecast_identity_names_symbol():
    frame=bars()
    accounts=common_accounts(frame,pd.Series(0.,index=frame.index))
    assert len(accounts)==6 and len({(r['start'],r['end']) for r,_ in accounts})==1
    assert all(r['initial_cash']==100000 for r,_ in accounts)
    assert {r['cost_bps'] for r,_ in accounts}=={0,20}
    weights={'model':'fixture'}
    a=sample_identity(frame,249,CONFIG,weights,20251011,symbol='000300.SH')
    b=sample_identity(frame,249,CONFIG,weights,20251011,symbol='000852.SH')
    assert a[1]!=b[1] and a[0]['symbol']=='000300.SH'


def test_independent_scalar_audit_reconstructs_all_three_accounts():
    import runpy
    from pathlib import Path
    audit=runpy.run_path(str(Path(__file__).resolve().parents[2]/'scripts/v2_kronos_same_data_audit.py'))
    frame=bars()
    def sample(i):
        return [dict(horizon=5,signal_date=frame.date.iloc[i],target_date=frame.date.iloc[i+5],
                     predicted_close=frame.close.iloc[i]*(1.01 if i%2 else .99))]
    state,decisions,_=signals_from_sampler(frame,sample)
    for summary,ledger in common_accounts(frame,state):
        expected=audit['scalar_accounts'](frame,decisions,249,summary['cost_bps'])[summary['strategy']]
        np.testing.assert_allclose(ledger.equity_cny,expected['equity'],rtol=1e-12,atol=1e-8)
        np.testing.assert_allclose(ledger.cash_cny,expected['cash'],rtol=1e-12,atol=1e-8)


def test_same_data_report_evidence_is_isolated_from_original_papers(tmp_path):
    import json
    import pytest
    from quantradar2.report_reproduction import detail,evidence_path,KRONOS_COMPARISON_ID
    folder=tmp_path/'backend/quantradar2';folder.mkdir(parents=True)
    (folder/'report_catalog.json').write_text(json.dumps([dict(id=KRONOS_COMPARISON_ID,
        title='Local comparison',adapter='paper',study=dict(status_label='Diagnostic',metrics=[]))]))
    docs=tmp_path/'docs/research/china-etf-policy/kronos-same-data';docs.mkdir(parents=True)
    for name in ['REPORT.md','RESULT.json','protocol.json','accounts.csv']:(docs/name).write_text('fixture')
    report=detail(tmp_path,KRONOS_COMPARISON_ID)
    assert len(report['evidence_files'])==4 and report['actual_return'] is None
    assert evidence_path(tmp_path,KRONOS_COMPARISON_ID,0)==docs/'REPORT.md'
    with pytest.raises(KeyError):evidence_path(tmp_path,KRONOS_COMPARISON_ID,-1)


def test_native_quantradar_ledger_matches_trade_product_and_open_controls():
    import runpy
    from pathlib import Path
    native=runpy.run_path(str(Path(__file__).resolve().parents[2]/'scripts/v2_kronos_native_same_data.py'))
    frame=bars();frame['open']=frame.close*.999
    def sample(i):
        return [dict(horizon=5,signal_date=frame.date.iloc[i],target_date=frame.date.iloc[i+5],
                     predicted_close=frame.close.iloc[i]*1.01)]
    _,_,predictions=signals_from_sampler(frame,sample)
    for cost in [0,20]:
        result=native['backtest'](frame,predictions,start=frame.date.iloc[249],end=frame.date.iloc[-1],cost_bps=cost)
        assert native['audit_native_closed_trades'](frame,result,cost)<1e-10
        signals=pd.Series([float(i%3==0) for i in frame.index],index=frame.index)
        ledger=native['open_control'](frame,signals,cost)
        assert native['audit_open_control'](frame,signals,ledger,cost)<1e-10
