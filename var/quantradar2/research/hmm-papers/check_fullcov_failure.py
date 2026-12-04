"""Check the stopped full-covariance fit with the upstream sequential E-step."""
import json
from pathlib import Path
import numpy as np
from fit_fullcov_2009 import BASE, worker, GMMHMM, threadpool_limits

panel=BASE/'stock-panel-v2'
out=BASE/'stock-fullcov-2009-v1'
day='2009-05-22'
dates=json.loads((panel/'dates.json').read_bytes())
args=[np.load(panel/(name+'.npy'),mmap_mode='r') for name in ('features','economic_close','member','eligible')]
x,ids=worker.rolling_up_sequences(*args,dates.index(day))
model=GMMHMM(n_components=3,n_mix=2,covariance_type='full',random_state=20261108,n_iter=2000,tol=.001,min_covar=.001,implementation='log')
with threadpool_limits(limits=1):
    model.fit(x.reshape(-1,x.shape[-1]),lengths=np.full(len(x),x.shape[1],dtype=int))
a=np.array(model.monitor_.history)
with np.load(out/'models'/(day+'.npz')) as z:
    b=z['history']
np.testing.assert_allclose(a,b,rtol=1e-9,atol=1e-7)
receipt={'date':day,'iterations':len(a),'sequential_last_delta':float(a[-1]-a[-2]),'batched_last_delta':float(b[-1]-b[-2]),'likelihood_path_max_abs_difference':float(np.max(abs(a-b)))}
(out/'upstream-failure-check.json').write_text(json.dumps(receipt,indent=2)+'\n')
print(receipt)
