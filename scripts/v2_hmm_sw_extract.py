"""Read the official XLS with the bundled analysis runtime plus isolated xlrd.

No workbook edits/exports. Extract only this study's Shanghai/Shenzhen history;
new-code rows may be storage aliases for the two documented issuer code changes.
"""
from pathlib import Path
from bisect import bisect_right
from datetime import datetime,timezone
import hashlib
import json
import sys

import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'var/quantradar2/research/hmm-papers'
sys.path.insert(0,str(BASE/'xls-reader'))
import xlrd


def main():
    out=BASE/'industry-inputs-v1'
    if (out/'manifest.json').exists():raise SystemExit('Existing immutable historical industry inputs retained')
    out.mkdir(parents=True,exist_ok=True)
    source=BASE/'sw-source-probe/SwClass2021-windows.xls'
    book=xlrd.open_workbook(str(source));sheet=book.sheet_by_index(0)
    if sheet.row_values(0)!=['股票代码','计入日期','行业代码','更新日期']:raise ValueError('Unknown official history schema')
    symbols=json.loads((BASE/'stock-panel-v2/symbols.json').read_text(encoding='utf-8'))
    days=json.loads((BASE/'stock-panel-v2/dates.json').read_text(encoding='utf-8'))
    member=np.load(BASE/'stock-panel-v2/member.npy',mmap_mode='r')
    codes={s[:6]:s for s in symbols}
    am=json.loads((BASE/'alias-intake-v1/manifest.json').read_text(encoding='utf-8'))
    aliases={r['storage'][:6]:r['historical'][:6] for r in am['aliases']}
    rows=[];unique={};duplicate=0
    for i in range(1,sheet.nrows):
        stored,effective,industry,updated=sheet.row_values(i)
        stored=str(stored).zfill(6);code=aliases.get(stored,stored)
        if code not in codes:continue
        day=xlrd.xldate_as_datetime(effective,book.datemode).date().isoformat()
        if day>'2018-08-15':continue
        industry=str(industry).zfill(6)
        if len(industry)!=6 or not industry.isdigit():raise ValueError('Malformed industry code')
        level1=industry[:2]+'0000'
        key=(codes[code],day)
        if key in unique:
            if unique[key]!=level1:raise ValueError('Conflicting official same-day level1 histories: '+str(key))
            duplicate+=1;continue
        unique[key]=level1
        rows.append({'symbol':codes[code],'effective_date':day,'industry_level1':level1,
            'industry_level3':industry,'source_stock_code':stored,'source_excel_row':i+1,
            'source_updated_at':xlrd.xldate_as_datetime(updated,book.datemode).isoformat()})
    histories={s:[] for s in symbols}
    for r in sorted(rows,key=lambda r:(r['symbol'],r['effective_date'])):
        histories[r['symbol']].append((r['effective_date'],int(r['industry_level1'])))
    values=np.zeros(member.shape,dtype=np.int32);missing=[]
    for j,symbol in enumerate(symbols):
        changes=histories[symbol];effective=[r[0] for r in changes]
        for t,day in enumerate(days):
            pos=bisect_right(effective,day)-1
            if pos>=0:values[t,j]=changes[pos][1]
            if day>='2007-02-01' and member[t,j] and values[t,j]==0:missing.append((day,symbol))
    # Preserve source gaps as0 and expose every affected active date. A file
    # containing every ticker does not prove complete historical date coverage.
    counts=[]
    for t,day in enumerate(days):
        if day<'2007-02-01':continue
        counts.append({'date':day,'members':int(member[t].sum()),
                       'industries':int(len(np.unique(values[t,member[t]])))})
    pd.DataFrame(rows).to_csv(out/'effective-history.csv',index=False,lineterminator='\n')
    pd.DataFrame(counts).to_csv(out/'daily-industry-counts.csv',index=False,lineterminator='\n')
    np.save(out/'industry.npy',values,allow_pickle=False)
    digest=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
    manifest={'status':'PARTIAL_HISTORICAL_COVERAGE' if missing else 'ALL_HISTORICAL_STUDY_MEMBERS_COVERED','source_url':'https://www.swsresearch.com/swindex/pdf/SwClass2021/StockClassifyUse_stock.xls',
        'source_file':str(source),'source_sha256':digest(source),'captured_at':datetime.now(timezone.utc).isoformat(),
        'read_only':True,'reader':'xlrd '+xlrd.__version__,'symbols':len(symbols),'extracted_effective_rows':len(rows),
        'identical_same_day_level1_rows_deduplicated':duplicate,'missing_active_member_rows':len(missing),
        'missing_by_symbol':{s:{'first':min(d for d,x in missing if x==s),'last':max(d for d,x in missing if x==s),'days':sum(x==s for d,x in missing)} for s in sorted({x for d,x in missing})},
        'level1_method':'first2 digits of official6-digit hierarchical industry code, padded with0000',
        'time_policy':'last effective entry <= decision date, never use the latest classification for earlier dates',
        'classification_regime':'historical industry taxonomy is retained; no retrospective2014/2021 backfill',
        'checkpoints':[r for r in counts if r['date'] in ['2007-02-01','2014-02-21','2018-08-15']],
        'min_industries':min(r['industries'] for r in counts),'max_industries':max(r['industries'] for r in counts),
        'panel_manifest_sha256':digest(BASE/'stock-panel-v2/manifest.json'),
        'alias_manifest_sha256':digest(BASE/'alias-intake-v1/manifest.json'),
        'files':{p.name:digest(p) for p in out.iterdir() if p.is_file()},'code_sha256':digest(Path(__file__)),
        'limitations':['Historical effective classifications are from current official archive; original publication vintages unavailable.',
            'Paper does not disclose whether it retrospectively applies28-sector2014 taxonomy to pre2014 dates; causal historical taxonomy is declared here.']}
    (out/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print(json.dumps({k:manifest[k] for k in ['symbols','extracted_effective_rows','missing_active_member_rows','checkpoints','min_industries','max_industries']}))


if __name__=='__main__':main()
