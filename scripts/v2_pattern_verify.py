"""Independent final evidence checks over real model/Optuna/BulletTrade artifacts."""
import hashlib
import json
from pathlib import Path
import sys
import optuna
import pandas as pd
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.api import create_app,RunInput
from quantradar2.pattern_research.execution import State,decide


def main():
    app=create_app(worker=False);service=app.state.pattern_automation
    body=next(s for s in service.sessions() if s['submission_key']=='arv2-acceptance-20261017-validated')
    assert body['status']=='SUCCEEDED',body['status']
    directory=service.directory(body['id'])
    assert len(body['rounds'])>=2
    before=len(service.store.runs(1000))
    checks=[]
    for i,row in enumerate(body['rounds']):
        response=json.loads((directory/'model'/str(i)/'response.json').read_text(encoding='utf-8'))
        assert response['session_id'] and response['tokens']['total']>0
        assert row['parent']==(i-1 if i else None)
        study=optuna.load_study(study_name=row['study'],storage='sqlite:///'+str(directory/'optuna.sqlite3'))
        trial=study.trials[row['trial']]
        assert trial.state==optuna.trial.TrialState.COMPLETE
        assert abs(trial.value-row['objective'])<1e-12
        run=service.store.run(row['run_id']);assert run['status']=='SUCCEEDED'
        config={k:v for k,v in run['request'].items() if k in RunInput.model_fields and k!='revision_id'}
        assert service.submit(body['id'],'round-'+str(i),run['revision_id'],config)==row['run_id']
        predictions=json.loads((Path(row['prediction']['path'])/'predictions.json').read_bytes())
        assert all(p['label_available_until']<=p['trained_until']<p['as_of']<p['earliest_execution_time'] for p in predictions)
        assert all(event['end']<=fold['trained_until'][:10] for fold in row['prediction']['folds'] for event in fold.get('pattern_events',[]))
        checks.append(dict(round=i,model_session=response['session_id'],trial=row['trial'],run_id=row['run_id'],predictions=len(predictions)))
    assert len(service.store.runs(1000))==before
    from quantradar2.prepared import decode_frame
    market=json.loads((directory/'data/market.json').read_bytes())
    frame=decode_frame(market['frames'][body['config']['seed_security']])
    query=frame.loc[body['config']['seed_start']:body['config']['seed_end'],'close'].to_numpy()
    z=lambda x:(x-x.mean())/x.std(ddof=0)
    errors=[]
    for security,rows in body['matches'].items():
        values=decode_frame(market['frames'][security]).close.to_numpy()
        for row in rows[:3]:
            reference=float(np.linalg.norm(z(query)-z(values[row['start']:row['end']+1])))
            error=abs(reference-row['distance']);assert error<5e-5
            errors.append(error)
    assert len(body['validation'])>=8
    for row in body['validation'].values():assert service.store.run(row['run_id'])['status']=='SUCCEEDED'
    # No sealed labels/returns were fed into model prompts, including round two.
    for prompt in (directory/'model').glob('*/prompt.txt'):
        text=prompt.read_text(encoding='utf-8')
        assert 'pattern_query' not in text and 'sealed_prediction' not in text
    source=service.store.revision(body['revision_id'])['source'];namespace={};exec(source,namespace)
    for family in ['fixed','ma','trailing']:
        for held in [True,False]:
            obs=dict(score=.8,close=9,ma=10);rules=dict(body['sealed_choice']['rules'],exit=family)
            original=State(phase='HOLD' if held else 'OBSERVE',held_bars=25,peak_close=12)
            a,sa=decide(original,obs,rules,held)
            b,sb=namespace['decide'](namespace['State'](**vars(original)),obs,rules,held)
            assert (a,vars(sa))==(b,vars(sb))
    old=ROOT/'docs/research/hj-etf-ml-01'
    manifest=json.loads((old/'PACKAGE_SHA256.json').read_text(encoding='utf-8'))['artifacts']
    assert all(hashlib.sha256((old/name).read_bytes()).hexdigest()==digest for name,digest in manifest.items())
    evidence=dict(session_id=body['id'],rounds=checks,validation_accounts={k:r['run_id'] for k,r in body['validation'].items()},
                  submission_recovery_no_duplicates=True,temporal_and_mature_labels=True,
                  frozen_strategy_scan_decisions=True,protected_old_artifacts=len(manifest),
                  real_mass_comparisons=len(errors),real_mass_max_error=max(errors),
                  conclusion=body['conclusion'],formal_account_result=body['qualification']['formal_account_result'])
    (ROOT/'var/research-v2/final-verification.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
    service.export(body['id'])
    print(json.dumps(evidence,ensure_ascii=False))


if __name__=='__main__':main()
