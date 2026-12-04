"""Independent chronological/sample/ranking audit of completed rolling fits."""
from pathlib import Path
import argparse
import hashlib
import json
import sys

import numpy as np
import pandas as pd
from hmmlearn.hmm import GMMHMM
from scipy.stats import spearmanr

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'var/quantradar2/research/hmm-papers'


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',default='stock-model-v1');parser.add_argument('--panel',default='stock-panel-v1');args=parser.parse_args()
    out=BASE/args.output;panel=BASE/args.panel
    plan=out/'plan.json'
    label_rule=(json.loads(plan.read_text(encoding='utf-8')).get('label_rule','strict-close-v1')
                if plan.is_file() else 'strict-close-v1')
    bounds={'strict-close-v1':0.,'relative-32eps-v1':32*np.finfo(np.float64).eps}
    if label_rule not in bounds:raise ValueError('Unknown training label rule: '+label_rule)
    relative_bound=bounds[label_rule]
    dates=json.loads((panel/'dates.json').read_text(encoding='utf-8'))
    symbols=np.asarray(json.loads((panel/'symbols.json').read_text(encoding='utf-8')))
    x=np.load(panel/'features.npy',mmap_mode='r');prices=np.load(panel/'economic_close.npy',mmap_mode='r')
    member=np.load(panel/'member.npy',mmap_mode='r');eligible=np.load(panel/'eligible.npy',mmap_mode='r')
    rows=[];held=set();max_error=0.;labels=0
    for file in sorted((out/'factors').glob('*.csv')):
        date=file.stem;t=dates.index(date)
        record=json.loads((out/'models'/(date+'.json')).read_text(encoding='utf-8'))
        assert hashlib.sha256(file.read_bytes()).hexdigest()==record['factor_sha256']
        ids=np.load(out/'training'/(date+'.npz'))['identities']
        expected=[]
        # Deliberately enumerate each endpoint/security without the production
        # rolling_up_sequences helper, so the same index defect is not reused.
        for end in [t-5*i for i in range(1,11)]:
            for s in range(len(symbols)):
                if (member[end,s] and eligible[end,s] and prices[end,s]>0
                        and prices[end+5,s]>prices[end,s]
                        and (not relative_bound or prices[end+5,s]-prices[end,s]>relative_bound*prices[end,s])
                        and np.isfinite(x[end-9:end+1,s]).all()):
                    expected.append((s,end-9,end,end+5))
        assert np.array_equal(ids,np.asarray(expected,dtype=int)),date
        assert ids[:,3].max()<=t and (ids[:,3]-ids[:,2]==5).all() and (ids[:,2]-ids[:,1]==9).all()
        labels+=len(ids)
        f=pd.read_csv(file).set_index('symbol')
        expected_symbols=[symbols[s] for s in range(len(symbols)) if member[t,s] and eligible[t,s]
                          and np.isfinite(x[t-9:t+1,s]).all()]
        assert set(f.index)==set(expected_symbols)
        order=sorted(f.index,key=lambda s:(-f.loc[s,'factor'],s))
        groups=np.array_split(np.asarray(order),10)
        decile={s:i+1 for i,g in enumerate(groups) for s in g}
        adjusted={s:(11-decile[s])*(1.15 if s in held else 1) for s in order}
        selected=sorted(order,key=lambda s:(-adjusted[s],-f.loc[s,'factor'],s))[:len(order)//10]
        assert set(f.index[f.selected])==set(selected)
        assert np.allclose(f.loc[selected,'weight'],1/len(selected),rtol=0,atol=1e-14)
        assert f.loc[~f.selected,'weight'].eq(0).all()
        held=set(selected)
        # Independent pinned-library C forward pass on every seventeenth stock.
        model=GMMHMM(n_components=3,n_mix=2,covariance_type='diag')
        with np.load(out/'models'/(date+'.npz')) as saved:
            model.startprob_=saved['start'];model.transmat_=saved['transition'];model.weights_=saved['weights']
            model.means_=saved['means'];model.covars_=saved['covariances']
        for s in range(0,len(symbols),17):
            if symbols[s] in f.index:
                reference=model.score(np.asarray(x[t-9:t+1,s]))
                error=abs(reference-f.loc[symbols[s],'factor']);max_error=max(max_error,error)
                assert error<1e-8,(date,s,error)
        if t+5<len(dates):
            idx=[int(np.where(symbols==s)[0][0]) for s in f.index]
            ret=prices[t+5,idx]/prices[t,idx]-1
            assert np.allclose(ret,f.next5_return,equal_nan=True,rtol=1e-12,atol=1e-14)
            ic=float(spearmanr(f.factor,ret,nan_policy='omit').statistic)
            assert abs(ic-record['rank_IC'])<1e-12
        rows.append({'date':date,'training_samples':len(ids),'selected':len(selected),'passed':True})
    result={'passed':bool(rows),'complete_factor_stage':(out/'result.json').is_file(),'label_rule':label_rule,
        'audited_decisions':len(rows),'audited_training_labels':labels,'max_library_likelihood_error':max_error,
        'scope':'training identities, date cutoffs, full eligible prediction set, retention ranking, weights, IC and independent likelihood',
        'excludes':'native execution, unavailable historical industry/capital/action facts, author model choices',
        'rows':rows}
    (out/'independent-factor-audit.json').write_text(json.dumps(result,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k!='rows'}))


if __name__=='__main__':main()
