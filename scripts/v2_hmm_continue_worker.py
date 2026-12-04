"""Continue fixed-seed EM checkpoints to the predeclared likelihood tolerance."""
from pathlib import Path
import hashlib
import json
import sys

import numpy as np
from threadpoolctl import threadpool_limits

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.hmm_batched import BatchedGMMHMM
from quantradar2.hmm_reproduction import sequence_log_likelihood


def calculate(job):
    panel_name,output_name,t,seed,iterations,tolerance=job
    panel,out=Path(panel_name),Path(output_name)
    original=out.parent/'stock-model-v1'
    dates=json.loads((panel/'dates.json').read_text(encoding='utf-8'));date=dates[t]
    def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
    checkpoint=out/'models'/(date+'.fit.json')
    if checkpoint.exists():
        record=json.loads(checkpoint.read_text(encoding='utf-8'))
        for folder,key in [('models','model_sha256'),('training','training_identity_sha256'),('scores','score_sha256')]:
            if digest(out/folder/(date+'.npz'))!=record[key]:raise ValueError('Altered continuation checkpoint')
        return record
    record=json.loads((original/'models'/(date+'.json')).read_text(encoding='utf-8'))
    original_identity=record['model_sha256']
    if digest(original/'models'/(date+'.npz'))!=original_identity:raise ValueError('Altered original model')
    ids=np.load(original/'training'/(date+'.npz'))['identities']
    x=np.load(panel/'features.npy',mmap_mode='r')
    seq=np.asarray([x[begin:end+1,s] for s,begin,end,label in ids])
    model=BatchedGMMHMM(n_components=3,n_mix=2,covariance_type='diag',random_state=seed,
        n_iter=iterations-record['iterations'],tol=tolerance,min_covar=.001,implementation='log',init_params='')
    with np.load(original/'models'/(date+'.npz')) as prior:
        model.startprob_=prior['start'];model.transmat_=prior['transition'];model.weights_=prior['weights']
        model.means_=prior['means'];model.covars_=prior['covariances'];history=prior['history'].tolist()
    old_count=record['iterations']
    already=record['positive_improvement_within_tolerance']
    if not already:
        with threadpool_limits(limits=1):
            model.fit(seq.reshape(-1,seq.shape[-1]),np.full(len(seq),10,dtype=int))
        history+=list(model.monitor_.history)
    # _compute_log_likelihood needs the fitted feature dimension even if an
    # already-converged checkpoint did not require another .fit call.
    model.n_features=seq.shape[-1]
    member=np.load(panel/'member.npy',mmap_mode='r');eligible=np.load(panel/'eligible.npy',mmap_mode='r')
    window=x[t-9:t+1];idx=np.flatnonzero(member[t]&eligible[t]&np.isfinite(window).all(axis=(0,2)))
    score=sequence_log_likelihood(model,window[:,idx,:].transpose(1,0,2))
    np.savez_compressed(out/'models'/(date+'.npz'),start=model.startprob_,transition=model.transmat_,
        weights=model.weights_,means=model.means_,covariances=model.covars_,history=np.asarray(history))
    np.savez_compressed(out/'scores'/(date+'.npz'),indices=idx,scores=score)
    np.savez_compressed(out/'training'/(date+'.npz'),identities=ids)
    count=old_count+(0 if already else model.monitor_.iter)
    delta=float(history[-1]-history[-2]);within=bool(0<=delta<tolerance)
    result={k:v for k,v in record.items() if k not in ['factor_sha256','rank_IC','selected']}
    result.update(iterations=count,convergence_reason='tolerance' if within else 'iteration_limit' if count>=iterations else 'nonpositive_improvement',
        positive_improvement_within_tolerance=within,last_likelihood=float(history[-1]),last_likelihood_delta=delta,
        original_model_sha256=original_identity,original_iterations=old_count,
        model_sha256=digest(out/'models'/(date+'.npz')),score_sha256=digest(out/'scores'/(date+'.npz')),
        training_identity_sha256=digest(out/'training'/(date+'.npz')))
    checkpoint.write_text(json.dumps(result,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    return result
