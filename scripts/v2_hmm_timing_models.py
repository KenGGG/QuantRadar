"""Frozen paper2 Gaussian-HMM experiments; no return-based seed selection."""
from pathlib import Path
import sys,json,hashlib,argparse,os,shutil
os.environ.setdefault('OMP_NUM_THREADS','1')
os.environ.setdefault('OPENBLAS_NUM_THREADS','1')
import numpy as np
import pandas as pd
from hmmlearn.hmm import GaussianHMM
from threadpoolctl import threadpool_limits
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.hmm_timing import (FEATURE_CONVENTIONS,PUBLISHED_FEATURES,causal_viterbi_states,
    virtual_state_wealth,state_pool_signals,timing_book,timing_metrics,feature_score)
BASE=ROOT/'var/quantradar2/research/hmm-papers'

def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',default='timing-models-v2');parser.add_argument('--parent');parser.add_argument('--smoke',action='store_true');args=parser.parse_args()
    if Path(args.output).name!=args.output:raise ValueError('Study directory required')
    out=BASE/args.output;out.mkdir(exist_ok=True)
    code=[Path(__file__),ROOT/'backend/quantradar2/hmm_timing.py']
    plan={'seed':20261108,'iterations':2000,'tol':.001,'covariance':'diag','smoke':args.smoke,
        'input_manifest_sha256':digest(BASE/'timing-inputs-v1/manifest.json'),
        'code':{str(p.relative_to(ROOT)):digest(p) for p in code},
        'assumptions':['Train-only mean/population-std scaling; fixed seed, no best-return restart.',
          'Causal Viterbi terminal-prefix states; signal at close executes next open.',
          'Feature screen uses static training-end profitable pool; full fitted training model is retrospective within training.',
          'Equation10 all-path floor primary; oracle uses future information and is diagnostic only.',
          'Fractional index units, 0.15% each side; ETF native execution is separate.']}
    parent=BASE/args.parent if args.parent else None
    if parent:
        old=json.loads((parent/'plan.json').read_text())
        if any(old[k]!=plan[k] for k in ['seed','iterations','tol','covariance','smoke','input_manifest_sha256','assumptions']):raise ValueError('Incompatible predecessor')
        for filename,path in [('producing-runner.py',Path('scripts/v2_hmm_timing_models.py')),('producing-core.py',Path('backend/quantradar2/hmm_timing.py'))]:
            if digest(parent/filename)!=old['code'][str(path)]:raise ValueError('Missing predecessor code identity')
        plan['predecessor_plan_sha256']=digest(parent/'plan.json')
        plan['predecessor_reuse']='Only complete per-case results with every recorded file hash checked; same numerical configuration. Nonfinite fits recorded as failures, no new seed.'
    pp=out/'plan.json'
    if pp.exists() and json.loads(pp.read_text())!=plan:raise ValueError('Frozen plan changed')
    pp.write_text(json.dumps(plan,indent=2)+'\n')
    records=[]
    with threadpool_limits(limits=1):
      for market,start,split in [('CSI300','2005-01-01','2013-12-31'),('SP500','2000-01-01','2006-12-31')]:
        frame=pd.read_csv(BASE/f'timing-inputs-v1/{market}.csv',index_col='date').loc[start:]
        train=frame.index<=split;ntrain=int(train.sum());test_start=frame.index[ntrain]
        # Published-six branch remains fixed even if local feature screening differs.
        groups=[(f,[f]) for f in FEATURE_CONVENTIONS] if market=='CSI300' else []
        groups.append(('published_six',PUBLISHED_FEATURES))
        if args.smoke:groups=[('published_six',PUBLISHED_FEATURES)]
        for name,features in groups:
          for states in ([2] if args.smoke else range(2,14)):
            key=f'{market}-{name}-{states}';directory=out/key;directory.mkdir(exist_ok=True)
            resultpath=directory/'result.json'
            predecessor=parent/key/'result.json' if parent else None
            if not resultpath.exists() and predecessor and predecessor.exists():
                cached=json.loads(predecessor.read_text())
                if cached['features']==features:
                    for filename,identity in cached['files'].items():
                        if digest(predecessor.parent/filename)!=identity:raise ValueError('Corrupt predecessor artifact')
                    for source in predecessor.parent.iterdir():
                        if source.is_file():shutil.copyfile(source,directory/source.name)
            if resultpath.exists():
                result=json.loads(resultpath.read_text())
                if result['features']!=features:raise ValueError('Frozen result has different features')
                records.append(result);continue
            raw=frame[features].to_numpy();mean=raw[train].mean(axis=0);std=raw[train].std(axis=0)
            if not np.isfinite(raw).all() or (std<=0).any():raise ValueError('Invalid feature scale')
            x=(raw-mean)/std
            model=GaussianHMM(n_components=states,covariance_type='diag',n_iter=2000,tol=.001,random_state=20261108)
            model.fit(x[train]);history=list(model.monitor_.history)
            valid=(np.isfinite(history).all() and all(np.isfinite(a).all() for a in [model.startprob_,model.transmat_,model.means_,model._covars_])
                and np.allclose(model.transmat_.sum(axis=1),1) and (model._covars_>0).all())
            if not valid:
                result={'id':key,'market':market,'features':features,'states':states,'status':'FAILED_NONFINITE_FIT',
                    'iterations':model.monitor_.iter,'history':[float(v) if np.isfinite(v) else str(v) for v in history],
                    'variants':{},'static_feature_score':None,'strict_reproduction_accepted':False}
                resultpath.write_text(json.dumps(result,indent=2,allow_nan=False)+'\n');records.append(result)
                print(json.dumps({'id':key,'status':result['status']}),flush=True);continue
            forecasts=causal_viterbi_states(model,x)
            np.savez(directory/'model.npz',startprob=model.startprob_,transmat=model.transmat_,means=model.means_,covars=model._covars_,scale_mean=mean,scale_std=std)
            wealth,low,high=virtual_state_wealth(frame.open,frame.close,forecasts,states)
            pd.DataFrame({'date':frame.index,'forecast':forecasts}).to_csv(directory/'states.csv',index=False)
            variants={}
            for mode in ['static','dynamic','oracle']:
                signals,masks=state_pool_signals(forecasts,wealth,low,high,ntrain-1,mode=mode)
                ledger,trades=timing_book(frame,pd.Series(signals,index=frame.index),start=test_start)
                ledger.to_csv(directory/f'{mode}-daily.csv',index=False,float_format='%.17g')
                trades.to_csv(directory/f'{mode}-trades.csv',index=False,float_format='%.17g')
                variants[mode]={'metrics':timing_metrics(ledger,trades),'initial_pool':np.flatnonzero(masks[ntrain-1]).tolist(),
                    'terminal_pool':np.flatnonzero(masks[-1]).tolist(),'future_information':mode=='oracle'}
            m=variants['static']['metrics']
            score=feature_score(m['annual_pct'],m['drawdown_pct'],m['sharpe'] if m['sharpe'] is not None else np.nan,m['win_pct'] if m['win_pct'] is not None else np.nan,m['opens'])
            result={'id':key,'market':market,'features':features,'states':states,'iterations':model.monitor_.iter,
                'tolerance_reached':len(history)>1 and history[-1]-history[-2]<.001,
                'history':history,'variants':variants,'static_feature_score':score,
                'files':{p.name:digest(p) for p in directory.iterdir() if p.is_file()},'strict_reproduction_accepted':False}
            resultpath.write_text(json.dumps(result,indent=2,allow_nan=False)+'\n');records.append(result)
            print(json.dumps({'id':key,'iterations':model.monitor_.iter,'static_score':score}),flush=True)
    if {str(p.relative_to(ROOT)):digest(p) for p in code}!=plan['code']:raise ValueError('Producing code changed')
    (out/'result.json').write_text(json.dumps({'status':'MODEL_DIAGNOSTIC','strict_reproduction_accepted':False,'records':records},indent=2,allow_nan=False)+'\n')

if __name__=='__main__':main()
