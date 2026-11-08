"""Compare real rolling samples across original, batched and parallel entries."""
from pathlib import Path
import json
import numpy as np
import pandas as pd

BASE=Path(__file__).resolve().parents[1]/'var/quantradar2/research/hmm-papers'


def main():
    reference=BASE/'stock-smoke-v1';batched=BASE/'stock-smoke-batched-v1';parallel=BASE/'stock-model-v1'
    rows=[]
    for date in ['2007-02-01','2007-02-08','2007-02-15']:
        file=reference/'factors'/(date+'.csv')
        if not file.exists():continue
        ref=pd.read_csv(file).set_index('symbol').sort_index()
        for name,directory in [('batched',batched),('parallel',parallel)]:
            other=pd.read_csv(directory/'factors'/(date+'.csv')).set_index('symbol').sort_index()
            assert ref.index.equals(other.index)
            error=float(np.max(np.abs(ref.factor-other.factor)))
            assert error<1e-8
            assert np.array_equal(ref.decile,other.decile) and np.array_equal(ref.selected,other.selected)
            with np.load(reference/'training'/(date+'.npz')) as a,np.load(directory/'training'/(date+'.npz')) as b:
                assert np.array_equal(a['identities'],b['identities'])
            errors={}
            with np.load(reference/'models'/(date+'.npz')) as a,np.load(directory/'models'/(date+'.npz')) as b:
                for key in a:
                    delta=float(np.max(np.abs(a[key]-b[key])));errors[key]=delta
                    assert np.allclose(a[key],b[key],atol=1e-8,rtol=1e-9),key
            rows.append({'date':date,'entry':name,'stocks':len(ref),'max_factor_error':error,
                'model_array_max_errors':errors,'rank_and_selection_equal':True,'training_identities_equal':True})
    result={'passed':bool(rows),'complete_reference_run':(reference/'result.json').is_file(),
            'date_pairs':len(rows),'rows':rows}
    (BASE/'REAL_EM_PARITY.json').write_text(json.dumps(result,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k!='rows'}))


if __name__=='__main__':main()
