"""等待独立seed任务原子交接，恢复总流程并调用独立审计后发布。"""
import json,subprocess,sys,time
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.kronos_canonical import write_json
OUT=ROOT/'var/kronos/reproduction-v3'


def main():
    protocol=json.loads((OUT/'protocol.json').read_text(encoding='utf-8'));seeds=protocol['random_protocol']['stability_seeds'];primary=seeds[0]
    jobs=[('trained',s) for s in seeds]+[('base',primary)]
    while True:
        done=[dict(model=m,seed=s) for m,s in jobs if (OUT/'models'/m/('seed-'+str(s))/'complete.json').is_file()]
        write_json(OUT/'progress.json',dict(stage='parallel_recompute',completed_runs=len(done),total_runs=len(jobs),active_runs=len(jobs)-len(done),completed=done,utc=datetime.now(timezone.utc).isoformat()))
        if len(done)==len(jobs):break
        time.sleep(15)
    model_python=ROOT/'var/kronos/venv/Scripts/python.exe';audit_python=ROOT/'.venv-v2/Scripts/python.exe'
    subprocess.run([str(model_python),str(ROOT/'scripts/v2_kronos_reproduce_v3.py')],cwd=ROOT,check=True)
    subprocess.run([str(audit_python),str(ROOT/'scripts/v2_kronos_audit_v3.py')],cwd=ROOT,check=True)
    print('ALL PREDECLARED RUNS AUDITED AND PUBLISHED',flush=True)


if __name__=='__main__':main()
