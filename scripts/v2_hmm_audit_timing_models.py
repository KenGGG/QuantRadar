"""Independent train-scaler/emission/causal-prefix checks for every valid HMM."""
from pathlib import Path
import argparse,sys,json
import numpy as np
import pandas as pd
from hmmlearn.hmm import GaussianHMM
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.hmm_timing import causal_viterbi_states
BASE=ROOT/'var/quantradar2/research/hmm-papers'

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',choices=['timing-models-v2','timing-models-v3'],default='timing-models-v2')
    out=BASE/parser.parse_args().output
    records=json.loads((out/'result.json').read_text())['records'];checked=[];failed=[]
    for r in records:
        if not r['variants']:failed.append(r['id']);continue
        market=r['market'];start,split=('2005-01-01','2013-12-31') if market=='CSI300' else ('2000-01-01','2006-12-31')
        frame=pd.read_csv(BASE/f'timing-inputs-v1/{market}.csv',index_col='date').loc[start:]
        raw=frame[r['features']].to_numpy();train=frame.index<=split;directory=out/r['id'];m=np.load(directory/'model.npz')
        np.testing.assert_array_equal(m['scale_mean'],raw[train].mean(axis=0));np.testing.assert_array_equal(m['scale_std'],raw[train].std(axis=0))
        x=(raw-m['scale_mean'])/m['scale_std'];cov=m['covars'];mean=m['means']
        emission=-.5*(x.shape[1]*np.log(2*np.pi)+np.log(cov).sum(axis=1)[None,:]+(((x[:,None,:]-mean[None,:,:])**2)/cov[None,:,:]).sum(axis=2))
        with np.errstate(divide='ignore'):transition=np.log(m['transmat']);delta=np.log(m['startprob'])+emission[0]
        expected=[]
        for t in range(len(x)):
            if t:delta=np.max(delta[:,None]+transition,axis=0)+emission[t]
            delta-=delta.max();expected.append(int(delta.argmax()))
        states=pd.read_csv(directory/'states.csv');assert states.date.tolist()==frame.index.tolist()
        np.testing.assert_array_equal(states.forecast,np.asarray(expected))
        model=GaussianHMM(n_components=r['states'],covariance_type='diag')
        model.startprob_=m['startprob'];model.transmat_=m['transmat'];model.means_=mean;model.covars_=cov;model.n_features=x.shape[1]
        for stop in [10,int(train.sum()),len(x)]:
            assert int(model.decode(x[:stop],algorithm='viterbi')[1][-1])==expected[stop-1]
        perturbed=x.copy();perturbed[-32:]=perturbed[-32:]*-7+25
        np.testing.assert_array_equal(causal_viterbi_states(model,perturbed)[:-32],states.forecast.to_numpy()[:-32])
        history=r['history'];change=history[-1]-history[-2] if len(history)>1 else None
        checked.append({'id':r['id'],'days':len(x),'train_days':int(train.sum()),'last_likelihood_change':change,
          'positive_improvement_within_tolerance':change is not None and 0<=change<.001,
          'numerical_decrease_not_promoted_as_positive_convergence':change is not None and change<0})
    result={'passed':True,'models':len(checked),'failed_fits':failed,'checked':checked,
      'scope':'Train-only scaler, independent diagonal Gaussian emissions and terminal DP on all dates, library Viterbi on three prefixes per model, future32-row perturbation on all valid models.'}
    (out/'independent-model-audit.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'passed':True,'models':len(checked),'failed_fits':failed}))

if __name__=='__main__':main()
