"""Verify raw five-day close label isolation and replay top decile in 2009."""
from pathlib import Path
import json
import numpy as np
import pandas as pd
from quantradar2.hmm_accounts import fractional_book
base=Path(__file__).resolve().parent
panel=base/'stock-panel-v2'
alt=base/'stock-panel-raw-close-v1'
out=base/'stock-raw-label-close-2009-v1'
for name in ('economic_close.npy','member.npy','eligible.npy','dates.json','symbols.json'):
    assert (panel/name).read_bytes()==(alt/name).read_bytes(),name
x=np.load(panel/'features.npy')
y=np.load(alt/'features.npy')
np.testing.assert_array_equal(np.isfinite(x),np.isfinite(y))
np.testing.assert_allclose(x,y,rtol=1e-11,atol=1e-11)
raw=np.load(alt/"raw_close.npy",mmap_mode="r")
economic=np.load(panel/"economic_close.npy",mmap_mode="r")
added=0
removed=0
dates=json.loads((panel/'dates.json').read_bytes())
symbols=np.array(json.loads((panel/'symbols.json').read_bytes()))
prices=pd.DataFrame(np.load(panel/'economic_close.npy'),index=dates,columns=symbols).loc['2007-02-01':'2009-12-31'].copy()
source=base/'stock-accounts-v2/decile1'
targets=pd.read_csv(source/'targets.csv').query("date <= '2009-12-31'")
original={d:g.set_index('symbol').weight for d,g in targets.groupby('date')}
schedule=original.copy()
ls_source=base/'stock-accounts-v2/long_short'
ls_targets=pd.read_csv(ls_source/'targets.csv').query("date <= '2009-12-31'")
ls_original={d:g.set_index('symbol').weight for d,g in ls_targets.groupby('date')}
ls_schedule=ls_original.copy()
fit=json.loads((out/'result.json').read_text())
assert len(fit)==49
for r in fit:
    day=r['date']
    assert r['positive_improvement_within_tolerance']
    with np.load(base/"stock-model-v2/training"/(day+".npz")) as old, np.load(out/"training"/(day+".npz")) as new:
        baseline=set(map(tuple,old["identities"]))
        alternative=set(map(tuple,new["identities"]))
        drops=baseline-alternative
        gains=alternative-baseline
        assert all(raw[end,i]<=raw[start,i] for i,_,start,end in drops)
        assert all(economic[end,i]<=economic[start,i] for i,_,start,end in gains)
        removed+=len(drops)
        added+=len(gains)
    def legs(folder):
        with np.load(folder/'scores'/(day+'.npz')) as z:
            scores=pd.Series(z['scores'],index=symbols[z['indices']])
        order=scores.sort_index().sort_values(ascending=False,kind='stable')
        names=order.index[:(len(order)+9)//10]
        short_names=np.array_split(order.index.to_numpy(),10)[-1]
        return pd.Series(1/len(names),index=names),pd.Series(-1/len(short_names),index=short_names)
    old_top,old_short=legs(base/'stock-model-v2')
    np.testing.assert_allclose(old_top.sort_index(),original[day].sort_index())
    assert set(old_top.index)==set(original[day].index)
    old_ls=pd.concat([old_top,old_short]).sort_index()
    assert old_ls.index.equals(ls_original[day].sort_index().index)
    np.testing.assert_allclose(old_ls,ls_original[day].sort_index())
    new_top,new_short=legs(out)
    schedule[day]=new_top
    ls_schedule[day]=pd.concat([new_top,new_short])
ref=pd.read_csv(source/'daily.csv').set_index('date').nav
result={'removed_training_samples':removed,'added_training_samples':added,'decisions':len(fit),'returns':{}}
for label,weights in [('baseline',original),('raw_label_close',schedule)]:
    book,_=fractional_book(prices,weights,cost=0.)
    nav=book.set_index('date').nav
    if label=='baseline':
        np.testing.assert_allclose(nav,ref.reindex(nav.index),rtol=1e-11)
    result['returns'][label]=100*(nav.iloc[-1]/nav.loc[:'2008-12-31'].iloc[-1]-1)
result['long_short_returns']={}
ls_ref=pd.read_csv(ls_source/'daily.csv').set_index('date').nav
for label,weights in [('baseline',ls_original),('raw_label_close',ls_schedule)]:
    book,_=fractional_book(prices,weights,cost=0.)
    nav=book.set_index('date').nav
    if label=='baseline':
        np.testing.assert_allclose(nav,ls_ref.reindex(nav.index),rtol=1e-11)
    result['long_short_returns'][label]=100*(nav.iloc[-1]/nav.loc[:'2008-12-31'].iloc[-1]-1)
(out/'top-decile-result.json').write_text(json.dumps(result,indent=2)+'\n')
print(result)



