"""Real Kronos report pipeline. No synthetic market data or live orders.

Prepare with .venv-v2 Python; infer with var/kronos/venv Python.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import itertools
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'backend'))
import pandas as pd
import numpy as np
from quantradar2.kronos_research import (digest, validate_bars, mature_validation_dates,
                                        prediction_metrics, backtest)
BASE = ROOT/'var/kronos'
OUT = BASE/'reproduction'
FEATURES = ['open', 'high', 'low', 'close', 'volume', 'amount']


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix+'.tmp')
    temp.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    temp.replace(path)


def progress(**value):
    write(OUT/'progress.json', dict(updated_at=datetime.now(timezone.utc).isoformat(), **value))
    print(json.dumps(value, ensure_ascii=False), flush=True)


def prepare():
    from quantradar2.data_health import qmt_roots
    from quantradar2.qmt_files import read_file, provenance
    path = next((p for root in qmt_roots() for p in [root/'SH/86400/000852.DAT'] if p.is_file()), None)
    if path is None:
        raise ValueError('CSI1000 local QMT daily file unavailable')
    before = digest(path)
    raw = read_file(path)
    if before != digest(path):
        raise ValueError('Source changed during snapshot')
    bars = validate_bars(pd.DataFrame(raw)[['date']+FEATURES])
    # Freeze only dates required for this historical report, not later prices.
    bars = bars[(bars.date >= '2014-01-01')&(bars.date <= '2025-10-15')]
    OUT.mkdir(parents=True, exist_ok=True)
    bars.to_csv(OUT/'bars.csv', index=False)
    document = BASE/'source.pdf'
    source = dict(path=str(path), sha256=before, bars_sha256=digest(OUT/'bars.csv'),
                  first_date=bars.date.iloc[0], last_date=bars.date.iloc[-1], rows=len(bars),
                  parser=provenance(), symbol='000852.SH',
                  units='QMT file parser raw volume/amount conventions; scale not Wind-verified',
                  calendar='observed index sessions; not a separately certified exchange calendar',
                  price_adjustment='raw index levels, not an ETF total-return series')
    protocol = dict(report_sha256=digest(document), report_pages=22,
        report_url='https://rdfile.gw.com.cn/new/caihui/rsr/FBTD/2025/2025-10/2025-10-16/4EA838F8E94D8821DDA61CACC31A30D3.pdf',
        period=['2025-01-01','2025-09-30'], source_pages=[11,14,15,16],
        baseline=dict(lookback=400,horizon=5,T=.6,top_p=.9,sample_count=10),
        timing=dict(threshold=.005,long_only=True,entry='next_session_open',hold_sessions=5,exit='fifth_session_close'),
        assumptions=['Exit at fifth close: exact exit phase is not disclosed in report.',
          'Fractional index units; index is not directly tradable. No ETF tracking, lot or liquidity model.',
          'Report does not specify costs; show zero-cost and 5 bps per side diagnostics.',
          'Fixed inference seed 20251011, FP32, no TF32, batch size 4; original seed/version unavailable.',
          'Amount synthesized as volume times mean OHLC because report specifies only OHLCV, matching official predictor fallback.',
          'Validation excludes signals whose day5 target is not known before test month starts.',
          'Current upstream commit/weight revisions differ from unspecified report revisions; pretrained overlap is not independently audited.'],
        finetune=dict(status='blocked_missing_qualified_constituent_panel', training=['2010-01-01','2022-12-31'],
          validation=['2023-01-01','2024-12-31'],lookback=250,horizon=5,epochs=10,
          batch_size=30,samples_per_epoch=60000,betas=[.9,.95],weight_decay=.1,
          tokenizer_lr=.0002,predictor_lr=.00001,
          missing=['Historical CSI1000 membership and delisted-stock coverage','Point-in-time adjusted 2010-2024 constituent OHLCV and eligibility audit']),
        rolling_grid=dict(T=[.3,.6,.8,1.],top_p=[.2,.4,.6,.9],lookback=[30,60,90]),
        reported_rolling_return=.339, reported_rolling_price_spearman=.856,
        local_full_report_reproduction=False)
    write(OUT/'data-manifest.json',source)
    write(OUT/'protocol.json',protocol)
    progress(stage='prepared',rows=len(bars),source_pdf_pages=22)


def load_predictor(device):
    import torch
    sys.path.insert(0,str(BASE/'upstream'))
    from model import Kronos, KronosTokenizer, KronosPredictor
    if device == 'cuda' and not torch.cuda.is_available():
        raise RuntimeError('CUDA requested but unavailable; no silent CPU fallback')
    torch.set_num_threads(8)
    torch.backends.cuda.matmul.allow_tf32=False
    torch.backends.cudnn.allow_tf32=False
    tokenizer=KronosTokenizer.from_pretrained(str(BASE/'models/Kronos-Tokenizer-base'), local_files_only=True)
    model=Kronos.from_pretrained(str(BASE/'models/Kronos-base'), local_files_only=True)
    model.eval();tokenizer.eval()
    predictor=KronosPredictor(model,tokenizer,device=device,max_context=512)
    return predictor


def input_frame(bars, i, lookback):
    if i-lookback+1 < 0 or i+5 >= len(bars):
        raise ValueError('Insufficient history/target calendar')
    frame=bars.iloc[i-lookback+1:i+1].copy()
    # Exact official fallback for a five-feature (OHLCV) input.
    frame=frame[['open','high','low','close','volume']]
    return frame


def predict_dates(predictor,bars,indices,config,key):
    import torch
    path=OUT/'predictions'/f'{key}.csv'
    existing=pd.read_csv(path) if path.exists() else pd.DataFrame()
    done=set(existing.signal_date) if len(existing) else set()
    pending=[i for i in indices if bars.date.iloc[i] not in done]
    rows=existing.to_dict('records')
    for offset in range(0,len(pending),4):
        block=pending[offset:offset+4]
        seed=20251011+int(hashlib.sha256((key+bars.date.iloc[block[0]]).encode()).hexdigest()[:6],16)
        torch.manual_seed(seed)
        if torch.cuda.is_available():torch.cuda.manual_seed_all(seed)
        forecasts=predictor.predict_batch(
            [input_frame(bars,i,config['lookback']) for i in block],
            [pd.to_datetime(bars.date.iloc[i-config['lookback']+1:i+1]).reset_index(drop=True) for i in block],
            [pd.to_datetime(bars.date.iloc[i+1:i+6]).reset_index(drop=True) for i in block],
            pred_len=5,T=config['T'],top_p=config['top_p'],sample_count=10,verbose=False)
        for i,forecast in zip(block,forecasts):
            values=forecast[FEATURES].to_numpy()
            if not np.isfinite(values).all() or (forecast.close<=0).any():
                raise ValueError('Invalid model output')
            for h in range(1,6):
                rows.append(dict(signal_date=bars.date.iloc[i],input_end=bars.date.iloc[i],
                    target_date=bars.date.iloc[i+h],horizon=h,predicted_close=float(forecast.close.iloc[h-1]),
                    **{'predicted_'+field:float(forecast[field].iloc[h-1]) for field in ['open','high','low','volume','amount']},
                    seed=seed,**config))
        path.parent.mkdir(parents=True,exist_ok=True)
        temp=path.with_suffix('.csv.tmp');pd.DataFrame(rows).to_csv(temp,index=False);temp.replace(path)
        progress(stage='inference',variant=key,completed=len(done)+min(offset+4,len(pending)),total=len(indices))
    return pd.DataFrame(rows)


def summarize(bars,predictions,label,key):
    predictions=predictions[(predictions.signal_date>='2024-12-31')&(predictions.signal_date<='2025-09-30')]
    accounts=[]
    for bps in [0,5]:
        account=backtest(bars,predictions,cost_bps=bps)
        directory=OUT/'accounts'/key/f'cost{bps}'
        for name in ['daily','fills','trades']:
            directory.mkdir(parents=True,exist_ok=True)
            pd.DataFrame(account[name]).to_csv(directory/(name+'.csv'),index=False)
        write(directory/'summary.json',account['summary'])
        accounts.append(account)
    actual=bars.set_index('date').close
    points=predictions[predictions.horizon==5].copy()
    points['actual_close']=points.target_date.map(actual)
    points['anchor_close']=points.signal_date.map(actual)
    return dict(id=key,label=label,metrics=prediction_metrics(bars,predictions[(predictions.signal_date>='2025-01-01')&(predictions.target_date<='2025-09-30')]),
                predictions=json.loads(points.to_json(orient='records')),accounts=accounts)


def run(device,rolling):
    start=time.monotonic()
    bars=validate_bars(pd.read_csv(OUT/'bars.csv'))
    manifest=json.loads((OUT/'data-manifest.json').read_text(encoding='utf-8'))
    if digest(OUT/'bars.csv') != manifest['bars_sha256']:raise ValueError('Snapshot hash mismatch')
    predictor=load_predictor(device)
    import torch
    identities={name:dict(json.loads((BASE/'models'/name/'identity.json').read_text()),
                         weights_sha256=digest(BASE/'models'/name/'model.safetensors')) for name in ['Kronos-base','Kronos-Tokenizer-base']}
    environment=dict(torch=torch.__version__,cuda=torch.version.cuda,device=device,
        gpu=torch.cuda.get_device_name(0) if device=='cuda' else None,
        gpu_memory_bytes=torch.cuda.get_device_properties(0).total_memory if device=='cuda' else None,
        precision='FP32; TF32 disabled',parameters=sum(p.numel() for p in predictor.model.parameters()),
        weights=identities,upstream=json.loads((BASE/'upstream-identity.json').read_text()),
        source_code_sha256=digest(Path(__file__)),ledger_code_sha256=digest(ROOT/'backend/quantradar2/kronos_research.py'))
    write(OUT/'environment.json',environment)
    cache_identity=dict(bars=manifest['bars_sha256'],weights=identities,source=environment['source_code_sha256'],
                        ledger=environment['ledger_code_sha256'],device=device,torch=torch.__version__)
    identity_path=OUT/'inference-identity.json'
    if identity_path.exists() and json.loads(identity_path.read_text(encoding='utf-8')) != cache_identity:
        raise ValueError('Inference cache identity differs; preserve/archive old output before a new run')
    write(identity_path,cache_identity)
    targets=[i for i,d in enumerate(bars.date) if '2024-12-31'<=d<='2025-09-30']
    baseline=predict_dates(predictor,bars,targets,dict(lookback=400,T=.6,top_p=.9),'base')
    variants=[summarize(bars,baseline,'原始 Kronos-base · 研报基础参数','base')]
    protocol=json.loads((OUT/'protocol.json').read_text(encoding='utf-8'))
    result=dict(status='baseline_complete',full_reproduction=False,protocol=protocol,data=manifest,environment=environment,
                variants=variants,rolling_selection=[],finetune=protocol['finetune'])
    write(OUT/'result.json',result)
    if rolling:
        grid=list(itertools.product([.3,.6,.8,1.],[.2,.4,.6,.9],[30,60,90]))
        selections=[];monthly=[]
        for month in pd.period_range('2025-01','2025-09',freq='M'):
            valid=mature_validation_dates(bars,str(month));scores=[]
            for T,p,lookback in grid:
                config=dict(T=T,top_p=p,lookback=lookback)
                key=f'grid-t{T}-p{p}-w{lookback}'
                preds=predict_dates(predictor,bars,valid,config,key)
                sample=preds[(preds.horizon==5)&preds.signal_date.isin(bars.iloc[valid].date)].copy()
                truth=sample.target_date.map(bars.set_index('date').close)
                score=sample.predicted_close.corr(truth,method='spearman')
                scores.append(dict(key=key,config=config,score=float(score) if np.isfinite(score) else None,observations=len(sample)))
            ranked=sorted([s for s in scores if s['score'] is not None],key=lambda s:(-s['score'],s['key']))
            if not ranked:raise ValueError('No finite validation score')
            winner=ranked[0]
            test=[i for i,d in enumerate(bars.date) if d.startswith(str(month))]
            # December 31 signal establishes January 2 opening exposure, selected on Dec31 close.
            if str(month)=='2025-01':
                test=[bars.index[bars.date=='2024-12-31'][0]]+test
            chosen=predict_dates(predictor,bars,test,winner['config'],f'rolling-{month}')
            monthly.append(chosen)
            selections.append(dict(month=str(month),cutoff=str(month.start_time.date()),
                validation_max_target=bars.date.iloc[max(valid)+5],winner=winner,grid=scores))
            result['rolling_selection']=selections
            write(OUT/'rolling-selection.json',selections)
        combined=pd.concat(monthly,ignore_index=True)
        combined.to_csv(OUT/'predictions/rolling-base.csv',index=False)
        variants.append(summarize(bars,combined,'原始模型 + 月度搜参（未微调，独立消融）','rolling-base'))
        result.update(status='available_with_finetune_data_gap',variants=variants,rolling_selection=selections)
    result['elapsed_seconds']=time.monotonic()-start
    result['environment']['peak_gpu_memory_bytes']=torch.cuda.max_memory_allocated() if device=='cuda' else None
    write(OUT/'result.json',result)
    progress(stage='complete',variants=len(variants),full_reproduction=False,finetune_status=protocol['finetune']['status'])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['prepare','run'])
    parser.add_argument('--device',choices=['cuda','cpu'],default='cuda')
    parser.add_argument('--rolling',action='store_true')
    args=parser.parse_args()
    try:
        prepare() if args.action=='prepare' else run(args.device,args.rolling)
    except Exception as error:
        progress(stage='failed',error=str(error));raise


if __name__=='__main__':main()
