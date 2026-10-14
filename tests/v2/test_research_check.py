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
    raw=data['prices']['510300.XSHG']['raw']
    index=next(i for i,d in enumerate(raw['index']) if d.startswith('2024-01-03'))
    raw['index'].pop(index);raw['records'].pop(index)
    report=prepared_check(data,request,plan)
    assert report['status']=='blocked' and report['securities'][0]['gap_dates']==['2024-01-03']
