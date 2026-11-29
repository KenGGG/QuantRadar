"""Read-only access to actual strategy-evaluation outputs."""
from ..core.errors import NotFoundError
import json
from pathlib import Path
import pandas as pd
from ..dynamic_prepared import sha

def folder(runtime):return runtime.root/'research/small-three-positive-evaluation'

def summary(runtime):
    root=folder(runtime);report=root/'summary.json';manifest=root/'artifacts.json'
    if report.exists() and manifest.exists():
        files=json.loads(manifest.read_text(encoding='utf-8'))
        if sha(report)!=files['summary.json']:raise ValueError('Evaluation summary checksum mismatch')
        return json.loads(report.read_text(encoding='utf-8'))
    if not (root/'plan.json').exists():return {'status':'NOT_STARTED','cases':[],'completed':0,'planned':0}
    plan=json.loads((root/'plan.json').read_text(encoding='utf-8'));cases=[]
    for case in plan['cases']:
        p=root/'cases'/case['id'];state='SUCCEEDED' if (p/'complete.json').exists() else 'FAILED' if (p/'failure.json').exists() else 'RUNNING' if (p/'case.json').exists() else 'QUEUED'
        if state=='SUCCEEDED':
            completed=json.loads((p/'complete.json').read_text(encoding='utf-8'))
            if sha(p/'summary.json')!=completed['files']['summary.json']:raise ValueError('Evaluation case checksum mismatch')
            cases.append(dict(json.loads((p/'summary.json').read_text(encoding='utf-8')),status=state))
        else:cases.append(dict(case,status=state))
    baseline=next((c for c in cases if c['id']=='baseline' and 'return_pct' in c),None)
    if baseline:
        for case in cases:
            if 'return_pct' in case:case['delta_return_pp']=case['return_pct']-baseline['return_pct']
    groups=root/'baseline_attribution_groups.csv';assets=root/'baseline_attribution_assets.csv'
    return dict(status='RUNNING',plan=plan,cases=cases,completed=sum(c['status']=='SUCCEEDED' for c in cases),planned=len(cases),
        attribution_groups=pd.read_csv(groups).to_dict('records') if groups.exists() else [],
        attribution_etfs=pd.read_csv(assets).query("group == 'ETF'").to_dict('records') if assets.exists() else [],curves=[],attribution_curve=[])

def artifact(runtime,name):
    root=folder(runtime).resolve();manifest=root/'artifacts.json'
    if not manifest.exists():raise NotFoundError(name)
    files=json.loads(manifest.read_text(encoding='utf-8'))
    if name not in files:raise NotFoundError(name)
    path=(root/name).resolve()
    if not path.is_relative_to(root) or not path.is_file() or sha(path)!=files[name]:raise ValueError('Evaluation artifact checksum mismatch')
    return path
