"""Six native BulletTrade accounts, conditional 510500 scope only, offline."""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
import pandas as pd
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'backend'),str(ROOT/'scripts')]
from v2_hj_ml01 import OUT,config,check_sources,STATIC,write
CASES=['fixed20','fixed60','nohigh10','trail5','ML_A','ML_B']

def run(key,replay=False):
    from v2_hj_etf02 import OfflineProvider,SettlementEngine
    from bullet_trade.data.api import set_data_provider
    from bullet_trade.core.analysis import generate_report
    from quantradar2.runner import plain
    c=check_sources();target=OUT/('replay' if replay else 'runs')/key
    if (target/'DONE.json').exists():return
    if target.exists():
        import time
        archive=OUT/'failed'/(key+'-'+str(time.time_ns()));archive.parent.mkdir(exist_ok=True)
        assert target.resolve().is_relative_to(OUT.resolve()) and archive.resolve().is_relative_to(OUT.resolve())
        target.rename(archive)
    target.mkdir(parents=True)
    a=pd.read_csv(OUT/'training_entries.csv');p=pd.read_csv(OUT/'predictions_A.csv')
    a=a[(a.symbol=='510500.XSHG') & (a.entry_date>='2022-01-01')]
    entries={r.entry_date:{'event_id':r.event_id,'features':{k:float(getattr(r,k)) for k in STATIC},
                         'horizon':int(p.loc[p.event_id==r.event_id,'selected_horizon'].iloc[0])} for r in a.itertuples()}
    t=pd.read_csv(OUT/'technical_features.csv.gz');t=t[t.symbol=='510500.XSHG']
    tech={r['date']:{k:float(v) for k,v in r.items() if k not in ['symbol','date']} for r in t.to_dict('records')}
    parent=json.loads((ROOT/'docs/research/hj-etf-02-exit-discovery/DESIGN.json').read_text(encoding='utf-8'))
    models={str(y):json.loads((OUT/'models'/f'{y}.json').read_text(encoding='utf-8')) for y in c['test_entry_years']}
    extras={'case':key,'entries':entries,'sessions':parent['sessions'],'actions':parent['actions'],'technical':tech,'models':models,'risk':c['risk']}
    write(target/'request.json',extras)
    (target/'strategy.py').write_bytes((ROOT/'examples/v2/hj_etf_ml01.py').read_bytes())
    bootstrap=target/'bootstrap.py'
    bootstrap.write_text('exec(compile(open('+repr(str(target/'strategy.py'))+",encoding='utf-8').read(),'ml01','exec'),globals())\n"
        +"_init=initialize\ndef initialize(context):\n    from datetime import date\n    set_option('fq_ref_date',date(2026,10,14))\n    _init(context)\n",encoding='utf-8')
    provider=OfflineProvider(ROOT/'docs/research/hj-etf-02-exit-discovery/prepared',None);set_data_provider(provider)
    result=SettlementEngine(strict_data=True,strategy_file=str(bootstrap),start_date='2022-01-01',end_date='2026-10-14',frequency='day',
        initial_cash=500000,benchmark='510500.XSHG',extras=extras,log_file=str(target/'backtest.log')).run()
    if provider._connection.errors:raise RuntimeError(provider._connection.errors)
    if '[ERROR]' in (target/'backtest.log').read_text(encoding='utf-8'):raise RuntimeError('Preserved callback failure '+key)
    generate_report(result,output_dir=str(target),gen_images=False,gen_csv=True,gen_html=False)
    write(target/'corporate_events.json',plain(result.get('events',[])))
    write(target/'DONE.json',{'case':key,'scope':'510500 conditional diagnostic, not formally qualified','offline':True})

def all_cases():
    for key in CASES:
        if (OUT/'runs'/key/'DONE.json').exists():continue
        path=OUT/'console'/(key+'.log');path.parent.mkdir(exist_ok=True)
        with path.open('wb') as log:
            p=subprocess.run([sys.executable,__file__,'case','--key',key],stdout=log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if p.returncode:raise RuntimeError('Inspect '+str(path))
        print('DONE',key,flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['all','case','replay']);p.add_argument('--key',choices=CASES);a=p.parse_args()
    {'all':all_cases,'case':lambda:run(a.key),'replay':lambda:run(a.key,True)}[a.action]()
