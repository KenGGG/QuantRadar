"""Fixed MA pairs and train-only k-means paper2 controls, no parameter search."""
from pathlib import Path
from itertools import combinations
import argparse,os,sys,json,hashlib
os.environ.setdefault('OMP_NUM_THREADS','1')
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from threadpoolctl import threadpool_limits
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.hmm_timing import PUBLISHED_FEATURES,virtual_state_wealth,state_pool_signals,timing_book,timing_metrics
BASE=ROOT/'var/quantradar2/research/hmm-papers'
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',choices=['timing-controls-v2'],default='timing-controls-v2')
    OUT=BASE/parser.parse_args().output
    if (OUT/'result.json').exists():raise SystemExit('Existing controls retained')
    OUT.mkdir(exist_ok=True);records=[]
    paths=[Path(__file__),ROOT/'backend/quantradar2/hmm_timing.py',BASE/'timing-inputs-v1/manifest.json']
    identities={str(p):digest(p) for p in paths}
    for market,start,split in [('CSI300','2005-01-01','2013-12-31'),('SP500','2000-01-01','2006-12-31')]:
        warm=pd.read_csv(BASE/f'timing-inputs-v1/{market}.csv',index_col='date');frame=warm.loc[start:]
        training=frame.index<=split;ntrain=int(training.sum());test_start=frame.index[ntrain]
        cases=[]
        for fast,slow in combinations([5,10,20,30,60],2):
            signal=(warm.close.rolling(fast).mean()>warm.close.rolling(slow).mean()).astype(int).reindex(frame.index)
            cases.append((f'MA{fast}_{slow}',signal,False))
        raw=frame[PUBLISHED_FEATURES].to_numpy();mean=raw[training].mean(axis=0);std=raw[training].std(axis=0);x=(raw-mean)/std
        if not np.isfinite(x).all() or (std<=0).any():raise ValueError('Invalid control features')
        with threadpool_limits(limits=1):
          for states in range(2,14):
            model=KMeans(n_clusters=states,n_init=10,random_state=20261108).fit(x[training]);pred=model.predict(x)
            directory=OUT/f'{market}-kmeans-{states}';directory.mkdir(exist_ok=True)
            np.savez(directory/'model.npz',centers=model.cluster_centers_,scale_mean=mean,scale_std=std)
            wealth,low,high=virtual_state_wealth(frame.open,frame.close,pred,states)
            for mode in ['static','dynamic','oracle']:
                signal,_=state_pool_signals(pred,wealth,low,high,ntrain-1,mode=mode)
                cases.append((f'kmeans-{states}-{mode}',pd.Series(signal,index=frame.index),mode=='oracle'))
        cases.append(('buy_hold',pd.Series(1,index=frame.index),False))
        for name,signal,future in cases:
            directory=OUT/f'{market}-{name}';directory.mkdir(exist_ok=True)
            ledger,trades=timing_book(frame,signal,start=test_start)
            ledger.to_csv(directory/'daily.csv',index=False,float_format='%.17g')
            trades.to_csv(directory/'trades.csv',index=False,float_format='%.17g')
            records.append({'id':market+'-'+name,'market':market,'future_information':future,'metrics':timing_metrics(ledger,trades),
                'files':{str(p.relative_to(OUT)):digest(p) for p in directory.iterdir() if p.is_file()}})
    if identities!={str(p):digest(p) for p in paths}:raise ValueError('Producing inputs changed')
    (OUT/'result.json').write_text(json.dumps({'status':'CONTROL_DIAGNOSTIC','strict_reproduction_accepted':False,'records':records,
        'sources':identities,'assumptions':['MA signal fast mean > slow mean at close, next-open trade;10 fixed pairs.',
        'Kmeans published six fixed features, train-only scaler/centers, nearest centroid on test; seed20261108,n_init10.',
        'State pools share explicit equation10 conventions with HMM; oracle uses future information.',
        'Both sides0.15%, fractional index units, same evaluation dates as HMM.']},indent=2,allow_nan=False)+'\n')
    print(json.dumps({'controls':len(records),'status':'complete'}))

if __name__=='__main__':main()
