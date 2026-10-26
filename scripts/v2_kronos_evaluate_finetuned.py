"""Evaluate selected, genuinely finetuned weights; preserve pretrained controls."""
import itertools,json,sys,time
from pathlib import Path
import numpy as np
import pandas as pd
import v2_kronos_reproduce as engine

ROOT=engine.ROOT;BASE=engine.BASE
OUT=BASE/'reproduction/finetuned'
TRAIN=BASE/'finetune-v2'


def main():
    import torch
    sys.path.insert(0,str(BASE/'upstream'))
    from model import Kronos,KronosTokenizer,KronosPredictor
    config=json.loads((TRAIN/'config.json').read_text(encoding='utf-8'))
    evidence=json.loads((TRAIN/'evidence.json').read_text(encoding='utf-8'))
    if evidence['hardware_smoke']:raise ValueError('Hardware smoke is not finetuning')
    identities={}
    for component in ['tokenizer','predictor']:
        complete=json.loads((TRAIN/(component+'-complete.json')).read_text(encoding='utf-8'))
        epochs=[r for r in evidence['epochs'] if r['component']==component]
        if len(epochs)!=10 or sorted(r['epoch'] for r in epochs)!=list(range(1,11)) or any(r['steps']!=2000 for r in epochs):
            raise ValueError('Incomplete report training schedule')
        weights=TRAIN/component/'best/model.safetensors'
        if engine.digest(weights)!=complete['weights_sha256']:raise ValueError('Selected weights hash mismatch')
        original=BASE/'models'/('Kronos-base' if component=='predictor' else 'Kronos-Tokenizer-base')/'model.safetensors'
        if engine.digest(weights)==engine.digest(original):raise ValueError('Weights were not updated')
        selection=json.loads((TRAIN/(component+'-selection.json')).read_text(encoding='utf-8'))
        if selection['validation_loss']!=min(r['validation_loss'] for r in epochs):raise ValueError('Wrong validation winner')
        identities[component]=dict(**complete,selection=selection)
    OUT.mkdir(parents=True,exist_ok=True);engine.OUT=OUT
    bars_source=BASE/'reproduction/bars.csv'
    bars=engine.validate_bars(pd.read_csv(bars_source))
    manifest=json.loads((BASE/'reproduction/data-manifest.json').read_text(encoding='utf-8'))
    if engine.digest(bars_source)!=manifest['bars_sha256']:raise ValueError('Index snapshot changed')
    identity=dict(weights=identities,training_config_sha256=engine.digest(TRAIN/'config.json'),
        panel_sha256=config['panel_sha256'],bars_sha256=manifest['bars_sha256'],
        source_sha256=engine.digest(Path(__file__)),helper_sha256=engine.digest(ROOT/'scripts/v2_kronos_reproduce.py'),
        ledger_sha256=engine.digest(ROOT/'backend/quantradar2/kronos_research.py'),torch=torch.__version__)
    if (OUT/'inference-identity.json').exists() and json.loads((OUT/'inference-identity.json').read_text(encoding='utf-8'))!=identity:
        raise ValueError('Existing inference identity differs')
    engine.write(OUT/'inference-identity.json',identity)
    for name,source in [('bars.csv',bars_source),('data-manifest.json',BASE/'reproduction/data-manifest.json')]:
        (OUT/name).write_bytes(source.read_bytes())
    torch.set_num_threads(8);torch.backends.cuda.matmul.allow_tf32=False;torch.backends.cudnn.allow_tf32=False
    tokenizer=KronosTokenizer.from_pretrained(str(TRAIN/'tokenizer/best'),local_files_only=True).eval()
    model=Kronos.from_pretrained(str(TRAIN/'predictor/best'),local_files_only=True).eval()
    predictor=KronosPredictor(model,tokenizer,device='cuda',max_context=512)
    protocol=json.loads((BASE/'reproduction/protocol.json').read_text(encoding='utf-8'))
    protocol['finetune'].update(status='completed',missing=[],selection=identities,configuration=config)
    protocol['local_full_report_reproduction']=False
    protocol['assumptions']+=['Historical stock pool: train union known by2022 cutoff; validation union overlapping2023-2024. Original snapshot unspecified.',
        'Stock front adjustment uses each split end as fixed reference; raw bad-OHLC/zero-volume records break training windows.',
        'BF16 autocast training with FP32 master parameters/optimizer; FP32 inference. Original training precision unspecified.',
        'Fixed finetuned inference uses250 history; monthly rolling inference searches30/60/90. Exact original weights/universe/seed unavailable.',
        'Monthly settings apply by signal calendar month, with initial Dec31 bootstrap. A prior-month final signal keeps prior settings at next open; original boundary convention unspecified.']
    engine.write(OUT/'protocol.json',protocol)
    environment=dict(torch=torch.__version__,cuda=torch.version.cuda,device='cuda',gpu=torch.cuda.get_device_name(0),
        precision='FP32 inference; BF16 training; TF32 disabled',parameters=sum(p.numel() for p in model.parameters()),
        weights=identities,training=config,inference_identity=identity)
    engine.write(OUT/'environment.json',environment)
    start=time.monotonic()
    targets=[i for i,d in enumerate(bars.date) if '2024-12-31'<=d<='2025-09-30']
    fixed=engine.predict_dates(predictor,bars,targets,dict(lookback=250,T=.6,top_p=.9),'finetuned-fixed')
    result=dict(status='finetuned_fixed_complete',full_reproduction=False,full_pipeline_executed=False,
        protocol=protocol,data=manifest,environment=environment,finetune=protocol['finetune'],
        variants=[engine.summarize(bars,fixed,'成分股完整微调 · 固定参数','finetuned-fixed')],rolling_selection=[])
    engine.write(OUT/'result.json',result)
    monthly=[];selections=[]
    for month in pd.period_range('2025-01','2025-09',freq='M'):
        valid=engine.mature_validation_dates(bars,str(month));scores=[]
        for T,p,lookback in itertools.product([.3,.6,.8,1.],[.2,.4,.6,.9],[30,60,90]):
            setting=dict(T=T,top_p=p,lookback=lookback);key=f'grid-t{T}-p{p}-w{lookback}'
            preds=engine.predict_dates(predictor,bars,valid,setting,key)
            sample=preds[(preds.horizon==5)&preds.signal_date.isin(bars.iloc[valid].date)]
            score=sample.predicted_close.corr(sample.target_date.map(bars.set_index('date').close),method='spearman')
            scores.append(dict(key=key,config=setting,score=float(score) if np.isfinite(score) else None,observations=len(sample)))
        winner=sorted([s for s in scores if s['score'] is not None],key=lambda s:(-s['score'],s['key']))[0]
        test=[i for i,d in enumerate(bars.date) if d.startswith(str(month))]
        if str(month)=='2025-01':test=[bars.index[bars.date=='2024-12-31'][0]]+test
        monthly.append(engine.predict_dates(predictor,bars,test,winner['config'],f'rolling-{month}'))
        selections.append(dict(month=str(month),cutoff=str(month.start_time.date()),validation_max_target=bars.date.iloc[max(valid)+5],winner=winner,grid=scores))
        engine.write(OUT/'rolling-selection.json',selections)
    combined=pd.concat(monthly,ignore_index=True);combined.to_csv(OUT/'predictions/finetuned-rolling.csv',index=False)
    result['variants'].append(engine.summarize(bars,combined,'成分股完整微调 + 月度验证选参','finetuned-rolling'))
    # A new directory forces genuine repeated inference rather than cache reuse.
    engine.OUT=OUT/'repeat'/str(time.time_ns())
    repeated=engine.predict_dates(predictor,bars,targets[:4],dict(lookback=250,T=.6,top_p=.9),'finetuned-fixed')
    engine.OUT=OUT
    columns=['predicted_'+field for field in engine.FEATURES]
    expected=fixed[fixed.signal_date.isin(bars.iloc[targets[:4]].date)].sort_values(['signal_date','horizon'])
    actual=repeated.sort_values(['signal_date','horizon'])
    difference=np.abs(expected[columns].to_numpy()-actual[columns].to_numpy())
    repeatability=dict(passed=bool(np.allclose(expected[columns],actual[columns],rtol=1e-12,atol=1e-8)),
        signal_dates=4,forecast_rows=20,max_abs_close_difference=float(abs(expected.predicted_close.to_numpy()-actual.predicted_close.to_numpy()).max()),
        max_relative_difference=float((difference/np.maximum(1.,abs(expected[columns].to_numpy()))).max()),weights=identities)
    engine.write(OUT/'repeatability-check.json',repeatability)
    result.update(status='finetuned_pipeline_complete',full_pipeline_executed=True,rolling_selection=selections,elapsed_seconds=time.monotonic()-start)
    engine.write(OUT/'result.json',result);engine.progress(stage='complete',full_pipeline_executed=True,full_reproduction=False)
    print('FINETUNED_EVALUATION_COMPLETE',flush=True)


if __name__=='__main__':main()
