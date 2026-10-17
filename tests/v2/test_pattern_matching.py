import numpy as np
import pandas as pd
import pytest
from quantradar2.pattern_research.matching import match, search
from quantradar2.pattern_research.features import compute


def test_mass_against_independent_normalized_distance():
    rng = np.random.default_rng(9)
    x = rng.normal(size=150).cumsum()+50
    q = x[40:55].copy()
    rows = match(q,x,limit=8)
    z = lambda a: (a-a.mean())/a.std(ddof=0)
    for row in rows:
        expected = np.linalg.norm(z(q)-z(x[row['start']:row['end']+1]))
        # MASS uses FFT dot products; exact self-matches accumulate cancellation.
        assert row['distance'] == pytest.approx(expected,abs=5e-6)
    assert rows[0]['start'] == 40
    assert len({i for r in rows for i in range(r['start'],r['end']+1)}) == len(rows)*len(q)


def test_no_cross_security_windows():
    q = [1.,2.,4.,7.,11.]
    panel = {s:pd.DataFrame({'close':x}) for s,x in [('a',[1,2,4]),('b',[7,11,12])]}
    assert search(q,panel) == {'a':[], 'b':[]}


def test_feature_prefix_and_warmup_invariance():
    rng = np.random.default_rng(18)
    c = 20+np.cumsum(rng.normal(0,.1,300))
    f = pd.DataFrame(dict(open=c-.1,high=c+.3,low=c-.4,close=c,volume=rng.integers(0,1000,300)),
                     index=pd.bdate_range('2020-01-01',periods=300))
    a = compute(f)
    altered = f.copy(); altered.iloc[200:]*=9
    pd.testing.assert_frame_equal(a.iloc[:200], compute(altered).iloc[:200])
    pd.testing.assert_frame_equal(a.iloc[150:], compute(f.iloc[70:]).iloc[80:])
    assert a.ROC5.iloc[90] == pytest.approx(c[85]/c[90])
