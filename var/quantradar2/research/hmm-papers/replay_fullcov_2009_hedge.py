"""Measure the 2009 hedge effect of full emission covariance."""
from pathlib import Path
import json

import numpy as np
import pandas as pd

from quantradar2.hmm_accounts import fractional_book
from quantradar2.hmm_reproduction import select_decile

base=Path(__file__).resolve().parent
panel=base/'stock-panel-v2'
source=base/'stock-accounts-v2/buffered_index_hedge'
out=base/'stock-fullcov-2009-v1'
dates=json.loads((panel/'dates.json').read_bytes())
symbols=np.array(json.loads((panel/'symbols.json').read_bytes()))
prices=pd.DataFrame(np.load(panel/'economic_close.npy'),index=dates,columns=symbols).loc['2007-02-01':'2009-12-31'].copy()
index=pd.read_csv(base/'intake/000905.SH.csv').set_index('date').close
prices['CSI500_INDEX']=index/index.iloc[0]
weights=pd.read_csv(source/'targets.csv').query("date <= '2009-12-31'")
original={date:g.set_index('symbol').weight for date,g in weights.groupby('date')}
prefix={date:w for date,w in original.items() if date<'2009-01-01'}
schedules={label:prefix.copy() for label in ('full_covariance_library_stop','full_covariance_with_diagonal_fallback')}
holds={label:set(next(reversed(prefix.values())).index)-{'CSI500_INDEX'} for label in schedules}
fits={r['date']:r for r in json.loads((out/'result.json').read_text())}
report={'fits':len(fits),'failed_fits':[],'decisions':[],'returns':{}}
for day in (d for d in original if d.startswith('2009')):
    with np.load(base/'stock-model-v2/models'/(day+'.npz')) as original_model:
        assert original_model['covariances'].shape == (3,2,6)
    base_fit=json.loads((base/'stock-model-v2/models'/(day+'.fit.json')).read_bytes())
    fit=fits[day]
    assert fit['training_identity_sha256']==base_fit['training_identity_sha256']
    positive=fit['positive_improvement_within_tolerance']
    if not positive:
        report['failed_fits'].append({'date':day,'delta':fit['last_likelihood_delta']})
    previous=set(original[day].index)-{'CSI500_INDEX'}
    for label,schedule in schedules.items():
        score_dir=base/'stock-model-v2/scores' if not positive and label.endswith('fallback') else out/'scores'
        with np.load(score_dir/(day+'.npz')) as z:
            weights,_=select_decile(pd.Series(z['scores'],index=symbols[z['indices']]),holds[label])
        holds[label]=set(weights.index)
        report['decisions'].append({'date':day,'scenario':label,'jaccard':len(holds[label]&previous)/len(holds[label]|previous)})
        schedule[day]=pd.concat([weights,pd.Series({'CSI500_INDEX':-1.})])
assert len(report['decisions'])==98 and len(fits)==49
for cost in (.002,.001):
    values={}
    for label,targets in {'original':original,**schedules}.items():
        ledger,_=fractional_book(prices,targets,cost=cost)
        nav=ledger.set_index('date').nav
        if label=='original' and cost==.002:
            ref=pd.read_csv(source/'daily.csv').set_index('date').nav.reindex(nav.index)
            np.testing.assert_allclose(nav,ref,rtol=1e-11)
        values[label]=100*(nav.iloc[-1]/nav.loc[:'2008-12-31'].iloc[-1]-1)
    report['returns'][str(cost)]=values
(out/'hedge-result.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
print(report['returns'])



