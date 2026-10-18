"""Leakage, missing-data, causality and model-inference checks for ML01."""
import importlib.util
import json
import sys
from pathlib import Path
import numpy as np
import pandas as pd
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'scripts'))
import v2_hj_ml01 as ml

def strategy():
    spec=importlib.util.spec_from_file_location('mlstrategy',ROOT/'examples/v2/hj_etf_ml01.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

def test_future_columns_cannot_enter_models():
    assert not any(k.startswith(('y_','label_','future','unlimited')) for k in ml.STATIC+ml.DYNAMIC)
    for p in (ml.OUT/'models').glob('*.json'):
        m=json.loads(p.read_text());models=[x for h in m['A'].values() for x in h.values()]+list(m['B'].values())
        assert models and all(set(x['features'])<=set(ml.DYNAMIC) for x in models)

def test_training_labels_mature_and_events_never_cross_fold():
    membership=pd.read_csv(ml.OUT/'training_membership.csv.gz');pred=pd.read_csv(ml.OUT/'predictions_A.csv')
    assert (membership.label_end<membership.cutoff).all()
    assert (membership.feature_date<membership.label_end).all()
    for (fold,_),g in membership.groupby(['fold','model']):
        assert not set(g.event_id)&set(pred[pred.fold==fold].event_id)
    c=ml.config();assert c['embargo_sessions']>=10

def test_missing_labels_and_history_do_not_get_imputed():
    a=pd.read_csv(ml.OUT/'training_entries.csv');assert len(a)==112
    complete=a[[f'y_net_{h}' for h in ml.HORIZONS]].notna().all(axis=1)
    assert (complete==a.all_labels).all()
    assert (~a.input_complete).any()  # newly listed fund has no invented 60-day bars
    df=a.copy();df['label_end']=df.label_end.fillna('')
    tr=ml.train_subset(df,'2025-12-18',2026,True)
    assert tr.input_complete.all() and tr.all_labels.all()

def test_same_date_is_never_split_between_test_years():
    p=pd.read_csv(ml.OUT/'predictions_A.csv');a=pd.read_csv(ml.OUT/'training_entries.csv')
    joined=p.merge(a[['event_id','signal_date']],on='event_id')
    assert joined.groupby('signal_date').fold.nunique().max()==1

def test_portable_logistic_matches_sklearn():
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler
    x=pd.DataFrame({'a':[-2.,-1.,0.,1.,2.],'b':[1.,0.,1.,0.,1.]});y=np.array([0,0,0,1,1])
    scale=StandardScaler().fit(x);model=LogisticRegression(C=.1).fit(scale.transform(x),y)
    m={'features':['a','b'],'mean':scale.mean_.tolist(),'scale':scale.scale_.tolist(),'coef':model.coef_[0].tolist(),'intercept':float(model.intercept_[0]),'kind':'logistic'}
    got=[strategy().infer(m,r) for r in x.to_dict('records')]
    np.testing.assert_allclose(got,model.predict_proba(scale.transform(x))[:,1],atol=1e-12)

def test_action_path_does_not_use_future_actions_or_entry_entitlement():
    f=pd.DataFrame({'open':[10.,10.,5.,6.],'close':[10.,10.,5.,6.],'low':[9.,9.,4.5,5.]},index=['2020-01-01','2020-01-02','2020-01-03','2020-01-04'])
    a=[{'date':'2020-01-01','scale_factor':2.,'cash_per_share':2.},{'date':'2020-01-03','scale_factor':2.,'cash_per_share':.1}]
    z=ml.unit_path(f,a,'2020-01-01')
    assert z.qty.iloc[0]==1 and z.income.iloc[0]==0
    assert z.qty.iloc[2]==2 and z.income.iloc[2]==.1
    changed=f.copy();changed.loc['2020-01-04','close']=999
    pd.testing.assert_frame_equal(z.iloc[:3],ml.unit_path(changed,a,'2020-01-01').iloc[:3])

def test_frozen_signals_and_input_hashes():
    c=ml.check_sources();a=pd.read_csv(ml.OUT/'training_entries.csv');original=pd.read_csv(ml.PARENT/'current_signals.csv')
    assert c['n_signals']==len(a)==112
    assert set(a.event_id)==set(original.event_id)
    assert c['automatic_orders'] is False

def test_embargo_is_in_sessions_not_natural_days():
    days=['2020-12-28','2020-12-29','2020-12-30','2020-12-31','2021-01-04','2021-01-05']
    assert ml.cutoff_for(2021,days,2)=='2020-12-30'
