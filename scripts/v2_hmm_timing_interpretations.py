"""Finite disclosed ambiguity diagnostics on fixed published-six HMM fits."""
from pathlib import Path
import sys,json,hashlib
import numpy as np
import pandas as pd
from hmmlearn.hmm import GaussianHMM
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.hmm_timing import causal_viterbi_states,virtual_state_wealth,state_pool_signals,timing_book,timing_metrics
BASE=ROOT/'var/quantradar2/research/hmm-papers';OUT=BASE/'timing-interpretations-v2';MODELS=BASE/'timing-models-v3'
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def main():
    if (OUT/'result.json').exists():raise SystemExit('Existing ambiguity results retained')
    OUT.mkdir(exist_ok=True);records=[]
    sources=[Path(__file__),ROOT/'backend/quantradar2/hmm_timing.py',MODELS/'result.json',BASE/'timing-inputs-v1/manifest.json']
    identities={str(p):digest(p) for p in sources}
    result=json.loads((MODELS/'result.json').read_text())['records']
    for r in [r for r in result if len(r['features'])==6 and r['variants']]:
        start,split=('2005-01-01','2013-12-31') if r['market']=='CSI300' else ('2000-01-01','2006-12-31')
        frame=pd.read_csv(BASE/f"timing-inputs-v1/{r['market']}.csv",index_col='date').loc[start:];ntrain=int((frame.index<=split).sum())
        fitted=np.load(MODELS/r['id']/'model.npz');model=GaussianHMM(n_components=r['states'],covariance_type='diag')
        model.startprob_=fitted['startprob'];model.transmat_=fitted['transmat'];model.means_=fitted['means'];model.covars_=fitted['covars'];model.n_features=6
        x=(frame[r['features']].to_numpy()-fitted['scale_mean'])/fitted['scale_std']
        for projected,interpretations in [(False,['literal_exists']),(True,['all_path_floor','literal_exists'])]:
          forecast=causal_viterbi_states(model,x,project_next=projected)
          wealth,low,high=virtual_state_wealth(frame.open,frame.close,forecast,r['states'])
          for interpretation in interpretations:
            for mode in ['static','dynamic','oracle']:
                key=r['id']+f'-project{int(projected)}-{interpretation}-{mode}';directory=OUT/key;directory.mkdir(exist_ok=True)
                signal,pool=state_pool_signals(forecast,wealth,low,high,ntrain-1,mode=mode,interpretation=interpretation)
                ledger,trades=timing_book(frame,pd.Series(signal,index=frame.index),start=frame.index[ntrain])
                ledger.to_csv(directory/'daily.csv',index=False,float_format='%.17g');trades.to_csv(directory/'trades.csv',index=False,float_format='%.17g')
                pd.DataFrame({'date':frame.index,'forecast':forecast,'signal':signal,'pool_size':pool.sum(axis=1)}).to_csv(directory/'states.csv',index=False)
                records.append({'id':key,'market':r['market'],'model':r['id'],'next_transition_projection':projected,'equation10':interpretation,
                  'future_information':mode=='oracle','metrics':timing_metrics(ledger,trades),'initial_pool':np.flatnonzero(pool[ntrain-1]).tolist(),
                  'terminal_pool':np.flatnonzero(pool[-1]).tolist(),'files':{p.name:digest(p) for p in directory.iterdir() if p.is_file()}})
    if identities!={str(p):digest(p) for p in sources}:raise ValueError('Producing inputs changed')
    (OUT/'result.json').write_text(json.dumps({'status':'DECLARED_AMBIGUITY_DIAGNOSTICS','strict_reproduction_accepted':False,'sources':identities,'records':records,
      'selection_policy':'All2..13-state published-six fits, both markets; no best-case promotion or refitting.',
      'interpretations':'Literal-exists condition includes initial NAV1 and hence reduces the floor test to true. One-step transition projection is a separate next-state interpretation.'},indent=2,allow_nan=False)+'\n')
    print(json.dumps({'accounts':len(records)}))

if __name__=='__main__':main()
