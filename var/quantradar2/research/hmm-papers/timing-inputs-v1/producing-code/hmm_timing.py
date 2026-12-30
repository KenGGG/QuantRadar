"""Paper2 technical features, causal terminal-state decoding and state pools.

Indicator periods not disclosed by the authors are fixed engineering choices;
they must remain visible in the experiment plan and are not fitted to returns.
"""
from __future__ import annotations
import numpy as np
import pandas as pd

PUBLISHED_FEATURES=['ATR14','efficiency20','return1','MACD','AR','MFI']
FEATURE_CONVENTIONS={
    'ATR14':'Wilder14 seeded by first14 true ranges',
    'efficiency20':'absolute20-session price displacement / sum absolute daily displacement',
    'return1':'simple close-to-close fraction',
    'MACD':'2*(EMA12-EMA26-EMA9(EMA12-EMA26)), adjust=False',
    'AR':'100*rolling26 sum(high-open)/sum(open-low)',
    'MFI':'typical-price volume flow14, unchanged-price flow excluded',
    'BR':'100*rolling26 sum(max(high-previous_close,0))/sum(max(previous_close-low,0))',
    'MA5_MA20':'MA5/MA20-1', 'amplitude':'(high-low)/previous_close',
    'ROC':'100*(close/close.shift(10)-1)',
    'CCI':'typical price14, mean absolute deviation, constant0.015',
    'close_MA20':'close/MA20-1', 'BIAS':'100*(close/MA6-1)',
    'close_MA5':'close/MA5-1', 'RSI':'Wilder14 gains/losses',
    'PVT':'cumulative volume*simple return, initialized at0 at input warmup start',
    'efficiency5':'absolute5-session displacement / sum absolute daily displacement',
    'OBV':'cumulative signed-close-change volume, initialized at0 at input warmup start',
}


def _wilder(series,period=14):
    values=series.to_numpy(dtype=float);out=np.full(len(values),np.nan)
    initial=series.rolling(period,min_periods=period).mean().to_numpy()
    valid=np.flatnonzero(np.isfinite(initial))
    if not len(valid):return pd.Series(out,index=series.index)
    first=int(valid[0]);out[first]=initial[first]
    for i in range(first+1,len(values)):
        if np.isfinite(values[i]) and np.isfinite(out[i-1]):out[i]=((period-1)*out[i-1]+values[i])/period
    return pd.Series(out,index=series.index)


def timing_features(bars):
    if bars.index.has_duplicates or not bars.index.is_monotonic_increasing:raise ValueError('Unordered price dates')
    required=bars[['open','high','low','close','volume']].astype(float)
    if not np.isfinite(required.to_numpy()).all():raise ValueError('Nonfinite timing input')
    if (required[['open','high','low','close']]<=0).any().any() or (required.volume<0).any():raise ValueError('Invalid timing quote')
    o,h,l,c,v=[required[k] for k in ['open','high','low','close','volume']]
    prior=c.shift(1);delta=c.diff();ret=c/prior-1;typical=(h+l+c)/3
    tr=pd.concat([h-l,(h-prior).abs(),(l-prior).abs()],axis=1).max(axis=1)
    ratio=lambda n,d:n/d.replace(0,np.nan)
    ema12=c.ewm(span=12,adjust=False,min_periods=12).mean()
    ema26=c.ewm(span=26,adjust=False,min_periods=26).mean()
    dif=ema12-ema26;dea=dif.ewm(span=9,adjust=False,min_periods=9).mean()
    flow=typical*v;tpchange=typical.diff()
    positive=flow.where(tpchange>0,0).rolling(14).sum()
    negative=flow.where(tpchange<0,0).rolling(14).sum()
    mfi=100-100/(1+ratio(positive,negative))
    mfi=mfi.mask((negative==0)&(positive>0),100).mask((negative==0)&(positive==0)&(v.rolling(14).sum()>0),50)
    gains=_wilder(delta.clip(lower=0));losses=_wilder((-delta).clip(lower=0))
    rsi=100-100/(1+ratio(gains,losses));rsi=rsi.mask((losses==0)&(gains>0),100).mask((losses==0)&(gains==0),50)
    ma5,ma20=c.rolling(5).mean(),c.rolling(20).mean()
    mad=typical.rolling(14).apply(lambda a:np.mean(np.abs(a-a.mean())),raw=True)
    result=pd.DataFrame({
        'ATR14':_wilder(tr),'efficiency20':ratio((c-c.shift(20)).abs(),delta.abs().rolling(20).sum()),
        'return1':ret,'MACD':2*(dif-dea),
        'AR':100*ratio((h-o).rolling(26).sum(),(o-l).rolling(26).sum()),'MFI':mfi,
        'BR':100*ratio((h-prior).clip(lower=0).rolling(26).sum(),(prior-l).clip(lower=0).rolling(26).sum()),
        'MA5_MA20':ma5/ma20-1,'amplitude':(h-l)/prior,'ROC':100*(c/c.shift(10)-1),
        'CCI':ratio(typical-typical.rolling(14).mean(),.015*mad),
        'close_MA20':c/ma20-1,'BIAS':100*(c/c.rolling(6).mean()-1),'close_MA5':c/ma5-1,'RSI':rsi,
        'PVT':(v*ret.fillna(0)).cumsum(),
        'efficiency5':ratio((c-c.shift(5)).abs(),delta.abs().rolling(5).sum()),
        'OBV':(np.sign(delta).fillna(0)*v).cumsum(),
    },index=bars.index)
    return result.replace([np.inf,-np.inf],np.nan)


def causal_viterbi_states(model,observations,*,project_next=False):
    """Best terminal state of each observed prefix; never full-path backtracking.

    Default assigns the terminal state through t to next-session exposure.
    An explicitly named alternative projects one transition with no new emission.
    """
    x=np.asarray(observations,dtype=float)
    if x.ndim!=2 or not len(x) or not np.isfinite(x).all():raise ValueError('Finite nonempty observations required')
    emission=model._compute_log_likelihood(x)
    with np.errstate(divide='ignore'):
        transition=np.log(model.transmat_);start=np.log(model.startprob_)
    delta=start+emission[0];states=[]
    for t in range(len(x)):
        if t:delta=np.max(delta[:,None]+transition,axis=0)+emission[t]
        # Rescale scores to avoid magnitude growth, preserving every argmax.
        delta=delta-np.max(delta)
        terminal=np.max(delta[:,None]+transition,axis=0) if project_next else delta
        states.append(int(np.argmax(terminal)))
    return np.asarray(states,dtype=int)


def profitable_states(nav,minimum,maximum,*,interpretation='all_path_floor'):
    returns=np.asarray(nav)-1
    if interpretation=='all_path_floor':stable=np.asarray(minimum)>-.03
    elif interpretation=='literal_exists':stable=np.asarray(maximum)>-.03
    else:raise ValueError('Unknown equation10 interpretation')
    return (returns>.15)|((returns>.05)&stable)


def virtual_state_wealth(opens,closes,forecasts,states,*,cost=.0015):
    """Separate full-investment virtual account for every state, shifted one day.

    Account targets for day t depend only on the forecast made at t-1. Initial
    state NAV1 is included in running extrema used by the profitability condition.
    """
    opens,closes=np.asarray(opens,dtype=float),np.asarray(closes,dtype=float)
    forecasts=np.asarray(forecasts,dtype=int)
    if not len(opens) or len(opens)!=len(closes) or len(opens)!=len(forecasts):raise ValueError('Invalid state-account lengths')
    if not np.isfinite(opens).all() or not np.isfinite(closes).all() or (opens<=0).any() or (closes<=0).any():raise ValueError('Invalid state-account prices')
    if ((forecasts<0)|(forecasts>=states)).any():raise ValueError('State outside declared model')
    nav=np.ones((len(opens),states));low=np.zeros_like(nav);high=np.zeros_like(nav)
    previous=np.zeros(states);cash=np.ones(states);units=np.zeros(states)
    minimum=np.zeros(states);maximum=np.zeros(states)
    for t in range(len(opens)):
        target=np.eye(states)[forecasts[t-1]] if t else np.zeros(states)
        # Next-open entry/exit: old holdings earn the overnight gap, new holdings
        # earn only today's open-to-close move. No future close enters the order.
        sell=(previous==1)&(target==0);buy=(previous==0)&(target==1)
        cash[sell]+=units[sell]*opens[t]*(1-cost);units[sell]=0
        units[buy]=cash[buy]/((1+cost)*opens[t]);cash[buy]=0
        value=cash+units*closes[t]
        previous=target
        minimum=np.minimum(minimum,value-1);maximum=np.maximum(maximum,value-1)
        nav[t]=value;low[t]=minimum;high[t]=maximum
    return nav,low,high


def ahp_weights():
    priorities=np.array([6.,5.,4.,3.,2.])
    matrix=priorities[:,None]/priorities[None,:]
    values,vectors=np.linalg.eig(matrix)
    vector=np.real(vectors[:,np.argmax(values.real)]);weights=vector/vector.sum()
    return matrix,weights


def feature_score(annual_pct,drawdown_pct,sharpe,win_pct,opens):
    # Eq9/12: Sharpe0..10 mapped to0..100; other printed metrics0..100.
    metrics=np.array([annual_pct,-abs(drawdown_pct),sharpe*10,win_pct,-opens],dtype=float)
    if not np.isfinite(metrics).all():return None
    return float(ahp_weights()[1]@metrics)
