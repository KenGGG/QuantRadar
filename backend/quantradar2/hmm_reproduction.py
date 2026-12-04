"""Causal, explicit building blocks for the two supplied HMM papers.

The authors' undisclosed initialization, covariance and execution conventions
are not inferred from their published returns. Dataset qualification is separate.
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
import numpy as np
import pandas as pd
from scipy.special import logsumexp

LEGACY_LABEL_RULE = 'strict-close-v1'
STABLE_LABEL_RULE = 'relative-32eps-v1'


def stock_observations(bars: pd.DataFrame, flow_shares: pd.Series,
                       price_return: pd.Series | None = None) -> pd.DataFrame:
    """Paper1 equation3-2; volume is explicitly required in shares, not lots."""
    if not bars.index.equals(flow_shares.index):
        raise ValueError('Float-share index must match price index')
    valid_shares = flow_shares.where(flow_shares > 0)
    opening = bars.open.where(bars.open > 0)
    ret = price_return if price_return is not None else bars.close.pct_change(fill_method=None)
    return pd.DataFrame({
        'close_open': (bars.close-bars.open)/opening,
        'high_open': (bars.high-bars.open)/opening,
        'open_low': (bars.open-bars.low)/opening,
        'turnover': bars.volume/valid_shares,
        'return1': ret,
        'float_cap': bars.close*valid_shares,
    }, index=bars.index).replace([np.inf, -np.inf], np.nan)


def cross_sectional_features(raw: np.ndarray, member: np.ndarray, *, ddof=0) -> np.ndarray:
    """Forward-fill per security, clip3sigma and z-score per day's current pool.

    Membership has shape(days,stocks). Before available membership history the
    caller must supply an explicit warmup convention, rather than today's pool.
    """
    raw = np.asarray(raw, dtype=float)
    if raw.ndim != 3 or member.shape != raw.shape[:2]:
        raise ValueError('Expected days/stocks/features and matching membership')
    out = np.full_like(raw, np.nan)
    previous = np.full(raw.shape[1:], np.nan)
    for t in range(len(raw)):
        previous = np.where(np.isfinite(raw[t]), raw[t], previous)
        included = member[t]
        if not included.any():
            continue
        x = previous[included]
        with __import__('warnings').catch_warnings():
            __import__('warnings').simplefilter('ignore', RuntimeWarning)
            mean, std = np.nanmean(x, axis=0), np.nanstd(x, axis=0, ddof=ddof)
            clipped = np.clip(x, mean-3*std, mean+3*std)
            cm, cs = np.nanmean(clipped, axis=0), np.nanstd(clipped, axis=0, ddof=ddof)
        # A constant finite feature contains no cross-sectional information.
        z = np.divide(clipped-cm, cs, out=np.zeros_like(clipped), where=cs>0)
        z[~np.isfinite(clipped)] = np.nan
        out[t, included] = z
    return out


def rolling_up_sequences(features: np.ndarray, closes: np.ndarray, member: np.ndarray,
                         eligible: np.ndarray, decision: int, *, horizon=5, periods=10, length=10,
                         label_rule=LEGACY_LABEL_RULE):
    """Training labels end no later than decision; each stock/window is distinct.

    eligibility applies at the observation endpoint. A positive UP label is
    strictly positive; unchanged prices are neither UP nor DOWN.
    """
    first = decision-periods*horizon-length+1
    if first < 0:
        raise ValueError('Insufficient rolling-training warmup')
    if label_rule not in (LEGACY_LABEL_RULE, STABLE_LABEL_RULE):
        raise ValueError(f'Unknown training label rule: {label_rule}')
    sequences, identity = [], []
    for k in range(1, periods+1):
        endpoint = decision-k*horizon
        label_end = endpoint+horizon
        window = features[endpoint-length+1:endpoint+1]
        valid = member[endpoint] & eligible[endpoint] & np.isfinite(window).all(axis=(0,2))
        start_close, end_close = closes[endpoint], closes[label_end]
        if label_rule == STABLE_LABEL_RULE:
            positive = (end_close - start_close) > (32 * np.finfo(np.float64).eps * start_close)
        else:
            positive = end_close > start_close
        valid &= (start_close > 0) & positive
        for s in np.flatnonzero(valid):
            sequences.append(window[:,s,:])
            identity.append((int(s),endpoint-length+1,endpoint,label_end))
    if not sequences:
        raise ValueError('No eligible positive training samples')
    return np.asarray(sequences), identity


def fit_stock_hmm(sequences, *, seed=20261108, iterations=100, tolerance=1e-3):
    from .hmm_batched import BatchedGMMHMM
    from threadpoolctl import threadpool_limits
    x = np.asarray(sequences, dtype=float)
    if x.ndim != 3 or not np.isfinite(x).all():
        raise ValueError('Training observations must be finite independent sequences')
    model = BatchedGMMHMM(n_components=3, n_mix=2, covariance_type='diag', random_state=seed,
                   n_iter=iterations, tol=tolerance, min_covar=1e-3, implementation='log')
    with threadpool_limits(limits=1):
        model.fit(x.reshape(-1,x.shape[-1]), lengths=np.full(len(x),x.shape[1],dtype=int))
    if not np.isfinite(model.monitor_.history[-1]):
        raise ValueError('Nonfinite fitted likelihood')
    return model


def sequence_log_likelihood(model, sequences):
    """Batched forward likelihood, preserving starts between stock sequences."""
    x = np.asarray(sequences, dtype=float)
    if x.ndim != 3 or not np.isfinite(x).all():
        raise ValueError('Prediction observations must be finite sequences')
    n, q, d = x.shape
    emission = model._compute_log_likelihood(x.reshape(-1,d)).reshape(n,q,-1)
    with np.errstate(divide='ignore'):
        transition, start = np.log(model.transmat_), np.log(model.startprob_)
    alpha = start + emission[:,0]
    for t in range(1,q):
        alpha = logsumexp(alpha[:,:,None]+transition[None,:,:],axis=1)+emission[:,t]
    return logsumexp(alpha,axis=1)


def select_decile(scores: pd.Series, held=(), *, retention=True) -> tuple[pd.Series,pd.DataFrame]:
    """Paper1 p16: ten scores, 15% incumbent uplift, raw factor tie-break."""
    scores = scores.dropna().astype(float)
    if not np.isfinite(scores).all():raise ValueError('Nonfinite factor scores')
    if len(scores)<10:raise ValueError('At least ten eligible stocks required')
    order = scores.sort_index().sort_values(ascending=False,kind='stable')
    ranks = np.arange(len(order))
    # Balanced groups differ in size by at most one; size convention is explicit.
    deciles = np.empty(len(order),dtype=int)
    for i, group in enumerate(np.array_split(ranks,10)):
        deciles[group]=i+1
    audit = pd.DataFrame({'factor':order,'decile':deciles,'base_score':11-deciles})
    audit['held'] = audit.index.isin(held)
    audit['selection_score'] = audit.base_score * np.where(audit.held & retention,1.15,1.)
    ranked = audit.sort_values(['selection_score','factor'],ascending=False,kind='stable')
    chosen = ranked.index[:len(scores)//10]
    weights = pd.Series(1/len(chosen),index=chosen,name='weight')
    audit['selected'] = audit.index.isin(chosen)
    return weights,audit


def industry_weights(scores, industries, industry_caps, *, held=(), allow_unallocated_cash=False):
    """Paper1 p21: positive industry gets max(1,round(weight*N)) names.

    The rounded total need not equal N; each stock receives industry_weight/si.
    Inputs must already be point-in-time qualified SW1 labels and market caps.
    """
    if scores.index.has_duplicates or industries.index.has_duplicates:
        raise ValueError('Duplicate securities in industry input')
    if not scores.index.isin(industries.dropna().index).all():
        raise ValueError('Missing historical industry assignment')
    if (industry_caps<0).any() or not np.isfinite(industry_caps).all() or industry_caps.sum()<=0:
        raise ValueError('Invalid historical industry capitalization')
    industry_caps = industry_caps[industry_caps>0]
    allocation = industry_caps/industry_caps.sum()
    n = len(scores)//10
    if n<1:raise ValueError('Industry pool too small')
    _,audit = select_decile(scores,held)
    ranked = audit.sort_values(['selection_score','factor'],ascending=False,kind='stable')
    result = {}
    for industry,weight in allocation.items():
        available = ranked.index[industries.reindex(ranked.index).eq(industry)]
        if not len(available):
            if allow_unallocated_cash:continue
            raise ValueError('Positive-weight industry has no eligible names')
        count = min(len(available),max(1,int(Decimal(str(weight*n)).quantize(Decimal('1'),rounding=ROUND_HALF_UP))))
        for symbol in available[:count]:result[symbol]=float(weight)/count
    if sum(result.values())>1+1e-12 or not allow_unallocated_cash and abs(sum(result.values())-1)>1e-12:
        raise ValueError('Unallocated industry weight')
    return pd.Series(result,name='weight')
