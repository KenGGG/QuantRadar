import hashlib
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from quantradar2.api import create_app
from quantradar2.research import metrics
from quantradar2.runtime import Runtime


def setup_study(client):
    source = Path('examples/v2/etf_three_factor_joinquant_fixed.py').read_text(encoding='utf-8')
    strategy = client.post('/api/v2/strategies', json=dict(name='research', source=source)).json()
    response = client.post('/api/v2/research', json=dict(title='Risk', question='Does exposure reduce risk?',
        hypothesis='Lower exposure reduces drawdown', revision_id=strategy['revision_id'],
        run_config=dict(start_date='2024-01-01', end_date='2024-01-05', extras={'switch_ratio':1.5})))
    assert response.status_code == 201, response.text
    return response.json()


def test_workspace_idempotency_failure_notes_and_restart(tmp_path):
    runtime = Runtime(tmp_path, tmp_path/'absent.env')
    app = create_app(runtime, worker=False)
    with TestClient(app) as client:
        study = setup_study(client)
        url = '/api/v2/research/'+study['id']
        body = dict(label='80%', reason='Change only allocation', parameters={'allocation':.8}, submission_key='round1')
        experiment = client.post(url+'/experiments', json=body).json()
        assert client.post(url+'/experiments', json=body).json()['id'] == experiment['id']
        assert client.post(url+'/experiments', json=dict(body, parameters={'allocation':.7})).status_code == 400
        assert client.post(url+'/experiments', json=dict(body, submission_key='bad', parameters={'allocation':True})).status_code == 400
        start = '/api/v2/research/experiments/'+experiment['id']+'/run'
        run = client.post(start).json()['run']
        assert run['request']['extras'] == {'allocation':.8, 'switch_ratio':1.5}
        assert client.post(start).json()['run_id'] == run['id']
        client.post('/api/v2/runs/'+run['id']+'/stop')
        assert client.post(url+'/notes', json=dict(conclusion='Cancelled, no evidence', next_step='Run new experiment', experiment_ids=[experiment['id']])).status_code == 200
        report = client.get(url+'/report').text
        assert 'CANCELLED' in report and 'Cancelled, no evidence' in report
        assert (tmp_path/'research'/study['id']/'research.md').exists()
    with TestClient(create_app(runtime, worker=False)) as client:
        assert client.get(url).json()['notes'][0]['conclusion'] == 'Cancelled, no evidence'
        assert len(client.get('/api/v2/runs').json()) == 1


def test_result_checksum_and_metrics(tmp_path):
    app = create_app(Runtime(tmp_path,tmp_path/'absent.env'), worker=False)
    with TestClient(app) as client:
        study = setup_study(client)
        experiment = client.post('/api/v2/research/'+study['id']+'/experiments', json=dict(label='baseline', reason='control', parameters={}, submission_key='baseline')).json()
        run = client.post('/api/v2/research/experiments/'+experiment['id']+'/run').json()['run']
        store = app.state.store
        store.claim_next()
        path = tmp_path/'runs'/run['id']/'daily_records.csv'
        path.parent.mkdir(parents=True)
        path.write_text('date,returns_pct\n2024-01-02,10\n2024-01-03,-1\n', encoding='utf-8')
        store.register_artifacts(run['id'], [dict(name=path.name,sha256=hashlib.sha256(path.read_bytes()).hexdigest(),bytes=path.stat().st_size)])
        store.transition(run['id'],'SUCCEEDED')
        url = '/api/v2/research/experiments/'+experiment['id']+'/result'
        result = client.get(url).json()['metrics']
        assert result['total_return'] == pytest.approx(-.01)
        assert result['max_drawdown'] == pytest.approx(.1)
        path.write_text('tampered',encoding='utf-8')
        assert client.get(url).status_code == 400


def test_metrics_rejects_missing_duplicate_and_invalid_data(tmp_path):
    path=tmp_path/'daily.csv'
    for text in ['date,returns_pct\n', 'date,returns_pct\n2024-01-01,1\n2024-01-01,2\n', 'date,returns_pct\n2024-01-01,nan\n']:
        path.write_text(text,encoding='utf-8')
        with pytest.raises(ValueError):metrics(path)


def test_study_config_rejection_and_historical_run_attachment(tmp_path):
    app=create_app(Runtime(tmp_path,tmp_path/'absent.env'),worker=False)
    with TestClient(app) as client:
        study=setup_study(client)
        original=client.get('/api/v2/revisions/'+study['revision_id']).json()
        assert client.post('/api/v2/research',json=dict(title='bad',question='q',hypothesis='h',revision_id=original['id'],run_config={})).status_code==400
        assert client.post('/api/v2/research',json=dict(title='bad',question='q',hypothesis='h',revision_id=original['id'],run_config={'refresh_data':True})).status_code==400
        run=client.post('/api/v2/runs',json=dict(study['run_config'],revision_id=study['revision_id'])).json()
        url='/api/v2/research/'+study['id']+'/experiments'
        experiment=client.post(url,json=dict(label='historical baseline',reason='Import prior run',parameters={},submission_key='import')).json()
        attach='/api/v2/research/experiments/'+experiment['id']+'/attach'
        assert client.post(attach,json={'run_id':run['id']}).json()['run_id']==run['id']
        bad=client.post('/api/v2/runs',json=dict(study['run_config'],revision_id=study['revision_id'],initial_cash=1000)).json()
        assert client.post(attach,json={'run_id':bad['id']}).status_code==400
        edit=client.patch('/api/v2/research/'+study['id'],json=dict(title='Corrected',question='Question',hypothesis='Hypothesis')).json()
        assert edit['title']=='Corrected' and edit['revision_id']==study['revision_id']
