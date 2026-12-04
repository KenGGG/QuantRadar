"""Audit Paper 1 eqs 2-3–2-11 and contrast the different Viterbi score."""
from pathlib import Path
import json
import numpy as np
import pandas as pd
from scipy.special import logsumexp
from quantradar2.hmm_accounts import fractional_book
from quantradar2.hmm_reproduction import select_decile
base=Path(__file__).resolve().parent
model=base/'stock-model-v2'
panel=base/'stock-panel-v2'
dates=json.loads((panel/'dates.json').read_bytes())
symbols=np.array(json.loads((panel/'symbols.json').read_bytes()))
x=np.load(panel/'features.npy',mmap_mode='r')
idx=pd.read_csv(base/'intake/000905.SH.csv').set_index('date')
grid=idx.loc[:'2018-08-06'].index[::5]
cases={'long_short':'stock-accounts-v2/long_short','index_hedge':'stock-accounts-v2/buffered_index_hedge'}
original={}
for name,folder in cases.items():
    targets=pd.read_csv(base/folder/'targets.csv').query("date <= '2018-08-06'")
    original[name]={d:g.set_index('symbol').weight for d,g in targets.groupby('date')}
schedule={k:{} for k in cases}
held=set()
rows=[]
for p in sorted((model/'scores').glob('*.npz')):
    day=p.stem
    with np.load(p) as scores, np.load(model/'models'/p.name) as z:
        indices=scores['indices']
        reference=scores['scores']
        t=dates.index(day)
        obs=x[t-9:t+1,indices,:].transpose(1,0,2)
        start,trans,weights,means,var=(z[k] for k in ('start','transition','weights','means','covariances'))
    diff=obs[:,:,None,None,:]-means
    with np.errstate(divide='ignore'):
        component=-.5*np.sum(np.log(2*np.pi*var)+diff**2/var,axis=-1)+np.log(weights)
        emissions=logsumexp(component,axis=-1)
        la,lp=np.log(trans),np.log(start)
    # Scaled backward recursion has one reset for each candidate sequence.
    backward=np.ones((len(indices),3))
    factor=np.zeros(len(indices))
    for j in range(9,0,-1):
        log_max=emissions[:,j,:].max(axis=1)
        step=np.exp(emissions[:,j,:]-log_max[:,None])*backward
        backward=step@trans.T
        scale=backward.sum(axis=1)
        backward/=scale[:,None]
        factor+=np.log(scale)+log_max
    alternate=logsumexp(lp+emissions[:,0,:]+np.log(backward),axis=1)+factor
    np.testing.assert_allclose(alternate,reference,rtol=0,atol=1e-10)
    # The Eq. 2-22 onward max-path operation is a sensitivity, not factor 4.1.
    v=lp+emissions[:,0,:]
    for j in range(1,10):
        v=np.max(v[:,:,None]+la,axis=1)+emissions[:,j,:]
    v=v.max(axis=1)
    row={'date':day,'prediction_count':len(indices),'max_abs_log_error':float(abs(alternate-reference).max()),
         'probability_underflow_count':int((reference<np.log(np.nextafter(0.,1.))).sum()),
         'max_path_vs_sum_rank_spearman':float(pd.Series(v).corr(pd.Series(reference),method='spearman'))}
    n=(len(indices)+9)//10
    row['top_overlap']=len(set(np.argsort(v)[-n:])&set(np.argsort(reference)[-n:]))/n
    rows.append(row)
    if day not in grid:
        continue
    s=pd.Series(v,index=symbols[indices]).sort_index().sort_values(ascending=False,kind='stable')
    high,low=np.array_split(s.index.to_numpy(),10)[::9]
    schedule['long_short'][day]=pd.concat([pd.Series(1/len(high),index=high),pd.Series(-1/len(low),index=low)])
    weights,_=select_decile(s,held)
    held=set(weights.index)
    schedule['index_hedge'][day]=pd.concat([weights,pd.Series({'CSI500_INDEX':-1.})])
assert len(rows)==562
prices=pd.DataFrame(np.load(panel/'economic_close.npy'),index=dates,columns=symbols).loc[grid].copy()
prices['CSI500_INDEX']=idx.close.loc[grid]/idx.close.iloc[0]
results={}
for case,folder in cases.items():
    cost=0 if case=='long_short' else .002
    results[case]={}
    for label,targets in [('forward_sum',original[case]),('viterbi_max_path',schedule[case])]:
        ledger,_=fractional_book(prices,targets,cost=cost)
        nav=ledger.set_index('date').nav
        if label=='forward_sum':
            ref=pd.read_csv(base/folder/'daily.csv').set_index('date').nav
            np.testing.assert_allclose(nav,ref.loc[grid],rtol=1e-11)
        results[case][label]=100*(nav.iloc[-1]/nav.iloc[0]-1)
f=pd.DataFrame(rows)
summary={'predictions':int(f.prediction_count.sum()),'max_abs_log_error':float(f.max_abs_log_error.max()),'probability_underflow_count':int(f.probability_underflow_count.sum()),'mean_max_path_vs_sum_rank_spearman':float(f.max_path_vs_sum_rank_spearman.mean()),'mean_top_overlap':float(f.top_overlap.mean()),'cumulative_pct':results}
(base/'STOCK_SCORE_EQUATION_AUDIT.json').write_text(json.dumps({'summary':summary,'decisions':rows},indent=2)+'\n')
print(json.dumps(summary,indent=2))
