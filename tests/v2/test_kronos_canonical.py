from contextlib import contextmanager
import json
import numpy as np
import pandas as pd
import pytest
from quantradar2.kronos_canonical import PredictionStore,sample_identity,PREDICTED


def bars():
    x=np.arange(450,dtype=float)+5000
    return pd.DataFrame(dict(date=pd.bdate_range('2023-01-02',periods=len(x)).strftime('%Y-%m-%d'),open=x,high=x+2,low=x-2,close=x+1,volume=x*100,amount=x*x*100))


def fake_store(frame,path,seed=100,symbol='000852.SH'):
    state={}
    @contextmanager
    def rng(value,device):
        state['rng']=np.random.default_rng(value);yield
    class Predictor:
        def predict_batch(self,frames,past,future,**kwargs):
            assert len(frames)==1 and kwargs['sample_count']==10
            assert isinstance(past[0],pd.Series) and isinstance(future[0],pd.Series)
            x=frames[0].close.iloc[-1]+state['rng'].normal(0,10,(5,6))
            return [pd.DataFrame(x,columns=['open','high','low','close','volume','amount'])]
    return PredictionStore(Predictor(),frame,{'model':'one','tokenizer':'two'},seed,path,{'implementation':'test'},rng_context=rng,symbol=symbol)


CFG=dict(lookback=30,T=.6,top_p=.9)


def numeric(frame):return frame.sort_values(['signal_date','horizon']).reset_index(drop=True)[PREDICTED+['sample_id','seed','input_sha256']]


def test_identity_has_no_task_batch_or_future_price_dependency():
    original=bars();identity=sample_identity(original,300,CFG,{'m':'sha'},10)
    changed=original.copy();changed.loc[301:,['open','high','low','close','volume','amount']]*=100
    assert sample_identity(changed,300,CFG,{'m':'sha'},10)==identity
    changed.loc[300,'close']+=1
    assert sample_identity(changed,300,CFG,{'m':'sha'},10)[1]!=identity[1]
    assert sample_identity(original,300,CFG,{'m':'other'},10)[1]!=identity[1]
    assert sample_identity(original,300,CFG,{'m':'sha'},11)[1]!=identity[1]


def test_full_split_resume_order_and_aliases_have_identical_predictions(tmp_path):
    frame=bars();dates=list(range(300,311));full=fake_store(frame,tmp_path/'full')
    reference=full.predict_dates(dates,CFG,'validation')
    calls=full.neural_calls;alias=full.predict_dates(dates,CFG,'rolling-application')
    assert full.neural_calls==calls and full.cache_hits==len(dates)
    split=fake_store(frame,tmp_path/'split');split.predict_dates(dates[1::2],CFG,'different-task')
    segmented=split.predict_dates(dates[::2],CFG,'different-task')
    pd.testing.assert_frame_equal(numeric(reference),numeric(alias))
    pd.testing.assert_frame_equal(numeric(reference),numeric(segmented))
    resumed=fake_store(frame,tmp_path/'split');reloaded=resumed.predict_dates(list(reversed(dates)),CFG,'after-restart')
    assert resumed.neural_calls==0
    pd.testing.assert_frame_equal(numeric(reference),numeric(reloaded))


def test_cache_corruption_rejected(tmp_path):
    store=fake_store(bars(),tmp_path);store.sample(300,CFG)
    path=next((tmp_path/'cache').rglob('*.json'));record=json.loads(path.read_text(encoding='utf-8'));record['rows'][0]['predicted_close']+=1;path.write_text(json.dumps(record),encoding='utf-8')
    with pytest.raises(ValueError,match='Corrupted'):store.sample(300,CFG)


def test_seed_changes_prediction_identity_and_preserves_real_generation_time(tmp_path):
    frame=bars();a=fake_store(frame,tmp_path/'a',100).sample(300,CFG);b=fake_store(frame,tmp_path/'b',101).sample(300,CFG)
    assert a[0]['sample_id']!=b[0]['sample_id'] and a[0]['predicted_close']!=b[0]['predicted_close']
    assert a[0]['as_of'].startswith(frame.date.iloc[300]) and not a[0]['generated_at'].startswith(frame.date.iloc[300])


def test_store_uses_requested_symbol_instead_of_default_index(tmp_path):
    frame=bars()
    a=fake_store(frame,tmp_path/'300',symbol='000300.SH').sample(300,CFG)
    b=fake_store(frame,tmp_path/'1000',symbol='000852.SH').sample(300,CFG)
    assert a[0]['sample_id']!=b[0]['sample_id'] and a[0]['seed']!=b[0]['seed']
    record=json.loads(next((tmp_path/'300/cache').rglob('*.json')).read_text(encoding='utf-8'))
    assert record['identity']['symbol']=='000300.SH'
