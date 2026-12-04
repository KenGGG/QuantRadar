"""Freeze historical QMT members and locally adjusted stock training panels.

No trading endpoints, no latest-universe substitution, no QMT file rewrites.
"""
import concurrent.futures
import hashlib
import json
from pathlib import Path
import sys
import time
import pandas as pd
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.kronos_panel import read_historical_membership,adjust_stock
from quantradar2.qmt_files import read_file,provenance
from quantradar2.kronos_research import digest
QMT=Path('D:/国信iQuant策略交易平台')
OUT=ROOT/'var/kronos/panel/qualified-v1'


def prepare_security(symbol,train_symbols,val_symbols,event_map):
    code,market=symbol.split('.')
    path=QMT/'datadir'/market/'86400'/(code+'.DAT')
    result=dict(symbol=symbol,raw_path=str(path))
    if not path.is_file():return dict(result,error='local quote file unavailable after QMT recovery')
    try:
        raw=pd.DataFrame(read_file(path));result['raw_sha256']=digest(path)
        events=event_map[symbol]
        for split,start,end,allowed in [('train','2010-01-01','2022-12-31',train_symbols),('validation','2023-01-01','2024-12-31',val_symbols)]:
            if symbol not in allowed:continue
            if raw.empty or raw.date.iloc[0]>end or raw.date.iloc[-1]<start:continue
            lower=max(start,raw.date.iloc[0])
            adjusted,facts=adjust_stock(raw,events,lower,end,end)
            destination=OUT/split/(symbol+'.csv');destination.parent.mkdir(parents=True,exist_ok=True)
            adjusted.to_csv(destination,index=False,date_format='%Y-%m-%d')
            result[split+'_path']=str(destination.relative_to(OUT)).replace('\\','/')
            result[split+'_sha256']=digest(destination)
            result[split+'_rows']=len(adjusted)
            result[split+'_windows']=max(0,len(adjusted)-255)
            result[split+'_events']=len(facts)
            (destination.with_suffix('.events.json')).write_text(json.dumps(facts,ensure_ascii=False),encoding='utf-8')
        return result
    except Exception as error:return dict(result,error=type(error).__name__+': '+str(error))


def main():
    if (OUT/'manifest.json').exists():
        print('Existing immutable panel retained:',OUT/'manifest.json');return
    OUT.mkdir(parents=True,exist_ok=True)
    source=QMT/'bin.x64/dataapi_file/上证行情/财务数据/成分历史/000852.txt.0'
    members,info=read_historical_membership(source)
    source_hash=digest(source);(OUT/'membership-source.bin').write_bytes(source.read_bytes())
    assert digest(OUT/'membership-source.bin')==source_hash
    counts={day:int(((members.start<=day)&(members.end_exclusive>day)).sum()) for day in ['2014-10-17','2020-01-02','2022-12-30','2024-12-31']}
    if set(counts.values())!={1000}:raise ValueError('Historical index membership checkpoint counts failed')
    if ((members.symbol=='688800.SH')&(members.start<='2014-10-17')).any():raise ValueError('Historical member check failed')
    train_symbols=set(members[(members.start<='2022-12-31')&(members.end_exclusive>'2010-01-01')].symbol)
    val_symbols=set(members[(members.start<='2024-12-31')&(members.end_exclusive>'2023-01-01')].symbol)
    frozen=members[members.start<='2024-12-31'].copy()
    frozen.loc[frozen.end_exclusive>'2025-01-01','end_exclusive']='2025-01-01'
    frozen.to_csv(OUT/'membership.csv',index=False)
    source_events=ROOT/'var/kronos/panel/local-events.json'
    event_map={item['symbol']:item['events'] for item in json.loads(source_events.read_text(encoding='utf-8'))['rows']}
    series=[];began=time.monotonic()
    symbols=sorted(train_symbols|val_symbols)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for i,row in enumerate(pool.map(lambda symbol:prepare_security(symbol,train_symbols,val_symbols,event_map),symbols)):
            series.append(row)
            if (i+1)%100==0:
                progress=dict(stage='preparing_panel',completed=i+1,total=len(symbols),elapsed_seconds=time.monotonic()-began)
                (OUT/'progress.json').write_text(json.dumps(progress),encoding='utf-8');print(json.dumps(progress),flush=True)
    errors=[r for r in series if 'error' in r]
    coverage=dict(requested_stocks=len(symbols),training_historical_members=len(train_symbols),validation_historical_members=len(val_symbols),
        readable_stocks=len(series)-len(errors),errors=errors,
        training_eligible_stocks=sum(r.get('train_windows',0)>0 for r in series),validation_eligible_stocks=sum(r.get('validation_windows',0)>0 for r in series),
        training_windows=sum(r.get('train_windows',0) for r in series),validation_windows=sum(r.get('validation_windows',0) for r in series))
    (OUT/'coverage.json').write_text(json.dumps(coverage,ensure_ascii=False,indent=2),encoding='utf-8')
    manifest=dict(schema_version=2,historical_universe_qualified=True,
        source='BigQMT local dataapi_file historical membership, raw daily files and isolated DividData snapshot',
        membership_path='membership.csv',membership_sha256=digest(OUT/'membership.csv'),membership_source_sha256=source_hash,membership_schema=info,membership_checkpoints=counts,
        membership_policy='split_cutoff_historical_union',
        policy_note='Train: all members observed by2022-12-31, their available2010-2022 history. Validation: members overlapping2023-2024, available2023-2024 history. Original report does not disclose pool snapshot; this explicit historical-union convention never uses2025+ membership or prices.',
        adjustment='Fixed split-end front adjustment: train reference2022-12-31; validation reference2024-12-31. Local event cash/bonus/rights plus actual prior traded close, stock tick2 decimals, ROUND_HALF_UP ex-reference; volume inverse-adjusted and rounded. No use of legacy placeholder factor slot.',
        event_snapshot_manifest_sha256=digest(ROOT/'var/kronos/dividend-snapshots/manifest.json'),event_file_sha256=digest(source_events),
        adjustment_code_sha256=digest(ROOT/'backend/quantradar2/kronos_panel.py'),parser=provenance(),coverage=coverage,
        training=['2010-01-01','2022-12-31'],validation=['2023-01-01','2024-12-31'],window=256,
        observations='Actual local quote records only, no zero-volume suspension extension or post-delisting fill. IPO/short-series windows excluded explicitly.',
        limitations=['Not original Wind dataset or undisclosed original universe snapshot.','Snapshot was collected later; corporate-action/membership revision history is not independently reconstructed.','Declared source/data exclusions remain in coverage.json; no assertion of exact published-return parity.'],
        series=[r for r in series if 'error' not in r])
    (OUT/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in coverage.items() if k!='errors'},ensure_ascii=False),flush=True)


if __name__=='__main__':main()
