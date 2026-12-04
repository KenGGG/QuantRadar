"""Native BulletTrade verification for the frozen six-percent exit candidate."""
import json,sys,hashlib
from pathlib import Path
import pandas as pd
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'backend'),str(ROOT/'scripts')]
from v2_hj_etf02 import OfflineProvider,SettlementEngine
from bullet_trade.data.api import set_data_provider
from bullet_trade.core.analysis import generate_report
from v2_etf_exit_phase3 import OUT as OLD_OUT
OUT=ROOT/'docs/research/etf-exit-phase3-close'

def run():
    parent=ROOT/'docs/research/hj-etf-02-exit-discovery'
    design=json.loads((parent/'DESIGN.json').read_text(encoding='utf-8'))
    target=OUT/'native/hold60-stop6';target.mkdir(parents=True,exist_ok=True)
    original=(ROOT/'examples/v2/hj_etf_exit_discovery.py').read_text(encoding='utf-8')
    assert original.count('wealth<=.92')==1
    source=original.replace('wealth<=.92','wealth<=.94')
    strategy=target/'strategy.py'
    strategy.write_text(source+"\n_init=initialize\ndef initialize(context):\n    from datetime import date\n    set_option('fq_ref_date',date(2026,10,14))\n    _init(context)\n",encoding='utf-8')
    (target/'SOURCE_CHANGE.json').write_text(json.dumps(dict(original_sha256=hashlib.sha256(original.encode()).hexdigest(),change='hard protection .92 -> .94 only; original source untouched'),indent=2),encoding='utf-8')
    provider=OfflineProvider(parent/'prepared',None);set_data_provider(provider)
    extras=dict(rule='hold_60',hard_stop=True,entry_dates=design['entry_dates'],sessions=design['sessions'],actions=design['actions'])
    result=SettlementEngine(strict_data=True,strategy_file=str(strategy),start_date='2019-01-01',end_date='2026-10-14',frequency='day',initial_cash=500000,benchmark='510500.XSHG',extras=extras,log_file=str(target/'backtest.log')).run()
    assert not provider._connection.errors
    generate_report(result,output_dir=str(target),gen_images=False,gen_csv=True,gen_html=False)
    native=pd.read_csv(target/'daily_records.csv');diagnostic=pd.read_csv(OUT/'validation/hold_60-stop0.06/full/cost1/510500.XSHG/daily.csv')
    assert native.date.str[:10].tolist()==diagnostic.date.tolist()
    errors={name:float(np.max(abs(native[other]-diagnostic[name]))) for name,other in [('cash','cash'),('receivable','dividend_receivable'),('positions_value','positions_value'),('total_value','total_value')]}
    (target/'PARITY.json').write_text(json.dumps(errors,indent=2),encoding='utf-8')
    assert max(errors.values())<1e-5,errors
    print(errors)

if __name__=='__main__':run()
