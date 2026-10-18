"""Append-only HJ02 signal observations; no orders or history service calls."""
import argparse
from datetime import date,datetime
import hashlib
import json
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
sys.path.insert(0,str(ROOT/'scripts'))
OUT=ROOT/'docs/research/hj-etf-02'


def track(asof):
    from quantradar2.qmt_files import read_file
    from v2_hj_etf_forward import selected_signals
    now=datetime.now(ZoneInfo('Asia/Shanghai'))
    if asof>str(now.date()) or (asof==str(now.date()) and now.hour<16):raise ValueError('Future/incomplete daily observation forbidden')
    design=json.loads((OUT/'DESIGN.json').read_text(encoding='utf-8'))
    original=json.loads((ROOT/'docs/research/etf-volume-event-study/source_manifest.json').read_text(encoding='utf-8'))
    source=Path(next(s['source'] for s in original['sources'] if s['symbol']=='510500.XSHG'))
    before=hashlib.sha256(source.read_bytes()).hexdigest()
    rows=[r for r in read_file(source) if '2018-11-01'<=r['date']<=asof]
    if hashlib.sha256(source.read_bytes()).hexdigest()!=before:raise ValueError('Source changed during read')
    if not rows or rows[-1]['date']!=asof:raise ValueError('Missing asof daily record')
    candidates=[s for s in selected_signals(rows) if s['signal_date']>'2026-10-16']
    destination=OUT/'forward'/(asof+'.json');destination.parent.mkdir(exist_ok=True)
    if destination.exists():raise RuntimeError('Preserve prior observation')
    record={'asof':asof,'recorded_at':now.isoformat(),'source_sha256':before,'development_cutoff_exclusive':'2026-10-16',
        'candidate_signals':candidates,'new_signal_count':len(candidates),'retained_research_baseline':'A',
        'D_status':'shadow research only; failed historical risk criterion','strategy_sha256':design['source_sha256'],
        'qualification':'new calendar/action/publication checks required; no assumed future fills','order_calls':0}
    destination.write_text(json.dumps(record,indent=2),encoding='utf-8')
    # Exact small input slice is preserved for reproducibility, never a whole database.
    import pandas as pd
    pd.DataFrame(rows).to_csv(destination.with_suffix('.csv'),index=False,float_format='%.12g')
    print(json.dumps(record,indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--asof',required=True,type=lambda x:str(date.fromisoformat(x)))
    track(p.parse_args().asof)
