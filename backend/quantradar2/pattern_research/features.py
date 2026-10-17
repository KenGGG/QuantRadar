"""Alpha158DL formula adapter; upstream identity in research-reuse-map.md.

Finite windows only. No vwap/unit inference, backward fill or recursive features.
Numerical parity status is tracked separately from formula provenance.
"""
import numpy as np
import pandas as pd

VERSION = 'qlib-alpha158-subset-v1'
WINDOWS = (5, 10, 20, 60)


def compute(frame, windows=WINDOWS):
    if not frame.index.is_unique or not frame.index.is_monotonic_increasing:
        raise ValueError('Features require unique increasing session dates')
    o, h, l, c, v = (frame[k].astype(float) for k in ('open','high','low','close','volume'))
    if (frame[['open','high','low','close']] <= 0).any().any() or (v < 0).any():
        raise ValueError('Invalid OHLCV values')
    spread = h-l+1e-12
    upper = h-np.maximum(o,c)
    lower = np.minimum(o,c)-l
    out = dict(KMID=(c-o)/o, KLEN=(h-l)/o, KMID2=(c-o)/spread,
               KUP=upper/o, KUP2=upper/spread, KLOW=lower/o,
               KLOW2=lower/spread, KSFT=(2*c-h-l)/o, KSFT2=(2*c-h-l)/spread,
               OPEN0=o/c, HIGH0=h/c, LOW0=l/c)
    for d in windows:
        if type(d) is not int or not 2 <= d <= 252:
            raise ValueError('Feature window out of range')
        # Qlib rolling operators use partial windows at the start of a series.
        r = c.rolling(d, min_periods=1)
        out.update({f'ROC{d}':c.shift(d)/c, f'MA{d}':r.mean()/c,
                    f'STD{d}':r.std(ddof=1)/c,
                    f'MAX{d}':h.rolling(d,min_periods=1).max()/c,
                    f'MIN{d}':l.rolling(d,min_periods=1).min()/c,
                    f'QTLU{d}':r.quantile(.8)/c, f'QTLD{d}':r.quantile(.2)/c,
                    f'RSV{d}':(c-l.rolling(d,min_periods=1).min())/
                    (h.rolling(d,min_periods=1).max()-l.rolling(d,min_periods=1).min()+1e-12),
                    f'VMA{d}':v.rolling(d,min_periods=1).mean()/(v+1e-12),
                    f'VSTD{d}':v.rolling(d,min_periods=1).std(ddof=1)/(v+1e-12)})
    return pd.DataFrame(out, index=frame.index).replace([np.inf,-np.inf],np.nan)
