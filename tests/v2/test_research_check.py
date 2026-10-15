import pytest
from quantradar2.research_check import assess,require,prepared_check
from test_prepared import build

REQUEST={'frequency':'day','start_date':'2024-01-02','end_date':'2024-01-05','benchmark':None}

def test_alias_and_explicit_plan_cannot_waive_financial_requirement():
    plan={'securities':['510300.XSHG'],'warmup_bars':84}
    source='from jqdata import get_fundamentals as f\nf(None)'
    report=assess(source,REQUEST,plan)
    assert report['status']=='blocked'
    with pytest.raises(ValueError):require(report)
    assert assess('pass',dict(REQUEST,research_requirements=['historical_st']),plan)['status']=='blocked'

def test_unknown_requirements_and_fixed_pool_limits():
    assert assess('pass',REQUEST)['status']=='pending'
    report=assess("s='510300.XSHG'",REQUEST)
    assert report['status']=='limited' and report['final_check_required']

def test_actual_snapshot_gap_blocks_without_filling(tmp_path):
    _,request,plan,_,provider=build(tmp_path)
    data=provider.dataset
    assert prepared_check(data,request,plan)['status']=='limited'
    assert prepared_check(data,request,plan)['data_updated_at'] is None
    assert prepared_check(data,request,plan)['data_prepared_at']==data.get('acquired_at')
    raw=data['prices']['510300.XSHG']['raw']
    index=next(i for i,d in enumerate(raw['index']) if d.startswith('2024-01-03'))
    raw['index'].pop(index);raw['records'].pop(index)
    report=prepared_check(data,request,plan)
    assert report['status']=='blocked' and report['securities'][0]['gap_dates']==['2024-01-03']

def test_insufficient_study_is_saved_but_api_research_and_auto_cannot_run(tmp_path):
    from fastapi.testclient import TestClient
    from quantradar2.api import create_app
    from quantradar2.runtime import Runtime
    with TestClient(create_app(Runtime(tmp_path,tmp_path/'absent.env'),worker=False)) as client:
        strategy=client.post('/api/v2/strategies',json={'name':'financial','source':"from jqdata import get_fundamentals as f\nf(None)"}).json()
        config=dict(start_date='2024-01-02',end_date='2024-01-05',data_requirements={'securities':['510300.XSHG'],'warmup_bars':84})
        request=dict(config,revision_id=strategy['revision_id'])
        assert client.post('/api/v2/data/research-check',json=request).json()['status']=='blocked'
        assert client.post('/api/v2/runs',json=request).status_code==400
        response=client.post('/api/v2/research',json=dict(title='value',question='financial history',hypothesis='test',revision_id=strategy['revision_id'],run_config=config))
        assert response.status_code==201,response.text
        study=response.json();base='/api/v2/research/'+study['id']
        assert client.get(base+'/data-check').json()['status']=='blocked'
        experiment=client.post(base+'/experiments',json=dict(label='test',reason='test',parameters={},submission_key='once')).json()
        assert client.post('/api/v2/research/experiments/'+experiment['id']+'/run').status_code==400
        assert client.post(base+'/jobs',json=dict(kind='auto',submission_key='auto')).status_code==400
        assert client.get('/api/v2/runs').json()==[]
