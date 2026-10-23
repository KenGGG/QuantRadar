"""Fresh native cooldown accounts; standalone processes avoid provider state leakage."""
import argparse,json,sys
from pathlib import Path
from v2_etf_cooldown_research import OUT,ROOT

def run(c):
    import pandas as pd
    import numpy as np
    import v2_etf_exit_demo as native
    design=json.loads((native.PARENT/'DESIGN.json').read_text(encoding='utf-8'))
    signals=pd.read_csv(OUT/'signals.csv')
    entries=signals[(signals.symbol=='510500.XSHG')&(signals.cooldown==c)&signals.accepted&signals.entry_date.notna()].entry_date.tolist()
    # Reuse the native account routine with an isolated design, never edit its parent.
    target=OUT/'native-input'
    target.mkdir(parents=True,exist_ok=True)
    original=native.PARENT
    design['entry_dates']=entries
    (target/'DESIGN.json').write_text(json.dumps(design),encoding='utf-8')
    # The routine resolves prepared under PARENT: keep the immutable original via
    # an explicit provider wrapper, rather than duplicating or mutating snapshots.
    import v2_hj_etf02
    provider=v2_hj_etf02.OfflineProvider
    v2_hj_etf02.OfflineProvider=lambda path,connection:provider(original/'prepared',connection)
    import quantradar2.prepared as prepared
    original_load=prepared.load_snapshot
    prepared.load_snapshot=lambda path, *args, **kwargs:original_load(original/'prepared')
    native.PARENT=target
    native.OUT=OUT/'native'/f'c{c}'
    answer=native.account('baseline','hold_60')
    daily=pd.read_csv(native.OUT/'runs/baseline/daily_records.csv')
    diagnostic=pd.read_csv(OUT/f'c{c}-cost1/510500.XSHG/daily.csv')
    assert daily.date.str[:10].tolist()==diagnostic.date.tolist()
    errors={k:float(np.max(abs(daily[a]-diagnostic[k]))) for k,a in [('cash','cash'),('receivable','dividend_receivable'),('positions_value','positions_value'),('total_value','total_value')]}
    (native.OUT/'parity.json').write_text(json.dumps(errors,indent=2),encoding='utf-8')
    assert max(errors.values())<1e-5,errors
    print(json.dumps(answer))

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--cooldown',type=int,required=True)
    run(parser.parse_args().cooldown)

