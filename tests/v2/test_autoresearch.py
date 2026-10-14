import json
import sys
import time
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from quantradar2.api import create_app
from quantradar2.runtime import Runtime
from quantradar2 import hermes
from test_research import setup_study


def wait_job(client,identity):
    for _ in range(100):
        job=client.get('/api/v2/research/jobs/'+identity).json()
        if job['status']!='RUNNING':return job
        time.sleep(.01)
    raise AssertionError('Job did not finish')


def test_hermes_response_validation():
    valid=dict(conclusion='Insufficient evidence',next_step='Observe',decision='observe',parameters={})
    assert hermes.parse_response(json.dumps(dict(type='result',exit_code=0,text=json.dumps(valid))))['decision']=='observe'
    for value in [dict(type='text',text='hello'),dict(type='result',exit_code=1,text=json.dumps(valid)),dict(type='result',exit_code=0,text='not JSON'),dict(type='result',exit_code=0,text=json.dumps(dict(valid,code='exec')))]:
        with pytest.raises(ValueError):hermes.parse_response(json.dumps(value))


def test_analysis_is_persisted_and_submission_is_idempotent(tmp_path,monkeypatch):
    monkeypatch.setattr(hermes,'executable',lambda:Path(sys.executable))
    monkeypatch.setattr(hermes,'analyze',lambda *a,**kw:dict(conclusion='No completed evidence',next_step='Run baseline',decision='stop',parameters={}))
    app=create_app(Runtime(tmp_path,tmp_path/'absent.env'),worker=False)
    with TestClient(app) as client:
        study=setup_study(client);url='/api/v2/research/'+study['id']+'/jobs'
        body=dict(kind='analysis',submission_key='once')
        job=client.post(url,json=body).json()
        assert wait_job(client,job['id'])['status']=='SUCCEEDED'
        assert client.post(url,json=body).json()['id']==job['id']
        assert len(client.get('/api/v2/research/'+study['id']).json()['notes'])==1
        assert client.post(url,json=dict(body,max_experiments=4)).status_code==400


def test_auto_rejects_out_of_bounds_model_proposal(tmp_path,monkeypatch):
    monkeypatch.setattr(hermes,'executable',lambda:Path(sys.executable))
    monkeypatch.setattr(hermes,'analyze',lambda *a,**kw:dict(conclusion='Test',next_step='Change allocation',decision='continue',parameters={'allocation':.6}))
    with TestClient(create_app(Runtime(tmp_path,tmp_path/'absent.env'),worker=False)) as client:
        study=setup_study(client)
        job=client.post('/api/v2/research/'+study['id']+'/jobs',json=dict(kind='auto',allowed_parameters={'allocation':[.8]},submission_key='auto')).json()
        assert wait_job(client,job['id'])['status']=='FAILED'
        assert not client.get('/api/v2/runs').json()


def test_cancelled_analysis_cannot_write_late_response(tmp_path,monkeypatch):
    import threading
    entered=threading.Event();release=threading.Event()
    monkeypatch.setattr(hermes,'executable',lambda:Path(sys.executable))
    def analyze(*a,**kw):
        entered.set();release.wait(2)
        return dict(conclusion='Late',next_step='Ignore',decision='stop',parameters={})
    monkeypatch.setattr(hermes,'analyze',analyze)
    with TestClient(create_app(Runtime(tmp_path,tmp_path/'absent.env'),worker=False)) as client:
        study=setup_study(client)
        job=client.post('/api/v2/research/'+study['id']+'/jobs',json=dict(submission_key='cancel')).json()
        assert entered.wait(1)
        assert client.post('/api/v2/research/jobs/'+job['id']+'/stop').json()['status']=='CANCELLED'
        release.set()
        time.sleep(.05)
        assert client.get('/api/v2/research/'+study['id']).json()['notes']==[]


def test_restart_marks_old_job_interrupted_without_rerun(tmp_path):
    app=create_app(Runtime(tmp_path,tmp_path/'absent.env'),worker=False)
    with TestClient(app) as client:
        study=setup_study(client)
        with app.state.store.connection() as db:
            db.execute("INSERT INTO research_jobs VALUES ('old',?,'auto','RUNNING','{}','now','now')",(study['id'],))
        app.state.automation.start()
        assert app.state.automation.job('old')['status']=='INTERRUPTED'


def test_mcp_protocol_and_tool_boundary(monkeypatch):
    sys.path.insert(0,str(Path('scripts').resolve()))
    import v2_research_mcp as mcp
    assert mcp.dispatch(dict(id=1,method='initialize',params={'protocolVersion':'2024-11-05'}))['result']['capabilities']=={'tools':{}}
    assert mcp.dispatch(dict(method='notifications/initialized')) is None
    assert len(mcp.dispatch(dict(id=2,method='tools/list'))['result']['tools'])==7
    monkeypatch.setattr(mcp,'request',lambda path,body=None:json.dumps({'path':path,'body':body}))
    response=mcp.dispatch(dict(id=3,method='tools/call',params={'name':'run_experiment','arguments':{'experiment_id':'a'*32}}))
    assert '/run' in response['result']['content'][0]['text']
    assert mcp.dispatch(dict(id=4,method='tools/call',params={'name':'run_experiment','arguments':{'experiment_id':'../../'}}))['result']['isError']
    assert mcp.dispatch(dict(id=5,method='tools/call',params={'name':'shell','arguments':{}}))['result']['isError']


def test_auto_budget_preserves_final_analysis_and_fixed_evaluation(tmp_path,monkeypatch):
    import hashlib
    monkeypatch.setattr(hermes,'executable',lambda:Path(sys.executable))
    proposals=iter([.8,.7,.5])
    monkeypatch.setattr(hermes,'analyze',lambda *a,**kw:dict(conclusion='Read current evidence',next_step='Single variable',decision='continue',parameters={'allocation':next(proposals)}))
    app=create_app(Runtime(tmp_path,tmp_path/'absent.env'),worker=False)
    original=app.state.research.start
    def complete(identity,prepare):
        experiment=original(identity,prepare);run=experiment['run']
        app.state.store.claim_next()
        directory=tmp_path/'runs'/run['id'];directory.mkdir(parents=True)
        path=directory/'daily_records.csv'
        path.write_text('date,returns_pct\n2024-01-02,1\n2024-01-03,0\n',encoding='utf-8')
        app.state.store.register_artifacts(run['id'],[dict(name=path.name,bytes=path.stat().st_size,sha256=hashlib.sha256(path.read_bytes()).hexdigest())])
        app.state.store.transition(run['id'],'SUCCEEDED')
        return app.state.research.experiment(identity)
    monkeypatch.setattr(app.state.research,'start',complete)
    with TestClient(app) as client:
        study=setup_study(client)
        job=client.post('/api/v2/research/'+study['id']+'/jobs',json=dict(kind='auto',max_experiments=2,allowed_parameters={'allocation':[.8,.7,.5]},criteria={'max_drawdown':.2},submission_key='budget')).json()
        final=wait_job(client,job['id'])
        assert final['status']=='SUCCEEDED' and final['stop_reason']=='experiment_budget_exhausted'
        assert len(final['experiments'])==2 and len(final['analyses'])==3
        assert final['last_evaluation']['outcome']=='PASS'
        assert len(client.get('/api/v2/runs').json())==2
        assert len(client.get('/api/v2/research/'+study['id']).json()['notes'])==5


def test_hermes_recovery_checks_process_identity_and_prompt(tmp_path,monkeypatch):
    import psutil
    prompt=tmp_path/'prompt.txt';prompt.write_text('test',encoding='utf-8')
    marker=tmp_path/'hermes-process.json'
    marker.write_text(json.dumps({'pid':123,'created':10.0}),encoding='utf-8')
    class Process:
        killed=False
        created=11.0
        command=['hermes','--query-file',str(prompt)]
        def create_time(self):return self.created
        def cmdline(self):return self.command
        def children(self,recursive=True):return []
        def kill(self):self.killed=True
    process=Process();monkeypatch.setattr(psutil,'Process',lambda pid:process)
    hermes.terminate_owned(tmp_path)
    assert not process.killed
    process.created=10.0;process.command=['hermes','--query-file',str(tmp_path/'other.txt')]
    hermes.terminate_owned(tmp_path)
    assert not process.killed
    process.command=['hermes','--query-file',str(prompt)]
    hermes.terminate_owned(tmp_path)
    assert process.killed
