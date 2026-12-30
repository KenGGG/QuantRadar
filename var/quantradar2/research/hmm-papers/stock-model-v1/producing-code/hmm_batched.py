"""Equal-length sequence E-step for the pinned hmmlearn diagonal GMM-HMM.

Only the E-step is vectorized. Initialization, parameter priors, M-step and
convergence reporting remain those of hmmlearn0.3.3. Each sequence has a fresh
start probability and no transition crosses its boundary.
"""
import numpy as np
from scipy.special import logsumexp
from hmmlearn.hmm import GMMHMM


class BatchedGMMHMM(GMMHMM):
    def _do_estep(self, X, lengths):
        if (self.covariance_type!='diag' or self.implementation!='log' or lengths is None
                or not len(lengths) or len(set(lengths))!=1):
            return super()._do_estep(X,lengths)
        self._estep_begin()
        stats=self._initialize_sufficient_statistics()
        n,q,d=len(lengths),int(lengths[0]),X.shape[-1]
        emissions=np.stack([self._compute_log_weighted_gaussian_densities(X,k)
                            for k in range(self.n_components)],axis=1)
        # (sequence,time,state,mixture) with mixture weights included.
        weighted=emissions.reshape(n,q,self.n_components,self.n_mix)
        logobs=logsumexp(weighted,axis=-1)
        with np.errstate(divide='ignore'):
            logtrans=np.log(self.transmat_);logstart=np.log(self.startprob_)
        fwd=np.empty_like(logobs);fwd[:,0]=logstart+logobs[:,0]
        for t in range(1,q):
            fwd[:,t]=logsumexp(fwd[:,t-1,:,None]+logtrans,axis=1)+logobs[:,t]
        likelihood=logsumexp(fwd[:,-1],axis=-1)
        bwd=np.zeros_like(logobs)
        for t in range(q-2,-1,-1):
            bwd[:,t]=logsumexp(logtrans+logobs[:,t+1,None,:]+bwd[:,t+1,None,:],axis=-1)
        loggamma=fwd+bwd
        loggamma-=logsumexp(loggamma,axis=-1,keepdims=True)
        gamma=np.exp(loggamma)
        stats['nobs']=n
        if 's' in self.params:stats['start']+=gamma[:,0].sum(axis=0)
        if 't' in self.params:
            for t in range(q-1):
                xi=fwd[:,t,:,None]+logtrans+logobs[:,t+1,None,:]+bwd[:,t+1,None,:]-likelihood[:,None,None]
                stats['trans']+=np.exp(xi).sum(axis=0)
        postmix=np.exp(weighted-logobs[:,:,:,None])*gamma[:,:,:,None]
        flat=postmix.reshape(-1,self.n_components,self.n_mix)
        stats['post_mix_sum']+=flat.sum(axis=0)
        stats['post_sum']+=gamma.sum(axis=(0,1))
        if 'm' in self.params:stats['m_n']+=np.einsum('isk,id->skd',flat,X)
        if 'c' in self.params:
            centered=X[:,None,None,:]-self.means_
            stats['c_n']+=np.einsum('isk,iskd->skd',flat,centered*centered)
        return stats,float(likelihood.sum())
