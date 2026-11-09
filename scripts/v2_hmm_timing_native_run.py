"""Actual offline ETF controls, separate from fractional CSI300 index books."""
from pathlib import Path
import sys,json,hashlib,argparse
import pandas as pd
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'backend'))
BASE=ROOT/'var/quantradar2/research/hmm-papers'
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--replay',action='store_true');parser.add_argument('--output',default='timing-native-v3');parser.add_argument('--models',choices=['timing-models-v2','timing-models-v3'],default='timing-models-v2');args=parser.parse_args()
    if Path(args.output).name!=args.output:raise ValueError('Study directory required')
    from quantradar2.hmm_native import HMMNativeProvider
    from quantradar2.hmm_stock_engine import HMMStockEngine
    from bullet_trade.data.api import set_data_provider
    from bullet_trade.core.analysis import generate_report
    prepared=BASE/('timing-native-prepared-v3' if args.models=='timing-models-v3' else 'timing-native-prepared-v2');source=ROOT/'examples/v2/hmm_market_timing.py'
    for mode in ['static','dynamic','oracle']:
        out=BASE/(args.output+('-replay' if args.replay else ''))/mode
        if (out/'DONE.json').exists():continue
        if out.exists():raise ValueError('Preserve incomplete run under separate version')
        out.mkdir(parents=True)
        signalfile=BASE/args.models/f'CSI300-published_six-9/{mode}-daily.csv'
        daily=pd.read_csv(signalfile);schedule={r.date:{'signal_date':r.signal_date,'target':int(r.target)} for r in daily.itertuples()}
        files=[source,Path(__file__),ROOT/'backend/quantradar2/hmm_native.py',ROOT/'backend/quantradar2/hmm_stock_engine.py',ROOT/'backend/quantradar2/dynamic_prepared.py',ROOT/'backend/quantradar2/compat_engine.py',prepared/'manifest.json',signalfile]
        identities={str(p):digest(p) for p in files}
        (out/'strategy.py').write_bytes(source.read_bytes())
        (out/'request.json').write_text(json.dumps({'mode':mode,'future_information':mode=='oracle','start':'2014-01-02','end':'2016-12-30','initial_cash':100000.,'commission_each_side':.0015,'sources':identities,'strict_reproduction_accepted':False},indent=2)+'\n')
        provider=HMMNativeProvider(prepared);set_data_provider(provider)
        try:
            engine=HMMStockEngine(strict_data=True,strategy_file=str(out/'strategy.py'),start_date='2014-01-02',end_date='2016-12-30',frequency='day',initial_cash=100000.,benchmark='000300.XSHG',extras={'schedule':schedule},log_file=str(out/'backtest.log'))
            result=engine.run()
            if provider._connection.errors:raise ValueError(provider._connection.errors)
            log=(out/'backtest.log').read_text(encoding='utf-8')
            if any('[ERROR]' in line for line in log.splitlines()):raise ValueError('Native callback error; preserve failed run')
            if len(engine.context.timing_audit)!=733:raise ValueError('Missing timing decisions')
            if identities!={str(p):digest(p) for p in files}:raise ValueError('Producing inputs changed')
            generate_report(result,output_dir=str(out),gen_images=False,gen_csv=True,gen_html=True)
            (out/'selection_audit.json').write_text(json.dumps(engine.context.timing_audit,indent=2)+'\n')
            (out/'DONE.json').write_text(json.dumps({'status':'NATIVE_ETF_DIAGNOSTIC','future_information':mode=='oracle','days':len(result['daily_records']),'network_fallback':False,'strict_reproduction_accepted':False,
                'files':{p.name:digest(p) for p in out.iterdir() if p.is_file()}},indent=2)+'\n')
            print(json.dumps({'mode':mode,'days':len(result['daily_records'])}),flush=True)
        finally:provider._connection.close()

if __name__=='__main__':main()
