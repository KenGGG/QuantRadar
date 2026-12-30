"""Measure the separate effect of floating tie noise on frozen RankIC."""
from pathlib import Path
import json
import numpy as np
from scipy.stats import spearmanr
base=Path(__file__).resolve().parent
panel=base/'stock-panel-v2'
dates=json.loads((panel/'dates.json').read_bytes())
close=np.load(panel/'economic_close.npy',mmap_mode='r')
rows=[]
for p in sorted((base/'stock-model-v2/scores').glob('*.npz')):
    t=dates.index(p.stem)
    if t+5>=len(dates):
        continue
    with np.load(p) as z:
        s,i=z['scores'],z['indices']
    ret=close[t+5,i]/close[t,i]-1
    ties=(abs(ret)<=32*np.finfo(np.float64).eps)&(ret!=0)
    old=float(spearmanr(s,ret,nan_policy='omit').statistic)
    new=float(spearmanr(s,np.where(ties,0.,ret),nan_policy='omit').statistic)
    rows.append({'date':p.stem,'machine_ties':int(ties.sum()),'ic_original':old,'ic_machine_ties_zero':new})
summary={'dates':len(rows),'ties':sum(r['machine_ties'] for r in rows),
    'mean_ic_original':float(np.mean([r['ic_original'] for r in rows])),
    'mean_ic_machine_ties_zero':float(np.mean([r['ic_machine_ties_zero'] for r in rows])),
    'max_abs_ic_difference':max(abs(r['ic_original']-r['ic_machine_ties_zero']) for r in rows)}
(base/'STOCK_IC_MACHINE_TIES.json').write_text(json.dumps({'summary':summary,'decisions':rows},indent=2)+'\n')
print(summary)
