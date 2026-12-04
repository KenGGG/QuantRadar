from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd

BASE=Path(__file__).resolve().parent
ROOT=BASE.parents[3]
sys.path.insert(0,str(ROOT/'scripts'))
import v2_hmm_stock_worker as worker
from quantradar2.hmm_reproduction import rolling_up_sequences

def exclude_machine_ties(features, closes, member, eligible, t):
    x,ids=rolling_up_sequences(features,closes,member,eligible,t)
    keep=np.array([closes[end,stock] > closes[start,stock]*(1+1e-13) for stock,_,start,end in ids])
    return x[keep],[row for row,yes in zip(ids,keep) if yes]

worker.rolling_up_sequences=exclude_machine_ties
calculate=worker.calculate

def run(day):
    panel=BASE/'stock-panel-v2'
    output=BASE/'stock-label-ties-2009-v1'
    base=BASE/'stock-model-v2'
    dates=json.loads((panel/'dates.json').read_bytes())
    t=dates.index(day)
    rec=calculate((str(panel),str(output),t,20261108,2000,.001))
    assert rec['positive_improvement_within_tolerance'], rec
    with np.load(base/'scores'/(day+'.npz')) as old, np.load(output/'scores'/(day+'.npz')) as new:
        np.testing.assert_array_equal(old['indices'],new['indices'])
        old_score,new_score=old['scores'],new['scores']
        close=np.load(panel/'economic_close.npy',mmap_mode='r')
        fwd=close[t+5,new['indices']]/close[t,new['indices']]-1
        n=len(fwd)//10
        a,b=np.argsort(old_score)[-n:],np.argsort(new_score)[-n:]
        rec.update(rank_agreement=pd.Series(old_score).corr(pd.Series(new_score),method='spearman'),top_overlap=len(set(a)&set(b)),top_size=n,
                   rank_ic_old=pd.Series(old_score).corr(pd.Series(fwd),method='spearman'),rank_ic_new=pd.Series(new_score).corr(pd.Series(fwd),method='spearman'),
                   top_return_old=float(100*fwd[a].mean()),top_return_new=float(100*fwd[b].mean()))
    return rec

if __name__=='__main__':
    output=BASE/'stock-label-ties-2009-v1'
    for folder in ('models','training','scores'):
        (output/folder).mkdir(parents=True,exist_ok=True)
    days=sorted(p.stem for p in (BASE/'stock-model-v2/scores').glob('2009-*.npz')); assert len(days)==49
    with ProcessPoolExecutor(max_workers=4) as pool:
        rows=[]; [rows.append(row) or print(row["date"], row["iterations"], flush=True) for row in pool.map(run,days)]
    (output/'result.json').write_text(json.dumps(rows,indent=2,allow_nan=True)+'\n')
    print(json.dumps(rows,indent=2))



