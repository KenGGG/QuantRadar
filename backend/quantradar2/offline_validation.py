"""Offline parser evidence, optionally compared to already archived QMT replies."""
from datetime import datetime
import hashlib
import sqlite3
from .data_health import CHINA,qmt_roots,normalize,DEFAULT_SYMBOLS
from .qmt_files import read_file,provenance
from .prepared import load_snapshot,decode_frame,dates
from .reading_validation import compare


def format_diagnostic(raw,reference,kind):
    """Explicit observed format profile, diagnostic only; never changes bars."""
    if kind not in {'etf','fund','index'}:return {'status':'unverified','reason':'No archived unit profile for this asset class'}
    left={r['date']:r for r in raw};right={r['date']:r for r in reference}
    if not left or set(left)!=set(right):return {'status':'failed','reason':'Date coverage differs'}
    volume_scale=1 if kind=='index' else 100
    errors={field:0.0 for field in ['open','high','low','close','volume','amount']}
    for day,row in left.items():
        for field in errors:
            multiplier=volume_scale if field=='volume' else 100 if field=='amount' else 1
            errors[field]=max(errors[field],abs(float(row[field])*multiplier-float(right[day][field])))
    price_limit=.005001 if kind=='index' else .000001
    compatible=(all(errors[k]<=price_limit for k in ['open','high','low','close']) and errors['volume']==0 and errors['amount']<=1.0001)
    return {'status':'compatible_with_declared_losses' if compatible else 'failed',
            'profile':'guosen scoped daily-file vs archived provider', 'volume_scale':volume_scale,'amount_scale':100,
            'index_api_price_decimals':2 if kind=='index' else None,'max_absolute_errors':errors,
            'limits':{'ohlc':price_limit,'volume':0,'amount_yuan':1.0001},
            'application':'diagnostic only; original parsed values and existing backtest reader unchanged'}


def latest_prepared(runtime):
    path=runtime.root/'metadata.sqlite3'
    if not path.is_file():return None
    with sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True) as db:
        candidates=db.execute("SELECT id FROM runs WHERE status='SUCCEEDED' ORDER BY created_at DESC LIMIT 30").fetchall()
    return next((identity for (identity,) in candidates if (runtime.run_dir(identity)/'prepared'/'dataset-manifest.json').is_file()),None)


def validate(runtime,start='2024-01-01',end='2024-12-31',symbols=None,against_run=None):
    if start>end:raise ValueError('End precedes start')
    against_run=against_run or latest_prepared(runtime)
    dataset=None
    if against_run:
        dataset,_=load_snapshot(runtime.run_dir(against_run)/'prepared')
    symbols=symbols or (list(dataset['prices']) if dataset else DEFAULT_SYMBOLS)
    report={'checked_at':datetime.now(CHINA).isoformat(),'parser':provenance(),'start':start,'end':end,
            'sdk_required':False,'network_used':False,'archive_run':against_run,'securities':[],
            'qualification':{'raw_reading':'unverified','adjustment':'unverified','historical_suspension':'unverified',
                             'financial_point_in_time':'unverified'},
            'limitations':['Archived QMT values are a fixed reference, not a newly fetched official response',
                           'Raw-data comparison does not qualify historical stock pools, ST, or adjusted backtesting']}
    for symbol in symbols:
        code,market=normalize(symbol).split('.')
        paths=[root/market/'86400'/(code+'.DAT') for root in qmt_roots()]
        try:
            candidates=[(p,read_file(p)) for p in paths if p.is_file()]
            if not candidates:raise ValueError('Daily file missing')
            path,all_rows=max(candidates,key=lambda pair:pair[1][-1]['date'] if pair[1] else '')
            before=hashlib.sha256(path.read_bytes()).hexdigest()
            # Repeat through the actual upstream reader to verify stable source
            # and deterministic output, not to claim an independent oracle.
            repeated=read_file(path)
            after=hashlib.sha256(path.read_bytes()).hexdigest()
            rows=[r for r in all_rows if start<=r['date']<=end]
            item={'security':symbol,'file':str(path),'records':len(rows),'source_unchanged':before==after,
                  'deterministic':all_rows==repeated,'sha256':after,'status':'parsed' if rows else 'empty'}
            if before!=after or all_rows!=repeated:item['status']='failed'
            if dataset and symbol in dataset['prices']:
                frame=decode_frame(dataset['prices'][symbol]['raw'])
                frame.index=dates(frame)
                frame=frame.loc[(frame.index>=start)&(frame.index<=end)]
                reference=[dict(date=str(day.date()),**{('amount' if k=='money' else k):v for k,v in row.items()}) for day,row in frame.iterrows()]
                item['archived_comparison']=compare(rows,reference)
                info=dataset.get('info',{}).get(symbol,{})
                kind=next(iter(info.values()),{}).get('type')
                item['format_diagnostic']=format_diagnostic(rows,reference,kind)
                if item['archived_comparison']['status']!='passed':
                    item['status']='limited' if item['format_diagnostic']['status']=='compatible_with_declared_losses' else 'failed'
            else:item['archived_comparison']={'status':'unavailable'}
            report['securities'].append(item)
        except (ValueError,OSError,KeyError) as error:report['securities'].append({'security':symbol,'status':'failed','error':str(error)})
    report['status']='failed' if any(s['status'] in {'failed','empty'} for s in report['securities']) else 'limited' if any(s['status']=='limited' for s in report['securities']) else 'passed'
    if report['status']!='failed':report['qualification']['raw_reading']='decoded_for_scoped_files; provider-unit conversion not enabled'
    directory=runtime.root/'data-health'/'offline-validation';directory.mkdir(parents=True,exist_ok=True)
    from .frozen import write
    write(directory/'latest.json',report)
    return report
