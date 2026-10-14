import json
from unittest.mock import patch
import pytest
from quantradar2.reading_validation import compare,tables_to_rows,overall_status,validate
from quantradar2.runtime import Runtime
from test_data_health import bars

def test_missing_rows_and_units_cannot_be_hidden():
    row=dict(date='2024-01-02',open=1,high=1,low=1,close=1,volume=100,amount=1000)
    assert compare([row],[row])['status']=='passed'
    assert compare([row],[])['status']=='failed'
    assert compare([row],[dict(row,amount=10)])['mismatches'][0]['field']=='amount'
    assert compare([],[])['status']=='unverified'

def test_official_nan_fill_rows_excluded():
    table={'index':['600001.SH'],'columns':['20240102','20240103'],'data':[[1,None]]}
    assert tables_to_rows({'close':table},'600001.SH')==[{'date':'2024-01-02','close':1}]

def test_duplicate_and_nonfinite_evidence_fail():
    row=dict(date='2024-01-02',open=1,high=1,low=1,close=1,volume=100,amount=1000)
    assert compare([row],[row,row])['status']=='failed'
    assert compare([dict(row,open=float('inf'))],[dict(row,open=float('inf'))])['status']=='failed'
    table={'index':['600001.SH'],'columns':['20240102','20240102'],'data':[[1,1]]}
    with pytest.raises(ValueError,match='Duplicate'):tables_to_rows({'close':table},'600001.SH')

def test_raw_match_cannot_qualify_unchecked_events_or_adjustment():
    report={'securities':[{'status':'passed'}],'event_coverage':{'normal':'unverified','ex_dividend':'unverified','suspension':'unverified'},'adjustment_status':'unverified'}
    assert overall_status(report)=='limited'
    report['event_coverage']={k:'passed' for k in report['event_coverage']}
    assert overall_status(report)=='limited'
    report['adjustment_status']='passed'
    assert overall_status(report)=='passed'

def test_context_import_never_launches_native_sdk_or_overwrites_request(tmp_path,monkeypatch):
    qmt=tmp_path/'qmt';bars(qmt/'datadir','600001',['2024-01-02'])
    monkeypatch.setenv('QUANTRADAR2_QMT_ROOT',str(qmt))
    evidence={'status':'observed','fill_data':False,'request':{'qmt_root':str(qmt),'securities':['600001.SH'],'start':'2024-01-02','end':'2024-01-02'}}
    fields={'open':1,'high':1.1,'low':.9,'close':1,'volume':10,'amount':1000}
    tables={k:{'index':['600001.SH'],'columns':['20240102'],'data':[[v]]} for k,v in fields.items()}
    evidence['values']={'none':tables,'front':tables}
    output=tmp_path/'official.json';output.write_text(json.dumps(evidence))
    directory=tmp_path/'runtime'/'data-health'/'validation';directory.mkdir(parents=True)
    pending=directory/'context-request.json';pending.write_text('preserve existing request')
    with patch('quantradar2.reading_validation.subprocess.run',side_effect=AssertionError('Must not launch')):
        report=validate(Runtime(tmp_path/'runtime',tmp_path/'absent.env'),'2024-01-02','2024-01-02',['600001.XSHG'],output)
    assert report['raw_status']=='passed' and report['status']=='limited'
    assert pending.read_text()=='preserve existing request'
    evidence['request']['end']='2024-01-03';output.write_text(json.dumps(evidence))
    report=validate(Runtime(tmp_path/'runtime',tmp_path/'absent.env'),'2024-01-02','2024-01-02',['600001.XSHG'],output)
    assert report['status']=='unverified' and 'match' in report['error']
