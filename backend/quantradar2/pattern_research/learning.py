"""Calendar rolling models with label maturity and immutable prediction caches."""
import hashlib
import json
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.pipeline import make_pipeline
from sklearn.tree import DecisionTreeClassifier
from .features import VERSION, compute


def labels(frame, horizon=60, target_return=.2, max_drawdown=.15):
    """Close-t observation, next-session open entry, horizon-session outcome.

    Unfinished labels remain missing. Label maturity is the outcome close, never
    the date on which the target was first reached. Blocks identify overlapping
    outcomes for grouped diagnostics; temporal training additionally purges them.
    """
    if type(horizon) is not int or not 2 <= horizon <= 252:
        raise ValueError('Label horizon out of range')
    result = pd.DataFrame(index=frame.index, columns=['label','available_at','event_group'])
    for i in range(len(frame)-horizon):
        window = frame.iloc[i+1:i+horizon+1]
        entry = float(window.open.iloc[0])
        path = window.close.to_numpy(dtype=float)
        if entry <= 0 or not np.isfinite(path).all():
            continue
        cumulative_peak = np.maximum.accumulate(np.r_[entry, path])
        drawdown = np.max(1-np.r_[entry,path]/cumulative_peak)
        result.iloc[i] = [int(path[-1]/entry-1 >= target_return and drawdown <= max_drawdown),
                          frame.index[i+horizon], i//horizon]
    result['label'] = pd.to_numeric(result.label)
    result['available_at'] = pd.to_datetime(result.available_at)
    return result


def identity(panel, config):
    h = hashlib.sha256(json.dumps(dict(version=VERSION, config=config),sort_keys=True).encode())
    for security, frame in sorted(panel.items()):
        h.update(security.encode())
        h.update(pd.util.hash_pandas_object(frame,index=True).values.tobytes())
    h.update(Path(__file__).read_bytes())
    h.update(Path(__file__).with_name('features.py').read_bytes())
    return h.hexdigest()


def rolling(panel, config, directory):
    """Config excludes all exit/position rules, so those reuse predictions."""
    allowed = {'horizon','target_return','max_drawdown','features','model','depth',
               'seed','train_sessions','retrain_sessions','predict_start','predict_end','exclude_train',
               'pattern_query','pattern_pre_window'}
    if set(config)-allowed:
        raise ValueError('Unknown prediction configuration')
    cache_id = identity(panel,config)
    target = Path(directory)/cache_id
    done = target/'DONE.json'
    if done.exists():
        info = json.loads(done.read_text())
        if hashlib.sha256((target/'predictions.json').read_bytes()).hexdigest()!=info['prediction_sha256']:
            raise ValueError('Prediction cache checksum mismatch')
        return dict(info,cache_hit=True,path=str(target))
    target.mkdir(parents=True,exist_ok=True)
    pieces = []
    for security, frame in sorted(panel.items()):
        x = compute(frame)
        y = labels(frame,config.get('horizon',60),config.get('target_return',.2),config.get('max_drawdown',.15))
        piece = x.join(y)
        piece['security'] = security
        piece['as_of'] = frame.index
        piece['earliest_execution_time'] = pd.Series(frame.index,index=frame.index).shift(-1)
        pieces.append(piece)
    data = pd.concat(pieces,ignore_index=True)
    features = config.get('features',list(compute(next(iter(panel.values()))).columns))
    if not features or set(features)-set(data.columns) or set(features)&{'label','available_at','event_group','security','as_of','earliest_execution_time'}:
        raise ValueError('Unregistered model features')
    sessions = sorted(data.as_of.unique())
    start = pd.Timestamp(config['predict_start']); end = pd.Timestamp(config['predict_end'])
    training = config.get('train_sessions',756); step = config.get('retrain_sessions',63)
    if type(training) is not int or training < 60 or type(step) is not int or step < 1:
        raise ValueError('Invalid rolling schedule')
    predictions = []; folds = []; model = None; last_fit = -step
    for j, day in enumerate(sessions):
        if not start <= day <= end:
            continue
        # Train before the predicted close; same-day labels are not yet known.
        if model is None or j-last_fit >= step:
            cutoff = sessions[j-1] if j else day-pd.Timedelta(days=1)
            lower = sessions[max(0,j-training)]
            train = data[(data.as_of>=lower)&(data.available_at<=cutoff)&(data.as_of<=cutoff)&data.label.notna()]
            train = train[~train.security.isin(config.get('exclude_train',[]))]
            if len(train)<40 or train.label.nunique()<2:
                continue
            seed = config.get('seed',17)
            if config.get('model','tree') == 'tree':
                estimator = DecisionTreeClassifier(max_depth=config.get('depth',3),min_samples_leaf=20,random_state=seed)
            elif config['model']=='hist':
                estimator = HistGradientBoostingClassifier(max_iter=60,max_leaf_nodes=7,random_state=seed)
            else:
                raise ValueError('Unknown model family')
            model = make_pipeline(SimpleImputer(strategy='median',keep_empty_features=True),estimator)
            weights=np.ones(len(train))
            event_rows=[]
            if config.get('pattern_query'):
                from .matching import search
                # Search anew at this training cutoff: global future top-k
                # matches must never influence past sample selection/weights.
                prefix={s:f.loc[:cutoff] for s,f in panel.items() if s not in config.get('exclude_train',[])}
                events=search(config['pattern_query'],prefix,limit=10,
                              minimum_return=config.get('target_return',.2))
                pre=config.get('pattern_pre_window',30)
                for security,rows in events.items():
                    frame=prefix[security]
                    for event in rows:
                        a=max(0,event['start']-pre);b=event['start']
                        if b==0:continue
                        mask=(train.security==security)&train.as_of.isin(frame.index[a:b])
                        weights[mask.to_numpy()]=2.
                        event_rows.append(dict(security=security,start=str(frame.index[event['start']].date()),
                            end=str(frame.index[event['end']].date()),pre_start=str(frame.index[a].date()),
                            pre_end=str(frame.index[b-1].date()),distance=event['distance'],
                            mature_rows=int(mask.sum()),success_rows=int(train.loc[mask,'label'].sum())))
            model.fit(train[features],train.label.astype(int),**{model.steps[-1][0]+'__sample_weight':weights})
            model_id = cache_id+'-'+str(len(folds))
            joblib.dump(model,target/(model_id+'.joblib'))
            fold = dict(model_id=model_id,trained_until=pd.Timestamp(cutoff).isoformat(),
                        label_available_until=train.available_at.max().isoformat(),
                        train_count=len(train),securities=sorted(train.security.unique().tolist()),
                        training_as_of_min=train.as_of.min().isoformat(),training_as_of_max=train.as_of.max().isoformat())
            fold['pattern_events']=event_rows
            fold['independence']='overlapping labels purged at cutoff; within-training rows and same-date stocks are correlated, not independent events'
            folds.append(fold); last_fit=j
        today = data[data.as_of==day]
        scores = model.predict_proba(today[features])[:,1]
        for (_, row), score in zip(today.iterrows(),scores):
            if pd.isna(row.earliest_execution_time):
                continue
            predictions.append(dict(security=row.security,as_of=pd.Timestamp(day).isoformat(),
                                    earliest_execution_time=row.earliest_execution_time.isoformat(),
                                    model_id=model_id,trained_until=fold['trained_until'],
                                    label_available_until=fold['label_available_until'],
                                    score=float(score),data_identity=cache_id))
    payload = json.dumps(predictions,sort_keys=True,allow_nan=False).encode()
    (target/'predictions.json').write_bytes(payload)
    info = dict(cache_id=cache_id,folds=folds,prediction_count=len(predictions),
                prediction_sha256=hashlib.sha256(payload).hexdigest(),config=config)
    done.write_text(json.dumps(info,indent=2),encoding='utf-8')
    return dict(info,cache_hit=False,path=str(target))
