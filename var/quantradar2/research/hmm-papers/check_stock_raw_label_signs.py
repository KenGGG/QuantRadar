"""Count paper 1 five-day UP label sign differences under raw closes."""
from pathlib import Path
import json
import numpy as np
base=Path(__file__).resolve().parent
panel=base/'stock-panel-v2'
x,e,m,eligible=[np.load(panel/(name+'.npy'),mmap_mode='r') for name in ('features','economic_close','member','eligible')]
raw=np.load(base/'stock-panel-raw-close-v1/raw_close.npy',mmap_mode='r')
dates=json.loads((panel/'dates.json').read_bytes())
counts=[]
for p in sorted((base/'stock-model-v2/training').glob('*.npz')):
    day=p.stem
    t=dates.index(day)
    add=drop=ties=raw_ties=baseline=0
    max_tiny=0.
    min_real=1.
    for k in range(1,11):
        end=t-k*5
        label=end+5
        ok=m[end]&eligible[end]&np.isfinite(x[end-9:end+1]).all(axis=(0,2))&(e[end]>0)
        canonical=ok&(e[label]>e[end])
        alternate=ok&(raw[label]>raw[end])
        baseline+=canonical.sum()
        add+=(alternate&~canonical).sum()
        drop+=(canonical&~alternate).sum()
        tiny=canonical&np.isclose(e[label],e[end],rtol=1e-13,atol=0)
        ulp_tie=canonical&(e[label]<=e[end]*(1+32*np.finfo(np.float64).eps))
        np.testing.assert_array_equal(tiny,ulp_tie)
        ties+=tiny.sum()
        raw_ties+=(tiny&(raw[label]==raw[end])).sum()
        ratio=np.divide(e[label],e[end],out=np.zeros_like(e[end]),where=e[end]>0)-1
        max_tiny=max(max_tiny,float(np.max(ratio[tiny],initial=0.)))
        min_real=min(min_real,float(np.min(ratio[canonical&~tiny],initial=1.)))
    with np.load(p) as z:
        assert baseline==len(z['identities'])
    counts.append({'date':day,'baseline':int(baseline),'added':int(add),'removed':int(drop),'canonical_positive_relative_le_1e_13':int(ties),'tiny_economic_exact_raw_ties':int(raw_ties),'max_tiny_relative':max_tiny,'min_other_positive_relative':min_real})
keys=('baseline','added','removed','canonical_positive_relative_le_1e_13','tiny_economic_exact_raw_ties')
summ={case:{key:sum(r[key] for r in counts if case=='all' or r['date'].startswith(case)) for key in keys} for case in ('all','2009')}
(base/'STOCK_RAW_LABEL_SIGN_COUNTS.json').write_text(json.dumps({'summary':summ,'decisions':counts},indent=2)+'\n')
print(summ,max(r["max_tiny_relative"] for r in counts),min(r["min_other_positive_relative"] for r in counts))


