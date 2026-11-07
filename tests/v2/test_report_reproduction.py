import json
from pathlib import Path
import pytest
from quantradar2.report_reproduction import catalog,detail

SOURCE=Path(__file__).resolve().parents[2]/'backend/quantradar2/report_catalog.json'


def setup_catalog(root):
    path=root/'backend/quantradar2';path.mkdir(parents=True)
    records=[row for row in json.loads(SOURCE.read_text(encoding='utf-8')) if row['adapter']=='kronos']
    records.append(dict(id='second-report',title='Another report',institution='Test',steps=[dict(id='data',title='Prepare data',original=['Use frozen prices.'])]))
    (path/'report_catalog.json').write_text(json.dumps(records),encoding='utf-8')
    return records


def test_multiple_reports_remain_pending_without_artifacts(tmp_path):
    setup_catalog(tmp_path)
    rows=catalog(tmp_path)['items']
    assert len(rows)==2 and all(r['status']=='not_run' and r['actual_return'] is None for r in rows)
    report=detail(tmp_path,'kronos-a-share-timing')
    assert len(report['steps'])==11
    assert all(s['status']=='pending' and not s['verified'] for s in report['steps'])
    assert detail(tmp_path,'second-report')['steps'][0]['local']==['尚未执行，暂无本地证据。']


def test_summary_and_comparison_use_actual_evidence_not_expected_return(tmp_path):
    setup_catalog(tmp_path)
    base=tmp_path/'var/kronos';out=base/'reproduction/finetuned';out.mkdir(parents=True)
    result=dict(status='complete',full_pipeline_executed=True,variants=[dict(id='finetuned-rolling',label='Trained rolling',metrics=[],accounts=[dict(summary=dict(cost_bps_each_side=0,total_return=-.1))])])
    (out/'result.json').write_text(json.dumps(result),encoding='utf-8')
    (out/'independent-audit.json').write_text(json.dumps(dict(passed=True,checked_monthly_candidates=432,exact_cost_and_cash_reconstruction=True)),encoding='utf-8')
    (out/'period-diagnostics.json').write_text(json.dumps([dict(variant='finetuned-rolling',cost_bps=0,start='2025-07-01',strategy_return=-.02,exposure=.25)]),encoding='utf-8')
    row=catalog(tmp_path)['items'][0]
    assert row['actual_return']==-.1 and row['reported_return']==.339
    assert row['difference_pp']==pytest.approx(-43.9) and row['audit_passed']
    outcome=next(s for s in detail(tmp_path,row['id'])['steps'] if s['id']=='outcome')
    assert outcome['status']=='result_differs' and outcome['verified'] and not outcome['cause_confirmed']
    assert '收益-2.00%' in outcome['local'][-1]


def test_extra_local_registry_supports_new_reports(tmp_path):
    path=tmp_path/'var/quantradar2/report-reproduction';path.mkdir(parents=True)
    (path/'catalog.json').write_text(json.dumps([dict(id='local-report',title='Local paper')]),encoding='utf-8')
    assert catalog(tmp_path)['items'][0]['id']=='local-report'


def test_invalid_original_steps_rejected_and_new_reports_have_isolated_artifacts(tmp_path):
    records=setup_catalog(tmp_path)
    output=tmp_path/'var/report-reproduction/unprepared';output.mkdir(parents=True)
    (output/'result.json').write_text(json.dumps(dict(variants=[dict(id='unrelated')])) ,encoding='utf-8')
    assert catalog(tmp_path)['items'][1]['variant_count']==0
    records[1]['steps'][0]['original']='not a list'
    (tmp_path/'backend/quantradar2/report_catalog.json').write_text(json.dumps(records),encoding='utf-8')
    with pytest.raises(ValueError,match='text items'):catalog(tmp_path)


def test_evidence_paths_cannot_leave_var(tmp_path):
    records=setup_catalog(tmp_path);records[0]['evidence_directory']='../../outside'
    (tmp_path/'backend/quantradar2/report_catalog.json').write_text(json.dumps(records),encoding='utf-8')
    with pytest.raises(ValueError,match='workspace var'):catalog(tmp_path)


def test_catalog_detail_api_and_unknown_report(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from quantradar2 import api
    from quantradar2.runtime import Runtime
    setup_catalog(tmp_path);monkeypatch.setattr(api,'ROOT',tmp_path)
    with TestClient(api.create_app(Runtime(tmp_path/'runtime',tmp_path/'none.env'),worker=False)) as client:
        assert len(client.get('/api/v2/report-reproduction').json()['items'])==2
        report=client.get('/api/v2/report-reproduction/reports/kronos-a-share-timing')
        assert report.status_code==200 and len(report.json()['steps'])==11
        assert client.get('/api/v2/report-reproduction/reports/not-registered').status_code==404


def test_builtin_papers_expose_distinct_reproduction_evidence():
    from quantradar2.report_reproduction import evidence_path
    root=SOURCE.parents[2]
    reports={row['id']: row for row in catalog(root)['items']}
    for identity, status in [('momentum-turning-points', '作者原档已复算'),
                             ('breaking-bad-trends', '原始数据待补')]:
        row=reports[identity]
        assert row['status']=='paper_review' and status in row['status_label']
        assert row['actual_return'] is None and len(row['study']['metrics'])==3
        paper=detail(root,identity)
        assert len(paper['steps'])>=5 and paper['evidence_files']
        assert evidence_path(root,identity,0).name=='REPORT.md'
        with pytest.raises(KeyError):
            evidence_path(root,identity,-1)
