from pathlib import Path
from types import SimpleNamespace
import pytest
from quantradar2.storage import Store
from quantradar2.pattern_research.service import PatternResearch


def service(tmp_path):
    store=Store(tmp_path/'metadata.sqlite3')
    def prepare(request):
        request=dict(request);request['data_check']={'checked_at':'changes-each-preflight'}
        return request
    return PatternResearch(store,SimpleNamespace(root=tmp_path),prepare,SimpleNamespace(stop_run=lambda r:None))


def test_submission_crash_boundary_is_idempotent(tmp_path):
    s=service(tmp_path)
    revision=s.store.save_strategy('test','def initialize(context): pass')['revision_id']
    identity='1'*32
    a=s.submit(identity,'trial-1',revision,dict(start_date='2020-01-01',extras={'threshold':.5}))
    s.prepare_request=lambda c:dict(c,data_check={'checked_at':'a-later-time'})
    b=s.submit(identity,'trial-1',revision,dict(start_date='2020-01-01',extras={'threshold':.5}))
    assert a==b and len(s.store.runs())==1
    with pytest.raises(ValueError,match='idempotency'):
        s.submit(identity,'trial-1',revision,dict(start_date='2020-01-01',extras={'threshold':.8}))


def test_session_budget_and_foreign_paths(tmp_path,monkeypatch):
    s=service(tmp_path)
    monkeypatch.setattr('quantradar2.hermes.executable',lambda:Path('hermes.exe'))
    a=s.create({},'same-key')
    assert a['id']==s.create({},'same-key')['id']
    with pytest.raises(ValueError,match='different'):
        s.create({'rounds':3},'same-key')
    with pytest.raises(ValueError):s.create({'rounds':1},'another')
    with pytest.raises(ValueError):s.directory('../other')
    assert s.stop(a['id'])['status']=='STOPPED'


def test_model_outage_preserves_failure(tmp_path,monkeypatch):
    s=service(tmp_path)
    monkeypatch.setattr('quantradar2.hermes.executable',lambda:Path('hermes.exe'))
    a=s.create({},'outage')
    s.update(a['id'],status='RUNNING')
    def fail(identity):raise ValueError('Model service unavailable')
    monkeypatch.setattr(s,'_work',fail)
    s.work(a['id'])
    body=s.get(a['id'])
    assert body['status']=='FAILED' and body['rounds']==[]
    assert 'unavailable' in body['error']


def test_cancellation_wins_late_model_error(tmp_path,monkeypatch):
    s=service(tmp_path)
    monkeypatch.setattr('quantradar2.hermes.executable',lambda:Path('hermes.exe'))
    a=s.create({},'cancelled-model')
    s.update(a['id'],status='RUNNING')
    def cancelled(identity):
        s.stop(identity)
        raise ValueError('Model cancelled')
    monkeypatch.setattr(s,'_work',cancelled)
    s.work(a['id'])
    assert s.get(a['id'])['status']=='STOPPED'


def test_polled_history_omits_schedules_without_mutating_inputs(tmp_path):
    s=service(tmp_path)
    revision=s.store.save_strategy('research','pass')['revision_id']
    run=s.store.create_run(revision,dict(extras=dict(rules={'hold':20},schedule={'2020-01-01':{'score':.7}})))
    listed=s.store.runs(summary=True)[0]
    assert listed['request']['extras']=={'rules':{'hold':20}}
    assert s.store.run(run['id'])['request']['extras']['schedule']


def test_cancelled_account_retry_preserves_failed_trial(tmp_path,monkeypatch):
    import optuna
    s=service(tmp_path)
    monkeypatch.setattr('quantradar2.hermes.executable',lambda:Path('hermes.exe'))
    body=s.create({},'retry')
    directory=s.directory(body['id']);directory.mkdir(exist_ok=True,parents=True)
    study=optuna.create_study(study_name='retry',storage='sqlite:///'+str(directory/'optuna.sqlite3'))
    trial=study.ask();trial.suggest_float('threshold',.35,.7);trial.suggest_int('depth',2,4)
    revision=s.store.save_strategy('retry','pass')['revision_id']
    run=s.store.create_run(revision,{})
    s.store.transition(run['id'],'CANCELLED')
    row=dict(number=0,study='retry',trial=trial.number,run_id=run['id'])
    s.update(body['id'],rounds=[row])
    retry=s.recover_trial(body['id'],row)
    trials=optuna.load_study(study_name='retry',storage='sqlite:///'+str(directory/'optuna.sqlite3')).trials
    assert trials[0].state==optuna.trial.TrialState.FAIL
    assert trials[1].params==trials[0].params
    assert retry['run_id'] is None and retry['prior_attempts'][0]['run_id']==run['id']


def test_output_package_does_not_publish_success_before_completion(tmp_path,monkeypatch):
    import json
    import zipfile
    s=service(tmp_path)
    monkeypatch.setattr('quantradar2.hermes.executable',lambda:Path('hermes.exe'))
    body=s.create({},'output-progress')
    revision=s.store.save_strategy('export','pass')['revision_id']
    s.update(body['id'],revision_id=revision,status='RUNNING',stage='OUTPUT')
    path=s.export(body['id'],finalizing=True)
    assert s.get(body['id'])['status']=='RUNNING'
    with zipfile.ZipFile(path) as package:
        frozen=json.loads(package.read('session.json'))
        assert frozen['status']=='SUCCEEDED' and frozen['stage']=='COMPLETE'
    with pytest.raises(ValueError,match='Complete'):
        s.export(body['id'])
