"""Independent rolling fit worker; no selection/accounting state or data RPC."""
import hashlib
import json
from pathlib import Path
import sys

import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.hmm_reproduction import LEGACY_LABEL_RULE,rolling_up_sequences,fit_stock_hmm,sequence_log_likelihood


def calculate(job):
    panel_name,output_name,t,seed,iterations,tolerance,*rules=job
    label_rule,=rules or (LEGACY_LABEL_RULE,)
    panel,out=Path(panel_name),Path(output_name)
    dates=json.loads((panel/'dates.json').read_text(encoding='utf-8'))
    date=dates[t];checkpoint=out/'models'/(date+'.fit.json')
    def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
    if checkpoint.exists():
        record=json.loads(checkpoint.read_text(encoding='utf-8'))
        if record.get('label_rule',LEGACY_LABEL_RULE)!=label_rule:
            raise ValueError('Checkpoint label rule differs: '+date)
        for folder,field in [('models','model_sha256'),('training','training_identity_sha256'),('scores','score_sha256')]:
            if digest(out/folder/(date+'.npz'))!=record[field]:raise ValueError('Altered fit checkpoint '+date)
        return record
    x=np.load(panel/'features.npy',mmap_mode='r');close=np.load(panel/'economic_close.npy',mmap_mode='r')
    member=np.load(panel/'member.npy',mmap_mode='r');eligible=np.load(panel/'eligible.npy',mmap_mode='r')
    seq,ids=rolling_up_sequences(x,close,member,eligible,t,label_rule=label_rule)
    model=fit_stock_hmm(seq,seed=seed,iterations=iterations,tolerance=tolerance)
    window=x[t-9:t+1]
    indices=np.flatnonzero(member[t]&eligible[t]&np.isfinite(window).all(axis=(0,2)))
    if len(indices)<10:raise ValueError('Too few prediction stocks at '+date)
    score=sequence_log_likelihood(model,window[:,indices,:].transpose(1,0,2))
    np.savez_compressed(out/'training'/(date+'.npz'),identities=np.asarray(ids,dtype=int))
    np.savez_compressed(out/'models'/(date+'.npz'),start=model.startprob_,transition=model.transmat_,
        weights=model.weights_,means=model.means_,covariances=model.covars_,history=np.array(model.monitor_.history))
    np.savez_compressed(out/'scores'/(date+'.npz'),indices=indices,scores=score)
    history=list(model.monitor_.history);delta=float(history[-1]-history[-2]) if len(history)>1 else None
    record={'date':date,'training_samples':len(seq),'prediction_stocks':len(indices),
        'label_rule':label_rule,
        'latest_label_end':dates[max(identity[-1] for identity in ids)],
        'earliest_observation':dates[min(identity[1] for identity in ids)],
        'iterations':model.monitor_.iter,'library_converged_flag':bool(model.monitor_.converged),
        'convergence_reason':'iteration_limit' if model.monitor_.iter>=iterations else 'library_tolerance',
        'positive_improvement_within_tolerance':bool(delta is not None and 0<=delta<tolerance),
        'last_likelihood':float(history[-1]),'last_likelihood_delta':delta,
        'model_sha256':digest(out/'models'/(date+'.npz')),
        'training_identity_sha256':digest(out/'training'/(date+'.npz')),
        'score_sha256':digest(out/'scores'/(date+'.npz'))}
    checkpoint.write_text(json.dumps(record,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    return record
