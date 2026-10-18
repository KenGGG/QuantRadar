"""Independent frozen exit study; reuse only existing research settlement extensions."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'backend'),str(ROOT/'scripts')]
OUT=ROOT/'docs/research/hj-etf-02-exit-discovery'


def rules():
    return ([f'hold_{n}' for n in [5,10,20,40,60,120]]+
        [f'profit_{p}' for p in [.05,.10,.15,.20]]+[f'trail_{p}' for p in [.05,.08,.10]]+
        [f'ma_{n}' for n in [10,20,30]]+[f'nohigh_{n}' for n in [10,20]]+['stall_1.5'])


def write(path,obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2,default=str),encoding='utf-8')


def load_design():
    d=json.loads((OUT/'DESIGN.json').read_text(encoding='utf-8'))
    if (OUT/'FOLLOWUP_DESIGN.json').exists():
        d['cases']+=json.loads((OUT/'FOLLOWUP_DESIGN.json').read_text(encoding='utf-8'))['cases']
    return d


def freeze():
    from quantradar2.prepared import load_snapshot,save_snapshot
    from quantradar2.runtime import engine_identity
    if (OUT/'DESIGN.json').exists():raise RuntimeError('Frozen study exists')
    parent=ROOT/'docs/research/hj-etf-02'
    dataset,meta=load_snapshot(parent/'prepared')
    base=json.loads((parent/'DESIGN.json').read_text(encoding='utf-8'))
    source=(ROOT/'examples/v2/hj_etf_exit_discovery.py').read_bytes()
    cases=[{'key':r,'rule':r,'hard_stop':True} for r in rules()]
    cases+=[{'key':'hold20_no_stop','rule':'hold_20','hard_stop':False}]
    # Fixed sensitivity, not a search for the best parameter after results.
    cases+=[{'key':f'trail08_cost{m}','rule':'trail_0.08','hard_stop':True,'cost_multiplier':m} for m in [2,3]]
    cases+=[{'key':'trail08_delay1','rule':'trail_0.08','hard_stop':True,'extra_delay':1}]
    d={'entry_dates':base['entry_dates'],'sessions':base['sessions'],'actions':base['actions'],
       'source_sha256':hashlib.sha256(source).hexdigest(),'cases':cases,'engine':engine_identity(),
       'data_release_id':'EXIT-'+meta['sha256'][:16],'parent_dataset_sha256':meta['sha256'],
       'observation_end':'2026-10-14','development_cutoff':'2026-10-16','global_holding_cap':None,
       'execution':'close-confirmed protection/technical exits -> next open; fixed expiry -> known expiry close',
       'event_diagnostics':'170 raw unadjusted events, not eligible for strict monetary ranking',
       'portfolio_scope':'510500 only; other ETF economic action qualification remains blocked',
       'rules_not_optimized':True,'future_samples':0}
    save_snapshot(OUT/'prepared',dataset,{'study':'HJ02 exit discovery','parent':meta['sha256']})
    write(OUT/'DESIGN.json',d)


def run(key,replay=False):
    from v2_hj_etf02 import OfflineProvider,SettlementEngine
    from bullet_trade.data.api import set_data_provider
    from bullet_trade.core.analysis import generate_report
    from quantradar2.runner import plain
    d=load_design();case=next(c for c in d['cases'] if c['key']==key)
    target=OUT/('replay' if replay else 'runs')/key
    if target.exists():
        if (target/'DONE.json').exists():raise RuntimeError('Completed output preserved')
        import time
        archive=OUT/'failed'/(key+'-'+str(time.time_ns()));archive.parent.mkdir(exist_ok=True)
        assert target.resolve().is_relative_to(OUT.resolve()) and archive.resolve().is_relative_to(OUT.resolve())
        target.rename(archive)
    target.mkdir(parents=True)
    source=(ROOT/'examples/v2/hj_etf_exit_discovery.py').read_bytes()
    if hashlib.sha256(source).hexdigest()!=d['source_sha256']:raise ValueError('Strategy identity mismatch')
    (target/'strategy.py').write_bytes(source)
    extras=dict(case,entry_dates=d['entry_dates'],sessions=d['sessions'],actions=d['actions'])
    write(target/'request.json',extras)
    provider=OfflineProvider(OUT/'prepared',None);set_data_provider(provider)
    bootstrap=target/'bootstrap.py'
    bootstrap.write_text('exec(compile(open('+repr(str(target/'strategy.py'))+",encoding='utf-8').read(),'exit-discovery','exec'),globals())\n"
        +"_init=initialize\ndef initialize(context):\n    from datetime import date\n    set_option('fq_ref_date',date(2026,10,14))\n    _init(context)\n",encoding='utf-8')
    result=SettlementEngine(strict_data=True,strategy_file=str(bootstrap),start_date='2019-01-01',end_date='2026-10-14',
        frequency='day',initial_cash=500000,benchmark='510500.XSHG',extras=extras,log_file=str(target/'backtest.log')).run()
    if provider._connection.errors:raise RuntimeError(provider._connection.errors)
    if '[ERROR]' in (target/'backtest.log').read_text(encoding='utf-8'):raise RuntimeError('Inspect failed callback')
    generate_report(result,output_dir=str(target),gen_images=False,gen_csv=True,gen_html=False)
    write(target/'corporate_events.json',plain(result.get('events',[])))
    write(target/'DONE.json',{'run_id':'EXIT-'+key,'offline':True,'case':case})


def all_cases():
    d=load_design()
    for case in d['cases']:
        key=case['key']
        if (OUT/'runs'/key/'DONE.json').exists():continue
        path=OUT/'console'/(key+'.log');path.parent.mkdir(exist_ok=True)
        with path.open('wb') as log:
            p=subprocess.run([sys.executable,__file__,'case','--key',key],stdout=log,stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if p.returncode:raise RuntimeError('Preserved failed case '+key)
        print('DONE',key,flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','all','case','replay']);p.add_argument('--key');a=p.parse_args()
    {'freeze':freeze,'all':all_cases,'case':lambda:run(a.key),'replay':lambda:run(a.key,True)}[a.action]()
