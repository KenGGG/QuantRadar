"""Measure the 2009 hedge effect of observed label-end closing quotes."""
from pathlib import Path
import json

import numpy as np
import pandas as pd

from quantradar2.hmm_accounts import fractional_book
from quantradar2.hmm_reproduction import select_decile

base=Path(__file__).resolve().parent
panel=base/'stock-panel-v2'
source=base/'stock-accounts-v2/buffered_index_hedge'
out=base/'stock-observed-label-close-2009-v1'
dates=json.loads((panel/'dates.json').read_bytes())
symbols=np.array(json.loads((panel/'symbols.json').read_bytes()))
prices=pd.DataFrame(np.load(panel/'economic_close.npy'),index=dates,columns=symbols).loc['2007-02-01':'2009-12-31'].copy()
index=pd.read_csv(base/'intake/000905.SH.csv').set_index('date').close
prices['CSI500_INDEX']=index/index.iloc[0]
weights=pd.read_csv(source/'targets.csv').query("date <= '2009-12-31'")
original={date:g.set_index('symbol').weight for date,g in weights.groupby('date')}
schedule={date:w for date,w in original.items() if date<'2009-01-01'}
held=set(next(reversed(schedule.values())).index)-{'CSI500_INDEX'}
fits={r['date']:r for r in json.loads((out/'result.json').read_text())}
report={'fits':len(fits),'decisions':[],'returns':{}}
for day in (d for d in original if d.startswith('2009')):
    with np.load(out/'scores'/(day+'.npz')) as z:
        assert fits[day]["positive_improvement_within_tolerance"],day
        weights,_=select_decile(pd.Series(z['scores'],index=symbols[z['indices']]),held)
    held=set(weights.index)
    previous=set(original[day].index)-{'CSI500_INDEX'}
    report['decisions'].append({'date':day,'jaccard':len(held&previous)/len(held|previous)})
    schedule[day]=pd.concat([weights,pd.Series({'CSI500_INDEX':-1.})])
assert len(report['decisions'])==49 and len(fits)==49
for cost in (.002,.001):
    values={}
    for label,targets in [('original',original),('observed_label_close',schedule)]:
        ledger,_=fractional_book(prices,targets,cost=cost)
        nav=ledger.set_index('date').nav
        if label=='original' and cost==.002:
            ref=pd.read_csv(source/'daily.csv').set_index('date').nav.reindex(nav.index)
            np.testing.assert_allclose(nav,ref,rtol=1e-11)
        values[label]=100*(nav.iloc[-1]/nav.loc[:'2008-12-31'].iloc[-1]-1)
    report['returns'][str(cost)]=values
(out/'hedge-result.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
print(report['returns'])


