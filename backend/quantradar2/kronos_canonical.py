"""按样本身份固定随机流；任务名称、分批和恢复位置不参与预测身份。"""
from contextlib import contextmanager
from datetime import datetime,timezone
import hashlib,json,threading,uuid
from pathlib import Path
import numpy as np
import pandas as pd

POLICY='kronos-canonical-sample-v3'
FIELDS=['open','high','low','close','volume']
PREDICTED=['predicted_'+f for f in ['open','high','low','close','volume','amount']]
LOCK=threading.RLock()


def canonical(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False)
def hashed(value):return hashlib.sha256(canonical(value).encode('utf-8')).hexdigest()


def write_json(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp');temp.write_text(canonical(value),encoding='utf-8');temp.replace(path)


def sample_identity(bars,index,config,weights,experiment_seed,symbol='000852.SH'):
    config=dict(lookback=int(config['lookback']),T=float(config['T']),top_p=float(config['top_p']),sample_count=int(config.get('sample_count',10)),horizon=5,max_context=512,amount_policy='volume_times_mean_ohlc')
    if index+5>=len(bars) or index+1<config['lookback']:raise ValueError('Insufficient causal input/calendar')
    if not 0<config['top_p']<=1 or config['T']<=0 or config['sample_count']<1:raise ValueError('Invalid sampling configuration')
    frame=bars.iloc[index-config['lookback']+1:index+1]
    values=frame[FIELDS].to_numpy(dtype=np.float64)
    if not np.isfinite(values).all():raise ValueError('Non-finite model input')
    # 全文件SHA只记入运行清单；不允许未来价格改变当前预测seed。
    window=dict(dates=frame.date.tolist(),fields=FIELDS,values=[[float(v).hex() for v in row] for row in values])
    identity=dict(policy=POLICY,symbol=symbol,signal_date=bars.date.iloc[index],input_sha256=hashed(window),
        target_dates=bars.date.iloc[index+1:index+6].tolist(),weights=weights,configuration=config,experiment_seed=int(experiment_seed))
    sample_id=hashed(identity);seed=int(sample_id[:16],16)%(2**63-1)
    return identity,sample_id,seed


@contextmanager
def torch_rng(seed,device):
    import torch
    devices=[torch.cuda.current_device()] if str(device).startswith('cuda') else []
    with LOCK,torch.random.fork_rng(devices=devices):
        torch.manual_seed(seed)
        if devices:torch.cuda.manual_seed_all(seed)
        yield


class PredictionStore:
    def __init__(self,predictor,bars,weights,experiment_seed,output,runtime,device='cuda',rng_context=None,progress=None,symbol='000852.SH'):
        self.predictor=predictor;self.bars=bars;self.weights=weights;self.seed=experiment_seed
        self.output=Path(output);self.runtime=runtime;self.device=device;self.rng=rng_context or torch_rng;self.progress=progress
        self.cache_hits=0;self.neural_calls=0
        self.symbol=symbol

    def sample(self,index,config):
        identity,sample_id,seed=sample_identity(self.bars,index,config,self.weights,self.seed,symbol=self.symbol)
        cache_id=hashed(dict(sample_id=sample_id,runtime=self.runtime));path=self.output/'cache'/cache_id[:2]/(cache_id+'.json')
        if path.exists():
            value=json.loads(path.read_text(encoding='utf-8'))
            if value.get('identity')!=identity or value.get('runtime')!=self.runtime or value.get('rows_sha256')!=hashed(value.get('rows')):raise ValueError('Corrupted/mismatched canonical cache')
            self.cache_hits+=1;return value['rows']
        c=identity['configuration'];frame=self.bars.iloc[index-c['lookback']+1:index+1][FIELDS].copy()
        past=pd.to_datetime(self.bars.date.iloc[index-c['lookback']+1:index+1]).reset_index(drop=True)
        future=pd.Series(pd.to_datetime(identity['target_dates']))
        # 每次只预测一个日期、固定10条路径，避免batch形状改变随机抽样。
        with self.rng(seed,self.device):
            forecast=self.predictor.predict_batch([frame],[past],[future],pred_len=5,T=c['T'],top_p=c['top_p'],sample_count=c['sample_count'],verbose=False)[0]
        values=forecast[['open','high','low','close','volume','amount']].to_numpy()
        if not np.isfinite(values).all() or (forecast.close<=0).any():raise ValueError('Invalid model forecast')
        generated=datetime.now(timezone.utc).isoformat();rows=[]
        for h in range(1,6):
            rows.append(dict(signal_date=identity['signal_date'],input_end=identity['signal_date'],as_of=identity['signal_date']+'T15:00:00+08:00',generated_at=generated,
                target_date=identity['target_dates'][h-1],horizon=h,seed=seed,sample_id=sample_id,input_sha256=identity['input_sha256'],experiment_seed=self.seed,
                lookback=c['lookback'],T=c['T'],top_p=c['top_p'],sample_count=c['sample_count'],**{'predicted_'+field:float(forecast[field].iloc[h-1]) for field in ['open','high','low','close','volume','amount']}))
        write_json(path,dict(identity=identity,runtime=self.runtime,rows=rows,rows_sha256=hashed(rows)))
        self.neural_calls+=1;return rows

    def predict_dates(self,indices,config,task):
        if not task or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-._' for c in task):raise ValueError('Invalid task filename')
        path=self.output/'predictions'/(task+'.csv');path.parent.mkdir(parents=True,exist_ok=True)
        existing=pd.read_csv(path,float_precision='round_trip',dtype={'seed':'int64'}) if path.exists() else pd.DataFrame()
        requested=list(dict.fromkeys(int(i) for i in indices));known=set(existing.signal_date) if len(existing) else set()
        rows=[];index_by_date={day:i for i,day in enumerate(self.bars.date)}
        # 旧任务CSV只用于恢复日期集合，数值始终从已核验的规范缓存重建。
        for day in sorted(known|set(self.bars.date.iloc[requested])):
            rows.extend(self.sample(index_by_date[day],config))
            if len(rows)%40==0:
                self._save(path,rows)
                if self.progress:self.progress(task=task,requested=len(requested),cached_dates=len(rows)//5,neural_calls=self.neural_calls,cache_hits=self.cache_hits)
        self._save(path,rows)
        return pd.DataFrame(rows)

    @staticmethod
    def _save(path,rows):
        temp=path.with_suffix('.csv.tmp');pd.DataFrame(rows).to_csv(temp,index=False,float_format='%.17g');temp.replace(path)


def legacy_pair_audit(directory,bars):
    """仅重算旧冻结文件，独立验证任务间同日期同配置的随机差异。"""
    directory=Path(directory);path=directory/'predictions/finetuned-rolling.csv'
    if not path.exists():path=directory/'predictions/rolling-base.csv'
    rolling=pd.read_csv(path);rolling=rolling[rolling.horizon==5]
    lookup={}
    for path in (directory/'predictions').glob('grid-*.csv'):
        frame=pd.read_csv(path);frame=frame[frame.horizon==5]
        for r in frame.to_dict('records'):lookup[(r['signal_date'],int(r['lookback']),float(r['T']),float(r['top_p']))]=r
    close=bars.set_index('date').close;pairs=[]
    for row in rolling.to_dict('records'):
        other=lookup.get((row['signal_date'],int(row['lookback']),float(row['T']),float(row['top_p'])))
        if other is None:continue
        a=row['predicted_close']/close[row['signal_date']]-1;b=other['predicted_close']/close[row['signal_date']]-1
        pairs.append(dict(date=row['signal_date'],rolling_return=a,grid_return=b,signal_flipped=bool((a>.005)!=(b>.005)),same_seed=bool(row['seed']==other['seed'])))
    return dict(pairs=len(pairs),same_seed=sum(p['same_seed'] for p in pairs),signal_flips=sum(p['signal_flipped'] for p in pairs),mean_absolute_return_difference=float(np.mean([abs(p['rolling_return']-p['grid_return']) for p in pairs])) if pairs else None,details=pairs)
