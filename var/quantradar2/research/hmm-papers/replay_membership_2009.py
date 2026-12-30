from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import json
import numpy as np
from quantradar2.hmm_reproduction import rolling_up_sequences,fit_stock_hmm,sequence_log_likelihood

BASE=Path(__file__).resolve().parent
PANEL=BASE/'stock-panel-v2'
MODEL=BASE/'stock-model-v2'
OUTPUT=BASE/'stock-membership-2009-v1'

def fit(day):
    dest=OUTPUT/(day+'.npz')
    if dest.exists(): return day
    dates=json.loads((PANEL/'dates.json').read_bytes()); t=dates.index(day)
    x,c,mem,eligible=[np.load(PANEL/(n+'.npy'),mmap_mode='r') for n in ('features','economic_close','member','eligible')]
    seq,ids=rolling_up_sequences(x,c,mem,eligible,t)
    keep=mem[t,np.asarray(ids)[:,0]]
    with np.load(MODEL/'scores'/(day+'.npz')) as raw:
        ix,old=raw['indices'],raw['scores']
    if keep.all():
        score=old; delta=0.; iterations=0
    else:
        model=fit_stock_hmm(seq[keep],iterations=2000)
        score=sequence_log_likelihood(model,x[t-9:t+1,ix,:].transpose(1,0,2))
        delta=model.monitor_.history[-1]-model.monitor_.history[-2]
        iterations=model.monitor_.iter
    np.savez_compressed(dest,indices=ix,base=old,scores=score,removed=int((~keep).sum()),iterations=iterations,delta=delta)
    return day

if __name__=='__main__':
    OUTPUT.mkdir(exist_ok=True)
    dates=sorted(p.stem for p in (MODEL/'scores').glob('2009-*.npz'))
    assert len(dates)==49
    with ProcessPoolExecutor(max_workers=4) as pool:
        for day in pool.map(fit,dates): print(day,flush=True)
