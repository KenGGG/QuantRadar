"""Run paper1's causal next-open long-only control in the actual native engine."""
from pathlib import Path
import argparse
import hashlib
import json
import sys

import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
BASE=ROOT/'var/quantradar2/research/hmm-papers'


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def dump(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False,default=str)+'\n',encoding='utf-8')


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--smoke',action='store_true');parser.add_argument('--replay',action='store_true');parser.add_argument('--models',default='stock-model-v1');parser.add_argument('--panel',default='stock-panel-v1');parser.add_argument('--prepared',default='native-prepared-v1');parser.add_argument('--output');
    parser.add_argument('--subscribe-rights', action='store_true')
    args=parser.parse_args()
    from quantradar2.hmm_native import HMMNativeProvider
    from quantradar2.hmm_stock_engine import HMMStockEngine as JoinQuantBacktestEngine
    from quantradar2.runner import plain
    from bullet_trade.data.api import set_data_provider
    from bullet_trade.core.analysis import generate_report
    if Path(args.models).name!=args.models or args.output and Path(args.output).name!=args.output:raise ValueError('Use study subdirectory names')
    models=BASE/args.models;prepared=BASE/args.prepared
    out=BASE/(args.output or ('native-smoke-v1' if args.smoke else 'native-run-v1'))
    if args.replay:out=out.with_name(out.name+'-replay')
    if out.exists():raise ValueError('Native output exists; preserve it and select a new version')
    out.mkdir(parents=True)
    end='2007-02-28' if args.smoke else '2018-08-15'
    if not args.smoke and not (models/'result.json').exists():raise ValueError('Full-date factor stage required')
    if not args.smoke and not json.loads((models/'result.json').read_text(encoding='utf-8'))['full_requested_dates']:
        raise ValueError('Partial factors cannot support a full native account')
    dates=json.loads((BASE/args.panel/'dates.json').read_text(encoding='utf-8'))
    schedule={};signal_dates={};source_hashes={}
    for file in sorted((models/'factors').glob('*.csv')):
        signal=file.stem;t=dates.index(signal)
        if t+1>=len(dates):continue
        execution=dates[t+1]
        if execution>end:continue
        record=json.loads((models/'models'/(signal+'.json')).read_text(encoding='utf-8'))
        if digest(file)!=record['factor_sha256'] or record['latest_label_end']>signal:
            raise ValueError('Factor identity or chronology failure')
        f=pd.read_csv(file).set_index('symbol')
        schedule[execution]={s.replace('.SH','.XSHG').replace('.SZ','.XSHE'):float(v) for s,v in f.factor.items()}
        signal_dates[execution]=signal;source_hashes[signal]=digest(file)
    code_paths=[Path(__file__),ROOT/'examples/v2/hmm_stock_selection.py',ROOT/'backend/quantradar2/hmm_native.py',
        ROOT/'backend/quantradar2/dynamic_prepared.py',ROOT/'backend/quantradar2/compat_engine.py',
        ROOT/'backend/quantradar2/hmm_reproduction.py',ROOT/'backend/quantradar2/hmm_stock_engine.py']
    rights_options={}
    if args.subscribe_rights:
        if args.smoke or not args.output:
            parser.error("--subscribe-rights requires a full run with a distinct --output")
        from quantradar2.hmm_rights_engine import HMMRightsEngine
        from v2_hmm_rights_diagnostic import ISSUES
        JoinQuantBacktestEngine = HMMRightsEngine
        rights_options["rights_issues"] = ISSUES
        code_paths.extend([ROOT/'backend/quantradar2/hmm_rights_engine.py', ROOT/'scripts/v2_hmm_rights_diagnostic.py'])
    identities={str(p):digest(p) for p in code_paths}
    request={'start':'2007-02-01','end':end,'initial_cash':100000.,'execution':'next-session daily-open approximation',
        'factor_files':source_hashes,'models':args.models,'prepared':args.prepared,'panel':args.panel,'code':identities,'snapshot_sha256':digest(prepared/'manifest.json'),
        'strict_reproduction_accepted':False,'corporate_policy':'frozen action effective date even if paused; suspended split/cash-adjusted carry mark','retention':'actual native positions; frozen past-only factors'}
    if args.subscribe_rights:request['rights_policy']='Full subscription on first payment day before open; listing-day release; pending marks use cost before ex-date and raw close thereafter'
    dump(out/'request.json',request)
    source=(ROOT/'examples/v2/hmm_stock_selection.py').read_text(encoding='utf-8')
    (out/'strategy.py').write_text(source,encoding='utf-8')
    provider=HMMNativeProvider(prepared);set_data_provider(provider)
    if args.subscribe_rights:rights_options['frozen_provider']=provider
    try:
        engine=JoinQuantBacktestEngine(**rights_options,strict_data=True,strategy_file=str(out/'strategy.py'),
            start_date='2007-02-01',end_date=end,frequency='day',initial_cash=100000.,benchmark='000905.XSHG',
            extras={'schedule':schedule,'signal_dates':signal_dates},log_file=str(out/'backtest.log'))
        result=engine.run()
        if provider._connection.errors:raise ValueError(provider._connection.errors)
        log=(out/'backtest.log').read_text(encoding='utf-8',errors='replace')
        if any('[ERROR]' in line and ('函数执行失败' in line or '定时任务执行失败' in line) for line in log.splitlines()):
            raise ValueError('Native strategy callback failed')
        if identities!={str(p):digest(p) for p in code_paths}:raise ValueError('Producing code changed during run; retain as unaccepted diagnostic')
        generate_report(result,output_dir=str(out),gen_images=False,gen_csv=True,gen_html=True)
        dump(out/'selection_audit.json',plain(engine.context.selection_audit))
        dump(out/'corporate_events.json',plain(result.get('events',[])))
        dump(out/'meta.json',plain(result.get('meta',{})))
        if args.subscribe_rights:
            if len(engine.rights_events)!=2*len(ISSUES) or engine.pending_rights:
                raise ValueError('Incomplete rights lifecycle')
            dump(out/'rights.json',{'events':engine.rights_events,'pending_marks':engine.pending_marks})
        (out/'LIMITATIONS.txt').write_text('\n'.join(provider.dataset['limitations'])+'\n',encoding='utf-8')
        files={p.name:digest(p) for p in out.iterdir() if p.is_file() and p.name!='DONE.json'}
        dump(out/'DONE.json',{'status':'NATIVE_DIAGNOSTIC_SUCCEEDED','network_fallback':False,
            'strict_reproduction_accepted':False,'daily_records':len(result['daily_records']),
            'decisions':len(engine.context.selection_audit),'files':files})
        print(json.dumps({'status':'native complete','days':len(result['daily_records']),'decisions':len(engine.context.selection_audit)}),flush=True)
    finally:provider._connection.close()


if __name__=='__main__':main()
