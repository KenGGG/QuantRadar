"""独立核对修正版本分数、诊断、身份和账本；通过后才发布。"""
import itertools,json,sys,zipfile
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.stats import spearmanr
import v2_kronos_audit as legacy_audit
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.kronos_research import digest
from quantradar2.kronos_canonical import write_json,legacy_pair_audit,sample_identity
BASE=ROOT/'var/kronos';OUT=BASE/'reproduction-v3'


def read(path):return json.loads(path.read_text(encoding='utf-8'))
def rho(a,b):
    if len(set(a))<2 or len(set(b))<2:return None
    return float(spearmanr(a,b).statistic)
def near(actual,expected,tolerance=1e-9):
    if expected is None:assert actual is None
    else:assert abs(actual-expected)<tolerance,(actual,expected)


def main():
    identity=read(OUT/'inference-identity.json');protocol=read(OUT/'protocol.json');jobs=read(OUT/'runs.json')
    upstream=read(BASE/'source-verification.json');archive=BASE/'upstream-pinned.zip'
    assert digest(archive)==upstream['archive_sha256']
    upstream_files=0
    with zipfile.ZipFile(archive) as source:
        prefix=source.namelist()[0]
        for name in source.namelist():
            relative=name[len(prefix):]
            if relative and not name.endswith('/'):
                target=(BASE/'upstream'/relative).resolve();assert target.is_relative_to((BASE/'upstream').resolve())
                assert target.read_bytes()==source.read(name);upstream_files+=1
    assert identity['runtime']['inference_code_sha256']==digest(ROOT/'backend/quantradar2/kronos_canonical.py')
    assert identity['runner_sha256']==digest(ROOT/'scripts/v2_kronos_reproduce_v3.py')
    assert identity['helper_sha256']==digest(ROOT/'scripts/v2_kronos_reproduce.py')
    assert identity['ledger_sha256']==digest(ROOT/'backend/quantradar2/kronos_research.py')
    assert read(BASE/'finetune-v2/config.json')['source_sha256']==digest(ROOT/'scripts/v2_kronos_train_full.py')
    assert identity['bars_sha256']==digest(OUT/'bars.csv')
    seeds=protocol['random_protocol']['stability_seeds'];primary=protocol['random_protocol']['primary_seed']
    assert seeds==[20251011,20251012,20251013,20251014,20251015] and primary==seeds[0]
    assert {(j['model'],j['seed']) for j in jobs}=={('base',primary)}|{('trained',s) for s in seeds}
    scores=ledgers=metrics_checked=identities_checked=0;results={};pairs={}
    for job in jobs:
        root=OUT/job['directory'];result=read(root/'result.json');results[(job['model'],job['seed'])]=result
        bars=pd.read_csv(root/'bars.csv');assert digest(root/'bars.csv')==identity['bars_sha256'];close=bars.set_index('date').close
        legacy_audit.OUT=root;legacy_audit.main();ledgers+=len(result['variants'])*2
        for group in result['selection_groups']:
            months=read(root/group['file']);assert len(months)==9
            for month in months:
                assert len(month['grid'])==group['candidates'];assert month['validation_max_target']<month['cutoff']
                for candidate in month['grid']:
                    frame=pd.read_csv(root/'predictions'/(candidate['key']+'.csv'),float_precision='round_trip')
                    block=frame[(frame.horizon==5)&frame.signal_date.str.startswith(str(pd.Period(month['month'])-1))&(frame.target_date<month['cutoff'])]
                    truth=block.target_date.map(close).to_numpy();anchor=block.signal_date.map(close).to_numpy();prediction=block.predicted_close.to_numpy();pr=prediction/anchor-1;ar=truth/anchor-1
                    near(candidate['score'],rho(prediction,truth));near(candidate['return_spearman'],rho(pr,ar));near(candidate['predicted_return_mean'],float(pr.mean()));near(candidate['actual_return_mean'],float(ar.mean()));near(candidate['bias'],float((pr-ar).mean()));near(candidate['naive_price_spearman'],rho(anchor,truth))
                    assert candidate['observations']==len(block) and candidate['trigger_count']==int(sum(pr>.005))
                    near(candidate['trigger_rate'],float(np.mean(pr>.005)))
                    assert candidate['diagnostics_used_for_selection'] is False
                    scores+=1
                winner=sorted([c for c in month['grid'] if c['score'] is not None],key=lambda c:(-c['score'],c['key']))[0];assert winner==month['winner']
                chosen=pd.read_csv(root/'predictions'/(group['prefix']+'-'+month['month']+'.csv'),float_precision='round_trip')
                for field in ['T','top_p','lookback']:assert np.allclose(chosen[field],winner['config'][field])
                account=next(v for v in result['variants'] if v['id']==group['variant'])['accounts'][0]
                part=[d for d in account['daily'] if d['date'].startswith(month['month'])]
                prior=[d for d in account['daily'] if d['date']<month['month']+'-01']
                nav=prior[-1]['nav'] if prior else 1.;benchmark=prior[-1]['benchmark'] if prior else 1.
                outcome=month['test_outcome'];near(outcome['total_return'],part[-1]['nav']/nav-1);near(outcome['benchmark_return'],part[-1]['benchmark']/benchmark-1)
                assert outcome['held_sessions']==sum(d['position_held'] for d in part) and outcome['sessions']==len(part)
                near(outcome['exposure'],outcome['held_sessions']/len(part))
        for variant in result['variants']:
            frame=pd.read_csv(root/'predictions'/(variant['id']+'.csv'),float_precision='round_trip',dtype={'seed':'int64'});assert len(frame)==920
            day_indices={d:i for i,d in enumerate(bars.date)}
            for day,block in frame.groupby('signal_date'):
                first=block.iloc[0];config=dict(lookback=first['lookback'],T=first['T'],top_p=first['top_p'],sample_count=10)
                _,sample_id,seed=sample_identity(bars,day_indices[day],config,result['environment']['weights'],job['seed'])
                assert set(block.sample_id)=={sample_id} and set(block.seed)=={seed};assert block.generated_at.str.startswith('2025').sum()==0
                identities_checked+=1
            eligible=frame[(frame.signal_date>='2025-01-01')&(frame.target_date<='2025-09-30')]
            for metric in variant['metrics']:
                block=eligible[eligible.horizon==metric['horizon']];truth=block.target_date.map(close).to_numpy();anchor=block.signal_date.map(close).to_numpy();prediction=block.predicted_close.to_numpy();pr=prediction/anchor-1;ar=truth/anchor-1
                assert len(block)==metric['observations'];near(metric['price_spearman'],rho(prediction,truth));near(metric['return_spearman'],rho(pr,ar));near(metric['price_mae'],float(abs(prediction-truth).mean()));near(metric['return_mae'],float(abs(pr-ar).mean()));near(metric['direction_accuracy'],float(((pr>0)==(ar>0)).mean()));metrics_checked+=1
        pair=legacy_pair_audit(root,bars);assert pair['pairs']>0 and pair['same_seed']==pair['pairs'] and pair['signal_flips']==0 and pair['mean_absolute_return_difference']==0;pairs[job['model']+'-'+str(job['seed'])]={k:v for k,v in pair.items() if k!='details'}
        if job['seed']==primary:
            check=read(root/'invariance-check.json');assert check['passed'] and check['full_signal_dates']==184 and check['real_neural_samples']==184
        if job['model']=='trained':
            assert result['environment']['weights']['model_sha256']==read(BASE/'finetune-v2/predictor-complete.json')['weights_sha256']
            assert result['environment']['weights']['tokenizer_sha256']==read(BASE/'finetune-v2/tokenizer-complete.json')['weights_sha256']
        else:
            original=read(BASE/'reproduction/environment.json')['weights']
            assert result['environment']['weights']['model_sha256']==original['Kronos-base']['weights_sha256']
            assert result['environment']['weights']['tokenizer_sha256']==original['Kronos-Tokenizer-base']['weights_sha256']
    naive=read(OUT/'naive-baseline.json');assert naive['return_spearman'] is None and naive['trigger_count']==0
    frame=pd.read_csv(OUT/'naive-predictions.csv');bars=pd.read_csv(OUT/'bars.csv');close=bars.set_index('date').close
    for metric in naive['metrics']:
        block=frame[(frame.horizon==metric['horizon'])&(frame.signal_date>='2025-01-01')&(frame.target_date<='2025-09-30')]
        near(metric['price_spearman'],rho(block.signal_date.map(close),block.target_date.map(close)))
    seed_rows=[];disagreements={};winner_stability=[]
    for seed in seeds:
        result=results[('trained',seed)]
        for variant in result['variants'][:2]:
            for account in variant['accounts']:seed_rows.append(dict(seed=seed,variant=variant['id'],**account['summary']))
    for variant in ['finetuned-fixed','finetuned-rolling']:
        signals=[]
        for seed in seeds:
            frame=pd.read_csv(OUT/'models/trained'/('seed-'+str(seed))/'predictions'/(variant+'.csv'));frame=frame[frame.horizon==5].sort_values('signal_date')
            signals.append(frame.predicted_close.to_numpy()/frame.signal_date.map(close).to_numpy()-1>.005)
        matrix=np.array(signals)
        disagreements[variant]=dict(dates=matrix.shape[1],any_seed_disagreement=int(np.sum(np.any(matrix!=matrix[0],axis=0))),mean_pairwise_flip_rate=float(np.mean([np.mean(matrix[a]!=matrix[b]) for a,b in itertools.combinations(range(5),2)])))
    for i in range(9):
        choices=[results[('trained',s)]['rolling_selection'][i]['winner']['key'] for s in seeds]
        winner_stability.append(dict(month=results[('trained',primary)]['rolling_selection'][i]['month'],winners=dict(zip(map(str,seeds),choices)),distinct_winners=len(set(choices))))
    aggregates=[]
    for variant,cost in itertools.product(['finetuned-fixed','finetuned-rolling'],[0,5]):
        values=[r['total_return'] for r in seed_rows if r['variant']==variant and r['cost_bps_each_side']==cost]
        aggregates.append(dict(variant=variant,cost_bps=cost,median=float(np.median(values)),minimum=min(values),maximum=max(values),mean=float(np.mean(values)),sample_std=float(np.std(values,ddof=1))))
    stability=dict(seeds=seeds,primary_seed=primary,selection_by_test_return=False,posthoc_diagnostic=True,rows=seed_rows,aggregates=aggregates,signal_disagreement=disagreements,winner_stability=winner_stability)
    write_json(OUT/'seed-stability.json',stability)
    audit=dict(passed=True,upstream_commit=upstream['commit'],upstream_files_verified=upstream_files,checked_monthly_candidates=scores,reconciled_accounts=ledgers,metrics_horizons_checked=metrics_checked,sample_identities_checked=identities_checked,cross_entry_pairs=pairs,
        exact_cost_and_cash_reconstruction=True,cutoff_and_target_alignment=True,full_interval_invariance=True,future_perturbation=True,primary_seed=primary,seed_count=5,training_weights_unchanged=True,selection_metric_unchanged=True,full_report_reproduction=False)
    write_json(OUT/'independent-audit.json',audit)
    trained=results[('trained',primary)];base=results[('base',primary)]
    periods=[]
    for variant in trained['variants']+base['variants']:
        for account in variant['accounts']:
            for start,end in [('2025-01-01','2025-06-30'),('2025-07-01','2025-09-30')]:
                part=[d for d in account['daily'] if start<=d['date']<=end];prior=[d for d in account['daily'] if d['date']<start];nav=prior[-1]['nav'] if prior else 1.;benchmark=prior[-1]['benchmark'] if prior else 1.
                periods.append(dict(variant=variant['id'],cost_bps=account['summary']['cost_bps_each_side'],start=start,end=end,strategy_return=part[-1]['nav']/nav-1,benchmark_return=part[-1]['benchmark']/benchmark-1,exposure=float(np.mean([d['position_held'] for d in part]))))
    write_json(OUT/'period-diagnostics.json',periods)
    published=dict(status='canonical_repair_audited',revision='canonical-v3',full_pipeline_executed=True,full_reproduction=False,protocol=protocol,data=trained['data'],environment=trained['environment'],
        variants=[trained['variants'][1],trained['variants'][0]]+base['variants']+trained['variants'][2:],rolling_selection=trained['rolling_selection'],
        base_rolling_selection=base['rolling_selection'],base_environment=base['environment'],period_diagnostics=periods,
        diagnostic_rolling250=read(OUT/'models/trained'/('seed-'+str(primary))/'rolling250-selection.json'),audit=audit,seed_stability=stability,
        inference_repair=dict(confirmed_bug='Legacy RNG was derived from task name and first batch date',policy='canonical-sample-v3',primary_seed=primary,legacy=read(OUT/'legacy-pair-audit.json'),
            invariance=read(OUT/'models/trained'/('seed-'+str(primary))/'invariance-check.json'),report_grid_unchanged=True,not_a_promise_of_33_9=True),naive_baseline=naive)
    # 浏览器Number不能精确表示63位seed，发布视图使用字符串；CSV保持int64。
    for variant in published['variants']:
        for point in variant['predictions']:point['seed']=str(point['seed'])
    write_json(OUT/'published-result.json',published)
    write_json(OUT/'progress.json',dict(stage='complete',revision='canonical-v3',audit_passed=True))
    print(json.dumps(audit));print('PUBLISHED AUDITED CANONICAL RESULT',flush=True)


if __name__=='__main__':main()
