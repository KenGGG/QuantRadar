import pandas as pd
import pytest
from pathlib import Path
from bullet_trade.data.api import set_data_provider
from quantradar2.small_three_evaluation import EvaluationEngine,attribution
from test_dynamic_fundamentals import fixture_provider


def execute(tmp_path,case):
    provider=fixture_provider(tmp_path/'snapshot');set_data_provider(provider)
    source=Path(__file__).resolve().parents[2]/'examples/v2/small_three_positive_joinquant.py'
    engine=EvaluationEngine(strict_data=True,strategy_file=str(source),start_date='2019-01-02',end_date='2019-01-04',
        initial_cash=100000,frequency='day',log_file=str(tmp_path/'case.log'),study_case=case)
    result=engine.run();assert '执行失败' not in (tmp_path/'case.log').read_text(encoding='utf-8')
    return engine,result


def test_delayed_decision_uses_past_candidate_budget_and_discards_tail(tmp_path):
    engine,result=execute(tmp_path,{'delay_days':1})
    assert min(t.time.day for t in result['trades'])==3
    assert [(s['origin'],s['execution']) for s in engine.delay_audit]==[('2019-01-02','2019-01-03'),('2019-01-03','2019-01-04')]
    assert engine.delay_audit[0]['position_size']==1000
    assert len(engine.signal_queue)==1


def test_extra_execution_cost_is_additive_when_minimum_commission_binds(tmp_path):
    _,result=execute(tmp_path,{'extra_cost_bp':20,'commission_multiplier':2})
    trade=result['trades'][0]
    assert trade.commission==10
    assert trade.tax==pytest.approx(abs(trade.amount)*trade.price*.002)
    assert trade.commission+trade.tax==pytest.approx(10+abs(trade.amount)*trade.price*.002)


def test_etf_control_removes_selection_but_keeps_funding_callback(tmp_path):
    engine,result=execute(tmp_path,{'mode':'etf_funding'})
    assert all(not d['selected'] for d in engine.dynamic_selection_audit.values())
    assert engine.dynamic_selection_audit['2019-01-02']['position_size']==1000


def test_cashflow_attribution_includes_open_pnl_and_cash_distributions(tmp_path):
    pd.DataFrame({'date':['2019-01-02','2019-01-03'],'total_value':[99990,100000]}).to_csv(tmp_path/'daily_records.csv',index=False)
    pd.DataFrame([['2019-01-02','A',100,10,1000],['2019-01-02','511220.XSHG',100,10,1000],
                  ['2019-01-03','A',100,11,1100],['2019-01-03','511220.XSHG',100,9,900]],
                 columns=['date','code','amount','price','value']).to_csv(tmp_path/'daily_positions.csv',index=False)
    pd.DataFrame([['2019-01-02','A',100,10,1000,5],['2019-01-02','511220.XSHG',100,10,1000,5]],
                 columns=['time','code','amount','price','notional','cost']).to_csv(tmp_path/'trades.csv',index=False)
    pd.DataFrame([['2019-01-03','A',10]],columns=['strategy_time','code','cash_in']).to_csv(tmp_path/'dividend_split_events.csv',index=False)
    assets,groups,daily,check=attribution(tmp_path)
    pnl=groups.set_index('group').net_profit.to_dict()
    assert pnl=={'ETF':-105.,'股票':105.}
    assert daily.iloc[-1]['股票']+daily.iloc[-1]['ETF']==0
    assert check['max_error']==0


def test_delayed_selection_cannot_be_replaced_with_execution_day_candidates():
    from quantradar2.evaluation_policy_audit import validate_signals
    selections=[{'date':'2019-01-02','selected':['A'],'funds':['F'],'position_size':1000},
                {'date':'2019-01-03','selected':['B'],'funds':['F'],'position_size':2000}]
    signal={'origin':'2019-01-02','execution':'2019-01-03','stocks':['A'],'funds':['F'],'position_size':1000}
    assert validate_signals(selections,[signal],['2019-01-02','2019-01-03'],1)==1
    with pytest.raises(AssertionError):validate_signals(selections,[dict(signal,stocks=['B'])],['2019-01-02','2019-01-03'],1)


def test_evaluation_view_rejects_tampered_artifacts_and_path_escape(tmp_path):
    import json
    from quantradar2.evaluation_view import folder,artifact,summary
    from quantradar2.runtime import Runtime
    from quantradar2.dynamic_prepared import sha,dump
    runtime=Runtime(tmp_path,tmp_path/'unused.env');root=folder(runtime);root.mkdir(parents=True)
    report=root/'summary.json';dump(report,{'status':'COMPLETED','live_trading':False})
    dump(root/'artifacts.json',{'summary.json':sha(report)})
    assert summary(runtime)['live_trading'] is False
    assert artifact(runtime,'summary.json')==report.resolve()
    nested=root/'derived/fees.csv';nested.parent.mkdir();nested.write_text('fees\n5\n',encoding='utf-8')
    dump(root/'artifacts.json',{'summary.json':sha(report),'derived/fees.csv':sha(nested)})
    assert artifact(runtime,'derived/fees.csv')==nested.resolve()

    with pytest.raises(KeyError):artifact(runtime,'../unused.env')
    report.write_text('{}',encoding='utf-8')
    with pytest.raises(ValueError,match='checksum'):summary(runtime)
    secret=root.parent/'secret.txt';secret.write_text('private',encoding='utf-8')
    dump(root/'artifacts.json',{'../secret.txt':sha(secret)})
    with pytest.raises(ValueError,match='checksum'):artifact(runtime,'../secret.txt')


def test_running_view_only_exposes_checksum_verified_case_results(tmp_path):
    from quantradar2.evaluation_view import folder,summary
    from quantradar2.runtime import Runtime
    from quantradar2.dynamic_prepared import dump,sha
    runtime=Runtime(tmp_path,tmp_path/'unused.env');root=folder(runtime);case=root/'cases/baseline';case.mkdir(parents=True)
    dump(root/'plan.json',{'cases':[{'id':'baseline','label':'原策略','kind':'baseline'}]})
    dump(case/'summary.json',{'id':'baseline','label':'原策略','kind':'baseline','return_pct':1.23})
    dump(case/'complete.json',{'files':{'summary.json':sha(case/'summary.json')}})
    value=summary(runtime);assert value['status']=='RUNNING' and value['completed']==1
    assert value['cases'][0]['return_pct']==1.23 and value['cases'][0]['delta_return_pp']==0
    dump(case/'summary.json',{'return_pct':999})
    with pytest.raises(ValueError,match='checksum'):summary(runtime)
