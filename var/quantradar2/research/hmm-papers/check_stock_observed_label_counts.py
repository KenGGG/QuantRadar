"""Count training labels whose closing quote was carried across nontrading days."""
from pathlib import Path
from collections import defaultdict
import json
import numpy as np
base=Path(__file__).resolve().parent
t=np.load(base/'stock-panel-trade-flags-v1/traded.npy')
e=np.load(base/'stock-panel-v2/eligible.npy')
assert (t|~e).all()
summary=defaultdict(lambda: {'samples':0,'removed':0,'decisions':0,'affected_decisions':0,'nontrading_label_max_per_decision':0})
rows=[]
for p in sorted((base/'stock-model-v2/training').glob('*.npz')):
    with np.load(p) as z:
        stock,start,end,label=z['identities'].T
    assert t[end,stock].all()
    removed=int((~t[label,stock]).sum())
    year=summary[p.stem[:4]]
    year['samples']+=len(stock)
    year['removed']+=removed
    year['decisions']+=1
    year['affected_decisions']+=int(removed>0)
    year['nontrading_label_max_per_decision']=max(removed,year['nontrading_label_max_per_decision'])
    rows.append({'date':p.stem,'samples':len(stock),'removed':removed})
(base/'STOCK_OBSERVED_LABEL_COUNTS.json').write_text(json.dumps({'years':summary,'decisions':rows},indent=2)+'\n')
print('all',len(rows),sum(r['samples'] for r in rows),sum(r['removed'] for r in rows),sum(r['removed']>0 for r in rows),'2009',summary['2009'])
