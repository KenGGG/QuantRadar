import numpy as np
import pandas as pd
import pytest

from quantradar2.hmm_reproduction import (
    stock_observations,cross_sectional_features,rolling_up_sequences,
    sequence_log_likelihood,select_decile,industry_weights,
)


def test_stable_up_labels_exclude_float_roundoff_at_multiple_price_scales():
    features = np.ones((3, 3, 1))
    first = np.array([1., 1024., 1.])
    epsilon = np.finfo(np.float64).eps
    second = first * (1 + epsilon * np.array([1, 32, 33]))
    closes = np.stack((first, second, second))
    eligible = np.ones(closes.shape, dtype=bool)
    options = dict(horizon=1, periods=1, length=1)
    _, legacy = rolling_up_sequences(features, closes, eligible, eligible, 1, **options)
    _, stable = rolling_up_sequences(features, closes, eligible, eligible, 1,
                                     label_rule='relative-32eps-v1', **options)
    assert [row[0] for row in legacy] == [0, 1, 2]
    assert [row[0] for row in stable] == [2]


def test_published_six_features_and_invalid_share_missingness():
    bars=pd.DataFrame({'open':[10.,10.],'high':[12.,12.],'low':[9.,9.],
                       'close':[11.,11.],'volume':[200.,200.]})
    out=stock_observations(bars,pd.Series([1000.,0.]))
    np.testing.assert_allclose(out.iloc[0][['close_open','high_open','open_low','turnover','float_cap']],
                               [.1,.2,.1,.2,11000])
    assert pd.isna(out.iloc[1].turnover) and pd.isna(out.iloc[1].float_cap)


def test_cross_section_ignores_future_prices_and_nonmembers():
    raw=np.array([[[1.],[2.],[1e9]],[[np.nan],[4.],[1e9]],[[8.],[2.],[1.]]])
    mask=np.array([[True,True,False]]*3)
    z=cross_sectional_features(raw,mask)
    changed=raw.copy();changed[2]=1e10
    np.testing.assert_array_equal(z[:2],cross_sectional_features(changed,mask)[:2])
    np.testing.assert_allclose(z[:2,:2,0],[[-1,1],[-1,1]])
    assert np.isnan(z[:,2]).all()


def test_rolling_samples_labels_and_sequence_boundaries():
    x=np.arange(70*2*6,dtype=float).reshape(70,2,6)
    close=np.tile(np.arange(70,dtype=float)[:,None]+10,(1,2))
    members=np.ones((70,2),dtype=bool)
    seq,ids=rolling_up_sequences(x,close,members,members,59)
    assert len(seq)==20 and seq.shape==(20,10,6)
    assert max(i[-1] for i in ids)==59 and min(i[1] for i in ids)==0
    later=x.copy();later[60:]=-1e12
    later_close=close.copy();later_close[60:]=.01
    replay,replay_ids=rolling_up_sequences(later,later_close,members,members,59)
    np.testing.assert_array_equal(seq,replay);assert ids==replay_ids
    assert np.array_equal(seq[0],x[45:55,0])
    with pytest.raises(ValueError,match='warmup'):
        rolling_up_sequences(x,close,members,members,58)


def test_forward_matches_hmm_library_individual_sequences_and_permutation():
    from hmmlearn.hmm import GMMHMM
    model=GMMHMM(n_components=2,n_mix=2,covariance_type='diag')
    model.startprob_=np.array([.7,.3]);model.transmat_=np.array([[.9,.1],[.2,.8]])
    model.weights_=np.array([[.5,.5],[.4,.6]])
    model.means_=np.array([[[0.],[2.]],[[4.],[6.]]]);model.covars_=np.ones((2,2,1))
    x=np.array([[[0.],[1.],[2.]],[[6.],[6.],[5.]]])
    got=sequence_log_likelihood(model,x)
    np.testing.assert_allclose(got,[model.score(s) for s in x],atol=1e-12)
    np.testing.assert_array_equal(got[::-1],sequence_log_likelihood(model,x[::-1]))


def test_batched_EM_matches_pinned_library_for_separate_sequences():
    from hmmlearn.hmm import GMMHMM
    from quantradar2.hmm_batched import BatchedGMMHMM
    from threadpoolctl import threadpool_limits
    x=np.random.default_rng(41).normal(size=(8*10,3));lengths=np.full(8,10)
    config=dict(n_components=3,n_mix=2,covariance_type='diag',random_state=29,n_iter=6,tol=0)
    with threadpool_limits(limits=1):
        reference=GMMHMM(**config).fit(x,lengths)
        batched=BatchedGMMHMM(**config).fit(x,lengths)
    np.testing.assert_allclose(reference.monitor_.history,batched.monitor_.history,rtol=1e-12,atol=1e-10)
    for name in ['startprob_','transmat_','weights_','means_','covars_']:
        np.testing.assert_allclose(getattr(reference,name),getattr(batched,name),rtol=1e-10,atol=1e-11)


def test_incumbent_ninth_score_retained_but_eighth_not():
    scores=pd.Series(np.arange(100,0,-1),index=[f'S{i:03}' for i in range(100)])
    w,audit=select_decile(scores,['S010','S020'])
    assert 'S010' in w and 'S020' not in w
    assert audit.loc['S010','selection_score']==pytest.approx(10.35)
    assert len(w)==10 and w.sum()==pytest.approx(1)


def test_industry_rounding_keeps_industry_weight_not_equal_stock_weights():
    scores=pd.Series(np.arange(100,0,-1),index=[f'S{i:03}' for i in range(100)])
    industries=pd.Series(['A']*99+['B'],index=scores.index)
    w=industry_weights(scores,industries,pd.Series({'A':99.,'B':1.}))
    assert len(w)==11 and w['S099']==pytest.approx(.01)
    assert w.drop('S099').sum()==pytest.approx(.99)
    with pytest.raises(ValueError,match='Missing historical industry'):
        industry_weights(scores,industries.drop('S099'),pd.Series({'A':99.,'B':1.}))
    retained=industry_weights(scores,industries,pd.Series({'A':90.,'B':1.,'C':9.}),allow_unallocated_cash=True)
    assert retained.sum()==pytest.approx(.91)
