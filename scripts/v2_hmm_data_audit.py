"""Qualify captured HMM inputs and freeze a safe copy of QMT corporate actions."""
from pathlib import Path
import hashlib
import json
import subprocess
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.qmt_files import executable, PARSER_REVISION, read_file

BASE = ROOT/'var/quantradar2/research/hmm-papers'
QMT = Path('D:/国信iQuant策略交易平台')


def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def dump(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False,default=str)+'\n',encoding='utf-8')


def dividends(symbols):
    result=BASE/'intake/corporate-actions.json'
    if result.exists():return json.loads(result.read_text(encoding='utf-8'))
    # The pinned Rust reader deliberately allows LevelDB opens only here.
    dest=ROOT/'var/kronos/dividend-snapshots'/('hmm-'+str(__import__('time').time_ns()))
    dest.mkdir(parents=True)
    folder=QMT/'datadir/DividData'
    files=[p for p in folder.iterdir() if p.is_file() and p.name not in ['LOCK','LOG','LOG.old']]
    before={p.name:(p.stat().st_size,p.stat().st_mtime_ns) for p in files}
    hashes={}
    for p in files:
        target=dest/p.name
        target.write_bytes(p.read_bytes());hashes[p.name]=digest(target)
    after={p.name:(p.stat().st_size,p.stat().st_mtime_ns) for p in folder.iterdir()
           if p.is_file() and p.name not in ['LOCK','LOG','LOG.old']}
    if before!=after or any(digest(folder/n)!=v for n,v in hashes.items()):
        raise ValueError('QMT dividend database changed during capture; retry snapshot')
    dump(BASE/'intake/dividend-snapshot.json',{'source':str(folder),'copy':str(dest),
        'raw_files':hashes,'source_untouched':True})
    response=subprocess.run([str(executable())],input=json.dumps({'operation':'dividend_snapshot',
        'path':str(dest),'symbols':symbols}).encode(),capture_output=True,timeout=180)
    value=json.loads(response.stdout)
    if response.returncode or value.get('error') or value.get('qmt_parser_revision')!=PARSER_REVISION:
        raise ValueError('Dividend snapshot read failed: '+str(value.get('error')))
    dump(result,value)
    return value


def main():
    manifest=json.loads((BASE/'intake/manifest.json').read_text(encoding='utf-8'))
    report={'strict_data_qualified':False,'checks':{},'remaining_gaps':[]}
    sh=json.loads((BASE/'qmt-probe/calendar-SH.json').read_text(encoding='utf-8'))['result']
    sz=json.loads((BASE/'recovery/calendar-SZ-index.json').read_text(encoding='utf-8'))['result']
    sh=[str(x)[:4]+'-'+str(x)[4:6]+'-'+str(x)[6:8] for x in sh]
    sz=[str(x)[:4]+'-'+str(x)[4:6]+'-'+str(x)[6:8] for x in sz]
    report['checks']['calendar']={'SH_rows':len(sh),'SZ_index_rows':len(sz),
        'SH_only':sorted(set(sh)-set(sz)),'SZ_only':sorted(set(sz)-set(sh)),
        'note':'Initial calendar-SZ uses 000001 stock and is not an exchange calendar; corrected query uses 399001 index.'}
    for symbol,start,end in [('000300.SH','2005-01-01','2016-12-31'),('000905.SH','2007-02-01','2018-08-15'),
                             ('510300.SH','2014-01-01','2016-12-31')]:
        f=pd.read_csv(BASE/'intake'/(symbol+'.csv'))
        expected={d for d in sh if start<=d<=end}
        report['checks'][symbol]={'rows':len(f),'missing_days':sorted(expected-set(f.date)),
            'extra_days':sorted(set(f.date)-expected),'bad_ohlc':int(((f.high<f[['open','close','low']].max(axis=1)) |
                (f.low>f[['open','close','high']].min(axis=1)) | (f[['open','high','low','close']]<=0).any(axis=1)).sum())}
    members=pd.read_csv(BASE/'intake/membership.csv')
    checks={}
    for date in ['2007-02-01','2018-08-15']:
        rpc=json.loads((BASE/'qmt-probe'/('members-'+date.replace('-','')+'.json')).read_text(encoding='utf-8'))['result']
        local=set(members[(members.start<=date)&(members.end_exclusive>date)].symbol)
        checks[date]={'file_members':len(local),'rpc_members':len(rpc),'match':local==set(rpc),
                      'rpc_only':len(set(rpc)-local),'file_only':len(local-set(rpc))}
    report['checks']['membership']=checks
    recovered=json.loads((BASE/'gateway-recovery/index.json').read_text(encoding='utf-8'))
    report['checks']['daily_recovery']={'requested':len(recovered),'nonempty':sum(r.get('rows',0)>0 for r in recovered),
        'failures':[r for r in recovered if r['status']!='returned'],
        'files':{r['symbol']:digest(BASE/'gateway-recovery'/(r['symbol']+'.csv')) for r in recovered if r.get('rows',0)>0}}
    events=dividends(sorted(r['symbol'] for r in manifest['stock_coverage']))
    report['checks']['actions']={'symbols':len(events['rows']),
        'with_events':sum(bool(r['events']) for r in events['rows']),
        'events':sum(len(r['events']) for r in events['rows']),
        'sha256':digest(BASE/'intake/corporate-actions.json'),
        'qualification':'local events captured; original Wind adjustment and publication vintage unavailable'}
    # Supersede the initial per-symbol .DAT test: this QMT installation stores
    # actions in a shared LevelDB. Preserve the original inventory, document the correction.
    report['checks']['initial_inventory_correction']={'field':'dividend_source_exists',
        'meaning':'initial test assumed individual DAT files, inapplicable to this LevelDB installation',
        'superseded_by':'actions and dividend-snapshot.json'}
    # Reuse existing, traceable daily Yahoo inputs only after QMT availability check.
    us=[];sources=[]
    for filename in ['qdii-yahoo-spx-1997.json','qdii-yahoo-spx-2007.json']:
        path=ROOT/'var'/filename
        d=json.loads(path.read_text(encoding='utf-8'))['chart']['result'][0]
        if d['meta']['symbol']!='^GSPC' or d['meta'].get('dataGranularity')!='1d':
            raise ValueError('Unexpected existing S&P500 source identity')
        sources.append({'path':str(path),'sha256':digest(path),'symbol':'^GSPC','granularity':'1d'})
        q=d['indicators']['quote'][0]
        for i,ts in enumerate(d['timestamp']):
            date=datetime.fromtimestamp(ts,ZoneInfo('America/New_York')).date().isoformat()
            if '2000-01-01'<=date<='2016-12-31':us.append(dict(date=date,**{k:q[k][i] for k in ['open','high','low','close','volume']}))
    f=pd.DataFrame(us)
    duplicates=f[f.duplicated('date',keep=False)]
    conflicts=[d for d,g in duplicates.groupby('date') if len(g.drop_duplicates())>1]
    if conflicts:raise ValueError('Conflicting cached Yahoo overlaps')
    f=f.drop_duplicates('date').sort_values('date')
    nulls=f.isna().any(axis=1)
    f.to_csv(BASE/'intake/SP500-Yahoo.csv',index=False,lineterminator='\n')
    report['checks']['SP500']={'sources':sources,'rows':len(f),'first':f.date.iloc[0],'last':f.date.iloc[-1],
        'null_rows':f.loc[nulls,'date'].tolist(),'sha256':digest(BASE/'intake/SP500-Yahoo.csv'),
        'qmt_probe':'three candidate identifiers returned no instrument; no matching SP index in local DF daily filenames',
        'qualification':'alternative Yahoo daily source; independent US calendar and author vendor identity unproven'}
    report['remaining_gaps']=['Historical SW1 industry transitions and industry market-cap weights absent from local QMT industry directory; queried industry APIs empty.',
        'Two historical capital files missing (000022.SZ, 000043.SZ); recovery not yet qualified.',
        'Equation10 quantifier ambiguity and missing model/feature/execution conventions require explicit engineering choices.',
        'Before2007-01-15 CSI500 historical membership unavailable for first rolling-training warmup; author pool convention not disclosed.',
        'Suspension eligibility needs raw quote/RPC paused mapping audit; do not classify all absent bars as confirmed suspension.',
        'Original author random seeds and original data vintages not provided; strict numerical reproduction is not proven.']
    dump(BASE/'DATA_AUDIT.json',report)
    print(json.dumps({'daily_recovered':report['checks']['daily_recovery']['nonempty'],
        'SP500_rows':len(f),'actions':report['checks']['actions'],'calendar':report['checks']['calendar']},ensure_ascii=False))


if __name__=='__main__':main()
