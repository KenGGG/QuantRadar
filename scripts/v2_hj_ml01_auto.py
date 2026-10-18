"""Single-command, resumable OFFLINE research pipeline; never trades or tunes."""
import gzip
import json
import os
import re
import subprocess
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
from v2_hj_ml01 import OUT,check_sources,write

def command(name,args):
    path=OUT/'automation-logs'/(name+'.log');path.parent.mkdir(parents=True,exist_ok=True)
    env=dict(os.environ,OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',PYTHONUTF8='1')
    with path.open('wb') as log:
        p=subprocess.run([sys.executable]+args,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if p.returncode:raise RuntimeError(f'{name} failed, inspect {path}; inputs/results retained')
    print('PASS',name,flush=True)
    return path

def main():
    if not (OUT/'CONFIG.json').exists():command('freeze',['scripts/v2_hj_ml01.py','freeze'])
    check_sources()
    if not (OUT/'dataset_summary.json').exists():command('data',['scripts/v2_hj_ml01.py','build'])
    if not (OUT/'predictions_A.csv').exists() or not (OUT/'validation.csv').exists():command('models',['scripts/v2_hj_ml01.py','rolling'])
    command('native-accounts',['scripts/v2_hj_ml01_backtest.py','all'])
    command('event-diagnostics',['scripts/v2_hj_ml01_results.py','diagnostics'])
    command('ledger',['scripts/v2_hj_ml01_results.py','accounts'])
    command('independent-verification',['scripts/v2_hj_ml01_verify.py'])
    if not (OUT/'replay_verification.json').exists():command('replay',['scripts/v2_hj_ml01_replay.py'])
    replay=json.loads((OUT/'replay_verification.json').read_text(encoding='utf-8'))
    for row in replay['model_artifacts']:
        name=row['artifact'];left=(OUT/name).read_bytes();right=(OUT/'model_replay'/name).read_bytes()
        if name.endswith('.gz'):left=gzip.decompress(left);right=gzip.decompress(right)
        assert left==right,name
    for row in replay['native_csv']:
        assert (OUT/'runs'/row['case']/row['csv']).read_bytes()==(OUT/'replay'/row['case']/row['csv']).read_bytes()
    log=command('tests',['-m','pytest','tests/v2','-q','-o','cache_dir=var/hj-ml01-pytest-cache','--basetemp=var/hj-ml01-tests-auto'])
    text=log.read_text(encoding='utf-8');match=re.search(r'(\d+) passed',text);assert match
    write(OUT/'test_results.json',{'passed':int(match.group(1)),'log':str(log.relative_to(ROOT)),'command':'full tests/v2 suite','warnings':'pre-existing FastAPI TestClient deprecation'})
    command('report',['scripts/v2_hj_ml01_report.py'])
    write(OUT/'PIPELINE_DONE.json',{'study':'HJ-ETF-ML-01','offline_pipeline_complete':True,'formal_seven_fund_money_gate':'BLOCKED','do_not_deploy':True,'new_data_or_orders':False,'git_committed':False,'tests_passed':int(match.group(1))})
    # Hash logs only after the report subprocess has closed its output handle.
    from v2_hj_ml01_report import package
    package()
    print('COMPLETE: report delivered; formal seven-account data gate remains BLOCKED',flush=True)

if __name__=='__main__':main()
