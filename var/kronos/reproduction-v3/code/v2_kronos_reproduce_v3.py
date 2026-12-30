"""修正随机身份后重跑；保留旧权重、旧预测与原研报主协议。"""
import os
os.environ.setdefault('CUBLAS_WORKSPACE_CONFIG',':4096:8')
import argparse,itertools,json,sys,time,warnings
from pathlib import Path
import numpy as np
import pandas as pd
import v2_kronos_reproduce as engine
from quantradar2.kronos_canonical import PredictionStore,legacy_pair_audit,write_json,POLICY,PREDICTED

ROOT=engine.ROOT;BASE=engine.BASE;OUT=BASE/'reproduction-v3';SEEDS=[20251011,20251012,20251013,20251014,20251015]
GRID=list(itertools.product([.3,.6,.8,1.],[.2,.4,.6,.9],[30,60,90]))


def read(path):return json.loads(path.read_text(encoding='utf-8'))
def corr(a,b):
    if len(a)<2 or pd.Series(a).nunique()<2 or pd.Series(b).nunique()<2:return None
    value=pd.Series(np.asarray(a)).corr(pd.Series(np.asarray(b)),method='spearman')
    return float(value) if np.isfinite(value) else None


def progress(**value):
    write_json(OUT/'progress.json',dict(updated_at=pd.Timestamp.now(tz='UTC').isoformat(),**value));print(json.dumps(value,ensure_ascii=False),flush=True)


def selection_diagnostics(bars,preds,valid):
    sample=preds[(preds.horizon==5)&preds.signal_date.isin(bars.iloc[valid].date)]
    close=bars.set_index('date').close;truth=sample.target_date.map(close);anchor=sample.signal_date.map(close)
    pr=sample.predicted_close.to_numpy()/anchor.to_numpy()-1;ar=truth.to_numpy()/anchor.to_numpy()-1
    return dict(score=corr(sample.predicted_close,truth),observations=len(sample),return_spearman=corr(pr,ar),
        predicted_return_mean=float(np.mean(pr)),actual_return_mean=float(np.mean(ar)),bias=float(np.mean(pr-ar)),
        trigger_count=int(np.sum(pr>.005)),trigger_rate=float(np.mean(pr>.005)),naive_price_spearman=corr(anchor,truth),
        diagnostics_used_for_selection=False)


def monthly_outcome(account,month):
    daily=account['daily'];part=[d for d in daily if d['date'].startswith(month)];prior=[d for d in daily if d['date']<month+'-01']
    initial=prior[-1]['nav'] if prior else 1.;benchmark=prior[-1]['benchmark'] if prior else 1.
    return dict(total_return=part[-1]['nav']/initial-1,benchmark_return=part[-1]['benchmark']/benchmark-1,
        held_sessions=sum(d['position_held'] for d in part),sessions=len(part),exposure=sum(d['position_held'] for d in part)/len(part))


def rolling(store,bars,grid,prefix,variant_id,label):
    selections=[];monthly=[]
    for month in pd.period_range('2025-01','2025-09',freq='M'):
        valid=engine.mature_validation_dates(bars,str(month));scores=[]
        for T,p,lookback in grid:
            config=dict(T=T,top_p=p,lookback=lookback);key=f'grid-t{T}-p{p}-w{lookback}'
            preds=store.predict_dates(valid,config,key)
            scores.append(dict(key=key,config=config,**selection_diagnostics(bars,preds,valid)))
        ranked=sorted([s for s in scores if s['score'] is not None],key=lambda s:(-s['score'],s['key']))
        if not ranked:raise ValueError('No finite validation price score; no undisclosed fallback')
        winner=ranked[0];test=[i for i,d in enumerate(bars.date) if d.startswith(str(month))]
        if str(month)=='2025-01':test=[bars.index[bars.date=='2024-12-31'][0]]+test
        chosen=store.predict_dates(test,winner['config'],prefix+'-'+str(month));monthly.append(chosen)
        selections.append(dict(month=str(month),cutoff=str(month.start_time.date()),validation_max_target=bars.date.iloc[max(valid)+5],winner=winner,grid=scores,
            selection_metric='day5_price_spearman',no_return_based_fallback=True))
        write_json(store.output/(('rolling-selection' if prefix=='rolling' else prefix+'-selection')+'.json'),selections)
        progress(stage='rolling',model=CURRENT['model'],experiment_seed=store.seed,group=prefix,completed_month=str(month),completed_months=len(selections),total_months=9)
    combined=pd.concat(monthly,ignore_index=True);PredictionStore._save(store.output/'predictions'/(variant_id+'.csv'),combined.to_dict('records'))
    variant=engine.summarize(bars,combined,label,variant_id)
    for selected in selections:
        selected['test_outcome']=monthly_outcome(variant['accounts'][0],selected['month'])
    write_json(store.output/(('rolling-selection' if prefix=='rolling' else prefix+'-selection')+'.json'),selections)
    return variant,selections


def compare_frames(a,b):
    a=a.sort_values(['signal_date','horizon']).reset_index(drop=True);b=b.sort_values(['signal_date','horizon']).reset_index(drop=True)
    assert a.sample_id.tolist()==b.sample_id.tolist() and a.seed.tolist()==b.seed.tolist()
    error=float(np.max(np.abs(a[PREDICTED].to_numpy()-b[PREDICTED].to_numpy())))
    assert error==0.,error
    return dict(passed=True,rows=len(a),max_abs_difference=error)


def invariance(predictor,bars,weights,runtime,root,reference,config,seed,targets):
    directory=root/'verification';directory.mkdir(exist_ok=True)
    # 新缓存，真实重新推理整段；奇偶分段、反序和不同任务名均改变调用顺序。
    store=PredictionStore(predictor,bars,weights,seed,directory/'segmented',runtime)
    store.predict_dates(targets[1::2],config,'validation-entry')
    segmented=store.predict_dates(list(reversed(targets[::2])),config,'validation-entry')
    checks={'full_vs_segmented':compare_frames(reference,segmented)}
    calls=store.neural_calls;alias=store.predict_dates(targets,config,'rolling-entry')
    checks['different_entry']=compare_frames(reference,alias);assert store.neural_calls==calls
    # 新进程对象模拟断点恢复；复用内容寻址缓存，不依赖CSV完成顺序。
    restarted=PredictionStore(predictor,bars,weights,seed,directory/'segmented',runtime)
    resumed=restarted.predict_dates(list(reversed(targets)),config,'restart-entry')
    checks['resume_and_reorder']=compare_frames(reference,resumed);assert restarted.neural_calls==0
    checks['real_neural_samples']=store.neural_calls;assert store.neural_calls==len(targets)
    future_checks=[]
    for index in targets[::max(1,len(targets)//8)][:8]:
        mutated=bars.copy();mutated.loc[index+1:,['open','high','low','close','volume','amount']]*=7
        fresh=PredictionStore(predictor,mutated,weights,seed,directory/('future-'+str(index)),runtime)
        actual=pd.DataFrame(fresh.sample(index,config));expected=reference[reference.signal_date==bars.date.iloc[index]]
        future_checks.append(compare_frames(expected,actual))
    checks['future_price_perturbation']=future_checks
    write_json(root/'invariance-check.json',dict(passed=True,full_signal_dates=len(targets),**checks))
    return checks


CURRENT={}


def load_model(kind,torch):
    from model import Kronos,KronosTokenizer,KronosPredictor
    token=BASE/('finetune-v2/tokenizer/best' if kind=='trained' else 'models/Kronos-Tokenizer-base')
    modelpath=BASE/('finetune-v2/predictor/best' if kind=='trained' else 'models/Kronos-base')
    weights=dict(model_sha256=engine.digest(modelpath/'model.safetensors'),tokenizer_sha256=engine.digest(token/'model.safetensors'))
    if kind=='trained':
        assert weights['model_sha256']==read(BASE/'finetune-v2/predictor-complete.json')['weights_sha256']
        assert weights['tokenizer_sha256']==read(BASE/'finetune-v2/tokenizer-complete.json')['weights_sha256']
    model=Kronos.from_pretrained(str(modelpath),local_files_only=True).eval();tokenizer=KronosTokenizer.from_pretrained(str(token),local_files_only=True).eval()
    return KronosPredictor(model,tokenizer,device='cuda',max_context=512),weights


def run(kind,seed,predictor,weights,bars,manifest,runtime,protocol,extras):
    root=OUT/'models'/kind/('seed-'+str(seed));root.mkdir(parents=True,exist_ok=True);engine.OUT=root
    if (root/'complete.json').exists():return read(root/'result.json')
    for name in ['bars.csv','data-manifest.json']:(root/name).write_bytes((OUT/name).read_bytes())
    CURRENT.update(model=kind);progress(stage='fixed',model=kind,experiment_seed=seed)
    callback=lambda **p:progress(stage='inference',model=kind,experiment_seed=seed,**p)
    store=PredictionStore(predictor,bars,weights,seed,root,runtime,progress=callback)
    targets=[i for i,d in enumerate(bars.date) if '2024-12-31'<=d<='2025-09-30'];fixed_window=250 if kind=='trained' else 400
    fixed_id='finetuned-fixed' if kind=='trained' else 'base';roll_id='finetuned-rolling' if kind=='trained' else 'rolling-base'
    label='微调模型' if kind=='trained' else '原始模型'
    fixed=store.predict_dates(targets,dict(lookback=fixed_window,T=.6,top_p=.9),fixed_id)
    variants=[engine.summarize(bars,fixed,label+f' · 固定{fixed_window}日 · 修正随机身份',fixed_id)]
    rolled,selections=rolling(store,bars,GRID,'rolling',roll_id,label+' + 月度选参 · 修正随机身份');variants.append(rolled)
    groups=[dict(file='rolling-selection.json',candidates=48,variant=roll_id,prefix='rolling')]
    if extras:
        for window in [30,60,90,400]:
            key='finetuned-w'+str(window);preds=store.predict_dates(targets,dict(lookback=window,T=.6,top_p=.9),key)
            variants.append(engine.summarize(bars,preds,f'诊断 · 微调固定{window}日（非新增研报结论）',key))
        extra,extra_selection=rolling(store,bars,[(T,p,250) for T,p in itertools.product([.3,.6,.8,1.],[.2,.4,.6,.9])],
            'rolling250','finetuned-rolling250','诊断 · 固定250日仅月度选择T/p（非原研报网格）');variants.append(extra)
        groups.append(dict(file='rolling250-selection.json',candidates=16,variant=extra['id'],prefix='rolling250'))
    if seed==SEEDS[0]:
        progress(stage='invariance',model=kind,experiment_seed=seed)
        invariance(predictor,bars,weights,runtime,root,fixed,dict(lookback=fixed_window,T=.6,top_p=.9),seed,targets)
    pair=legacy_pair_audit(root,bars)
    assert pair['pairs']>0 and pair['same_seed']==pair['pairs'] and pair['signal_flips']==0 and pair['mean_absolute_return_difference']==0
    write_json(root/'cross-entry-pair-audit.json',dict(passed=True,**pair))
    result=dict(status='canonical_run_complete',full_pipeline_executed=True,full_reproduction=False,variants=variants,rolling_selection=selections,
        selection_groups=groups,protocol=protocol,data=manifest,environment=dict(weights=weights,experiment_seed=seed,**runtime),finetune=dict(status='completed' if kind=='trained' else 'pretrained_control'))
    write_json(root/'result.json',result);write_json(root/'complete.json',dict(weights=weights,experiment_seed=seed,neural_calls=store.neural_calls,cache_hits=store.cache_hits))
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--smoke',action='store_true');args=parser.parse_args()
    sys.path.insert(0,str(BASE/'upstream'))
    import torch
    torch.set_num_threads(8);torch.backends.cuda.matmul.allow_tf32=False;torch.backends.cudnn.allow_tf32=False;torch.use_deterministic_algorithms(True)
    if not torch.cuda.is_available():raise RuntimeError('CUDA unavailable')
    OUT.mkdir(parents=True,exist_ok=True)
    bars_path=BASE/'reproduction/bars.csv';manifest=read(BASE/'reproduction/data-manifest.json');assert engine.digest(bars_path)==manifest['bars_sha256']
    bars=engine.validate_bars(pd.read_csv(bars_path))
    runtime=dict(policy=POLICY,torch=torch.__version__,cuda=torch.version.cuda,gpu=torch.cuda.get_device_name(0),precision='FP32; TF32 disabled; deterministic algorithms',
        numpy=np.__version__,pandas=pd.__version__,inference_code_sha256=engine.digest(ROOT/'backend/quantradar2/kronos_canonical.py'))
    identity=dict(runtime=runtime,runner_sha256=engine.digest(Path(__file__)),helper_sha256=engine.digest(ROOT/'scripts/v2_kronos_reproduce.py'),ledger_sha256=engine.digest(ROOT/'backend/quantradar2/kronos_research.py'),bars_sha256=manifest['bars_sha256'],seeds=SEEDS)
    if (OUT/'inference-identity.json').exists() and read(OUT/'inference-identity.json')!=identity:raise ValueError('Preserved canonical experiment identity differs; do not mix caches')
    write_json(OUT/'inference-identity.json',identity)
    protocol=read(BASE/'reproduction/finetuned/protocol.json');protocol['revision']=POLICY
    protocol['random_protocol']=dict(primary_seed=SEEDS[0],stability_seeds=SEEDS,seed_selection='Predeclared sequential seeds; never select by test returns',per_sample=True,task_or_batch_in_identity=False,input_hash='Past input window only; future prices excluded',generated_at='Actual UTC execution/cache-creation time',as_of='Simulated signal close in Asia/Shanghai')
    protocol['diagnostics']=dict(fixed_windows=[30,60,90,250,400],rolling250_grid=16,selection_metric='day5_price_spearman',added_metrics_used_for_selection=False,posthoc=True,note='2025 already examined; these are bug-fix replay and exploratory diagnostics, not new untouched validation.')
    protocol['assumptions']=[a for a in protocol['assumptions'] if 'batch size 4' not in a]+['Canonical single-date calls:10 trajectories; identity includes model/tokenizer SHA,past input hash,signal date,future calendar,window,T,p,sample_count and experiment seed; job names and partition excluded.','Primary report48-grid and0.5% threshold unchanged; no fallback or bias calibration.','5 seeds are all reported; diagnostics never replace the predeclared primary seed.']
    write_json(OUT/'protocol.json',protocol)
    for name,path in [('bars.csv',bars_path),('data-manifest.json',BASE/'reproduction/data-manifest.json')]: (OUT/name).write_bytes(path.read_bytes())
    write_json(OUT/'legacy-pair-audit.json',dict(trained=legacy_pair_audit(BASE/'reproduction/finetuned',bars),base=legacy_pair_audit(BASE/'reproduction',bars)))
    if args.smoke:
        predictor,weights=load_model('trained',torch);targets=[i for i,d in enumerate(bars.date) if '2024-12-31'<=d<='2025-09-30'][:4]
        root=OUT/'smoke';store=PredictionStore(predictor,bars,weights,SEEDS[0],root,runtime)
        reference=store.predict_dates(targets,dict(lookback=250,T=.6,top_p=.9),'original-entry')
        checks=invariance(predictor,bars,weights,runtime,root,reference,dict(lookback=250,T=.6,top_p=.9),SEEDS[0],targets)
        print('SMOKE PASSED',json.dumps(checks),flush=True);return
    jobs=[]
    for kind in ['trained','base']:
        predictor,weights=load_model(kind,torch)
        seeds=SEEDS if kind=='trained' else SEEDS[:1]
        for seed in seeds:
            run(kind,seed,predictor,weights,bars,manifest,runtime,protocol,extras=kind=='trained' and seed==SEEDS[0])
            jobs.append(dict(model=kind,seed=seed,directory='models/'+kind+'/seed-'+str(seed)))
            write_json(OUT/'runs.json',jobs)
        del predictor;torch.cuda.empty_cache()
    # 朴素价格预测只作为预测质量对照；其零收益相关性记为null。
    targets=[i for i,d in enumerate(bars.date) if '2024-12-31'<=d<='2025-09-30']
    naive=pd.DataFrame([dict(signal_date=bars.date.iloc[i],target_date=bars.date.iloc[i+h],horizon=h,predicted_close=float(bars.close.iloc[i])) for i in targets for h in range(1,6)])
    naive.to_csv(OUT/'naive-predictions.csv',index=False)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore',RuntimeWarning)
        metrics=engine.prediction_metrics(bars,naive[(naive.signal_date>='2025-01-01')&(naive.target_date<='2025-09-30')])
    write_json(OUT/'naive-baseline.json',dict(method='Predicted future close equals current close',metrics=metrics,return_spearman=None,trigger_count=0))
    progress(stage='awaiting_independent_audit',completed_runs=len(jobs),total_runs=6)
    print('CANONICAL COMPUTATION COMPLETE; publication requires independent audit',flush=True)


if __name__=='__main__':main()
