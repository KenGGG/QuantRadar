import sys,json
from pathlib import Path
sys.path.insert(0,'backend')
from quantradar2.hmm_timing import *
import pandas as pd
import numpy as np
p=Path('var/quantradar2/research/hmm-papers')
result={}
for m,n,split in [('CSI300',9,'2013-12-31'),('SP500',4,'2006-12-31')]:
 d=p/'timing-models-v3'/f'{m}-published_six-{n}'
 bars=pd.read_csv(p/'timing-inputs-v1'/f'{m}.csv').merge(pd.read_csv(d/'states.csv'),on='date',validate='one_to_one')
 f=bars.forecast.to_numpy(); cut=int((bars.date<=split).sum()); start=bars.date.iloc[cut]
 op=bars.open.to_numpy(); cl=bars.close.to_numpy()
 base=virtual_state_wealth(op,cl,f,n)
 realized=np.ones((len(f),n)); cash=np.ones(n); units=np.zeros(n); prev=-1
 for t in range(1,len(f)):
  k=f[t-1]
  if prev!=k:
   if prev>=0:
    cash[prev]=units[prev]*op[t]*(1-.0015)
   units[k]=cash[k]/(op[t]*(1+.0015))
   prev=k
  realized[t]=cash
 rw=(realized,np.minimum.accumulate(realized-1,axis=0),np.maximum.accumulate(realized-1,axis=0))
 rows={}
 for label,w in [('marked',base),('closed_trades',rw)]:
  for mode in ['dynamic','static','oracle']:
   sig,mask=state_pool_signals(f,*w,cut-1,mode=mode)
   book,trades=timing_book(bars.set_index('date'),pd.Series(sig,index=bars.date),start=start)
   rows[label+'_'+mode]=dict(timing_metrics(book,trades),pool_at_split=int(mask[cut-1].sum()),pool_at_end=int(mask[-1].sum()))
 result[m]=rows
print(json.dumps({m:{k:[round(v['return_pct'],4),v['opens'],v['closes'],v['pool_at_split'],v['pool_at_end']] for k,v in rows.items()} for m,rows in result.items()},indent=2))
(p/'TIMING_BR_REALIZED_POOL_DIAGNOSTIC.json').write_text(json.dumps(result,indent=2))

