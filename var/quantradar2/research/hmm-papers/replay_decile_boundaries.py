"""Paper 1 §4.1 near-equal decile and integer holding-count sensitivity."""
from pathlib import Path
import json
import numpy as np
import pandas as pd
from quantradar2.hmm_accounts import fractional_book

base=Path(__file__).resolve().parent
panel=base/'stock-panel-v2'
account=base/'stock-accounts-v2/buffered_index_hedge'
scores=base/'stock-model-v2/scores'
dates=json.loads((panel/'dates.json').read_bytes())
symbols=np.array(json.loads((panel/'symbols.json').read_bytes()))
prices=pd.DataFrame(np.load(panel/'economic_close.npy'),index=dates,columns=symbols).loc['2007-02-01':'2018-08-15'].copy()
index=pd.read_csv(base/'intake/000905.SH.csv').set_index('date').close
prices['CSI500_INDEX']=index/index.iloc[0]
targets=pd.read_csv(account/'targets.csv')
original={d:g.set_index('symbol').weight for d,g in targets.groupby('date')}
cases={'control':('array_split','floor'),'balanced_floor':('proportional','floor'),
       'array_split_half_up':('array_split','half_up'),'balanced_half_up':('proportional','half_up'),
       'rank_quantile_half_up':('rank_quantile','half_up')}
schedules={label:{} for label in cases}
holds={label:set() for label in cases}
sets={label:[] for label in cases}
for day, ref in original.items():
    with np.load(scores/(day+'.npz')) as z:
        factor=pd.Series(z['scores'],index=symbols[z['indices']])
    order=factor.sort_index().sort_values(ascending=False,kind='stable')
    n=len(order)
    rank=np.arange(n)
    for label,(scheme,counting) in cases.items():
        if scheme=='array_split':
            deciles=np.repeat(np.arange(10),[len(r) for r in np.array_split(rank,10)])
        elif scheme=='proportional':
            deciles=rank*10//n
        else:
            deciles=np.asarray(pd.qcut(rank,10,labels=False))
        score=(10-deciles)*np.where(order.index.isin(holds[label]),1.15,1.)
        ordered=np.argsort(-score,kind='stable')
        size=n//10 if counting=='floor' else (n+5)//10
        names=order.index[ordered[:size]]
        weights=pd.Series(1/size,index=names)
        holds[label]=set(names)
        prior=set(ref.index)-{'CSI500_INDEX'}
        if label=='control':
            np.testing.assert_allclose(weights.sort_index(),ref.drop('CSI500_INDEX').sort_index(),rtol=1e-11)
            assert holds[label]==prior
        schedules[label][day]=pd.concat([weights,pd.Series({'CSI500_INDEX':-1.})])
        sets[label].append({'date':day,'holdings':size,'jaccard':len(holds[label]&prior)/len(holds[label]|prior)})
reference=pd.read_csv(account/'daily.csv').set_index('date').nav
results={}
for label,schedule in schedules.items():
    ledger,_=fractional_book(prices,schedule,cost=.002)
    nav=ledger.set_index('date').nav
    if label=='control':
        np.testing.assert_allclose(nav,reference.reindex(nav.index),rtol=1e-11)
    results[label]={'all_period_compound_pct':100*(nav.iloc[-1]-1),'annualized_pct':100*(nav.iloc[-1]**(250/len(nav))-1),
                    '2009_pct':100*(nav.loc[:'2009-12-31'].iloc[-1]/nav.loc[:'2008-12-31'].iloc[-1]-1),
                    'mean_held_jaccard':float(np.mean([row['jaccard'] for row in sets[label]])),
                    'decisions_changed':sum(row['jaccard']<1 for row in sets[label])}
out=base/'stock-decile-boundary-v1'
out.mkdir(exist_ok=True)
(out/'result.json').write_text(json.dumps({'results':results,'decisions':sets},indent=2,allow_nan=False)+'\n')
print(json.dumps(results,indent=2))

