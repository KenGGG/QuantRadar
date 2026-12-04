"""Run the paper1 rolling GMM-HMM protocol on a frozen diagnostic panel.

No hidden source replacement, no live QMT access, no tuning to published returns.
This is the factor/selection stage; native execution acceptance is separate.
"""
from pathlib import Path
import argparse
import hashlib
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.hmm_reproduction import LEGACY_LABEL_RULE,select_decile
from v2_hmm_continue_worker import calculate
BASE=ROOT/'var/quantradar2/research/hmm-papers'


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def dump(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--limit',type=int)
    parser.add_argument('--output',default='stock-model-converged-v1');parser.add_argument('--workers',type=int,default=1);args=parser.parse_args()
    if not 1<=args.workers<=16:raise ValueError('Worker count out of bounds')
    if Path(args.output).name!=args.output:raise ValueError('Output must be a study subdirectory name')
    panel=BASE/'stock-panel-v1';out=BASE/args.output;out.mkdir(parents=True,exist_ok=True)
    if (out/'result.json').exists():raise SystemExit('Completed immutable result retained')
    for folder in ['factors','models','training','scores']:(out/folder).mkdir(exist_ok=True)
    panel_manifest=json.loads((panel/'manifest.json').read_text(encoding='utf-8'))
    for name,identity in panel_manifest['output_identity'].items():
        if digest(panel/name)!=identity:raise ValueError('Altered frozen panel output: '+name)
    dates=json.loads((panel/'dates.json').read_text(encoding='utf-8'))
    symbols=np.asarray(json.loads((panel/'symbols.json').read_text(encoding='utf-8')))
    features=np.load(panel/'features.npy',mmap_mode='r');close=np.load(panel/'economic_close.npy',mmap_mode='r')
    member=np.load(panel/'member.npy',mmap_mode='r');eligible=np.load(panel/'eligible.npy',mmap_mode='r')
    start=dates.index('2007-02-01');decisions=list(range(start,len(dates),5))
    if args.limit is not None:decisions=decisions[:args.limit]
    initial_plan=BASE/'stock-model-v1/plan.json'
    label_rule=(json.loads(initial_plan.read_text(encoding='utf-8')).get('label_rule',LEGACY_LABEL_RULE)
                if initial_plan.is_file() else LEGACY_LABEL_RULE)
    plan={'panel_manifest_sha256':digest(panel/'manifest.json'),
        'code_sha256':digest(Path(__file__)),'model_code_sha256':digest(ROOT/'backend/quantradar2/hmm_reproduction.py'),
        'batched_estep_sha256':digest(ROOT/'backend/quantradar2/hmm_batched.py'),
        'worker_sha256':digest(ROOT/'scripts/v2_hmm_continue_worker.py'),
        'seed':20261108,'components':3,'mixtures':2,'covariance':'diag','iterations':2000,'tolerance':.001,
        'initial_model_result_sha256':digest(BASE/'stock-model-v1/result.json'),
        'convergence_policy':'continue same seed/checkpoints to likelihood improvement below0.001; maximum total2000, no return-based selection',
        'horizon':5,'periods':10,'length':10,'label_rule':label_rule,'dates':[dates[t] for t in decisions],
        'status':'DIAGNOSTIC_DATA_GAPS_NOT_STRICT_REPRODUCTION',
        'library':__import__('hmmlearn').__version__,
        'execution':'factor and theoretical selection only; native accounts not yet run'}
    if (out/'plan.json').exists() and json.loads((out/'plan.json').read_text(encoding='utf-8'))!=plan:
        raise ValueError('Checkpoint identities differ; use a new output')
    dump(out/'plan.json',plan)
    held=[];records=[];began=time.monotonic()
    jobs=[(str(panel),str(out),t,plan['seed'],plan['iterations'],plan['tolerance']) for t in decisions]
    # Fits depend only on frozen past data; incumbent selection is then applied
    # sequentially below. Parallel fitting cannot change the retention state.
    pool=ProcessPoolExecutor(max_workers=args.workers) if args.workers>1 else None
    fitted=pool.map(calculate,jobs) if pool else map(calculate,jobs)
    for i,(t,fit_record) in enumerate(zip(decisions,fitted)):
        date=dates[t];factor_path=out/'factors'/(date+'.csv');checkpoint=out/'models'/(date+'.json')
        if checkpoint.exists():
            record=json.loads(checkpoint.read_text(encoding='utf-8'))
            if digest(factor_path)!=record['factor_sha256']:raise ValueError('Altered checkpoint factor')
            if digest(out/'models'/(date+'.npz'))!=record['model_sha256']:raise ValueError('Altered checkpoint model')
            if digest(out/'training'/(date+'.npz'))!=record['training_identity_sha256']:raise ValueError('Altered checkpoint samples')
            held=pd.read_csv(factor_path).query('selected==True').symbol.tolist()
            records.append(record)
            continue
        with np.load(out/'scores'/(date+'.npz')) as captured:
            indices,score=captured['indices'],captured['scores']
        weights,audit=select_decile(pd.Series(score,index=symbols[indices]),held)
        audit.index.name='symbol';audit['weight']=weights.reindex(audit.index).fillna(0)
        future=t+5
        ic=None
        if future<len(dates):
            returns=close[future,indices]/close[t,indices]-1
            audit['next5_return']=pd.Series(returns,index=symbols[indices])
            ic=float(spearmanr(score,returns,nan_policy='omit').statistic)
            if not np.isfinite(ic):ic=None
        else:audit['next5_return']=np.nan
        audit.to_csv(factor_path,lineterminator='\n',float_format='%.17g')
        record=fit_record|{'selected':len(weights),'rank_IC':ic,'factor_sha256':digest(factor_path)}
        dump(checkpoint,record);records.append(record);held=weights.index.tolist()
        progress={'completed':i+1,'total':len(decisions),'date':date,'elapsed_seconds':time.monotonic()-began,
            'latest_label_end':record['latest_label_end'],'prediction_stocks':len(indices),'IC':ic}
        dump(out/'progress.json',progress);print(json.dumps(progress),flush=True)
    if pool:pool.shutdown()
    result={'status':'FACTOR_STAGE_COMPLETE_DIAGNOSTIC','decisions':len(records),'first':records[0]['date'],
        'last':records[-1]['date'],'full_requested_dates':args.limit is None,
        'mean_IC':float(np.mean([r['rank_IC'] for r in records if r['rank_IC'] is not None])),
        'std_IC_ddof1':float(np.std([r['rank_IC'] for r in records if r['rank_IC'] is not None],ddof=1)) if len(records)>1 else None,
        'strict_reproduction_accepted':False,'industry_neutral_available':False,'native_account_complete':False,
        'records':records}
    dump(out/'result.json',result)
    print(json.dumps({k:v for k,v in result.items() if k!='records'}),flush=True)


if __name__=='__main__':main()
