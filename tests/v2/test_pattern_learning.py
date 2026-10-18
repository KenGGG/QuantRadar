import json
import numpy as np
import pandas as pd
import pytest
from quantradar2.pattern_research.learning import labels,rolling,identity


def panel():
    rng=np.random.default_rng(123)
    days=pd.bdate_range('2018-01-01',periods=480)
    out={}
    for symbol in ['a','b']:
        c=30*np.exp(np.cumsum(rng.normal(.001,.025,len(days))))
        out[symbol]=pd.DataFrame(dict(open=c,high=c*1.01,low=c*.99,close=c,
                                      volume=rng.integers(100,10000,len(c))),index=days)
    return out


def test_unmatured_labels_and_next_open():
    f=panel()['a']; y=labels(f,20,.02,.2)
    assert y.label.tail(20).isna().all()
    assert y.available_at.iloc[0]==f.index[20]
    altered=f.copy();altered.loc[f.index[1],'open']*=2
    assert labels(altered,20,-.5,.2).label.iloc[0]==0


def test_rolling_maturity_future_perturbation_and_cache(tmp_path):
    p=panel();days=p['a'].index
    config=dict(horizon=20,target_return=.02,max_drawdown=.2,train_sessions=200,
                retrain_sessions=25,predict_start=str(days[250].date()),predict_end=str(days[350].date()),
                features=['MA5','ROC20','STD20'],model='tree',depth=3)
    config.update(pattern_query=p['a'].close.iloc[40:60].tolist(),pattern_pre_window=10)
    a=rolling(p,config,tmp_path)
    assert a['prediction_count']>0
    assert rolling(p,config,tmp_path)['cache_hit']
    pred=json.loads((tmp_path/a['cache_id']/'predictions.json').read_text())
    assert all(row['label_available_until']<=row['trained_until']<row['as_of']<row['earliest_execution_time'] for row in pred)
    assert all(event['end']<=fold['trained_until'][:10] for fold in a['folds'] for event in fold['pattern_events'])
    changed={s:f.copy() for s,f in p.items()}
    for f in changed.values():f.iloc[352:]*=3
    b=rolling(changed,config,tmp_path)
    pred2=json.loads((tmp_path/b['cache_id']/'predictions.json').read_text())
    # Cache/model IDs reflect new data, while lawful historical decisions agree.
    strip=lambda rows:[{k:v for k,v in row.items() if k not in ['model_id','data_identity']} for row in rows]
    assert strip(pred)==strip(pred2)
    assert identity(p,dict(config,depth=2))!=a['cache_id']
    (tmp_path/a['cache_id']/'predictions.json').write_text('[]')
    with pytest.raises(ValueError,match='checksum'):
        rolling(p,config,tmp_path)
