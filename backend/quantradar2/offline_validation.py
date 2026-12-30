"""Offline parser evidence, optionally compared to already archived QMT replies."""
from datetime import datetime
import hashlib
import math
import sqlite3
from .data_health import CHINA,qmt_roots,normalize,DEFAULT_SYMBOLS
from .qmt_files import read_file,provenance
from .prepared import load_snapshot,decode_frame,dates
from .reading_validation import compare


def format_diagnostic(raw,reference,kind):
    """Explicit observed format profile, diagnostic only; never changes bars."""
    if kind not in {'etf','fund','index','stock'}:return {'status':'unverified','reason':'No archived unit profile for this asset class'}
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
    return {'status':'compatible_with_declared_losses' if compatible else 'failed', 'asset_class':kind,
            'profile':'guosen scoped daily-file vs archived provider', 'volume_scale':volume_scale,'amount_scale':100,
            'index_api_price_decimals':2 if kind=='index' else None,'max_absolute_errors':errors,
            'limits':{'ohlc':price_limit,'volume':0,'amount_yuan':1.0001},
            'application':'diagnostic only; original parsed values and existing backtest reader unchanged'}


def adjustment_diagnostic(raw, adjusted, events, price_tick=.001):
    """Compare adjacent adjustment-factor jumps to independently read ex-date terms."""
    before = {r["date"]: float(r["close"]) for r in raw}
    after = {r["date"]: float(r["close"]) for r in adjusted}
    if not before or before.keys()!=after.keys():
        return dict(status="unverified",reason="原始与复权收盘日期覆盖不同")
    terms = {}
    for event in events:
        if event["date"] in terms:
            return dict(status="unverified",reason="同日多条公司行为需要独立核算")
        terms[event["date"]] = event
    days = sorted(before)
    issues, checked = [], []
    for prior, day in zip(days,days[1:]):
        values = [before[prior],before[day],after[prior],after[day]]
        if not all(math.isfinite(v) and v>0 for v in values):
            issues.append(dict(date=day,reason="收盘价格无效"))
            continue
        factor = after[day]*before[prior]/(after[prior]*before[day])
        event = terms.get(day)
        expected = 1.
        if event:
            if event.get("allot_num") or event.get("gugai"):
                return dict(status="unverified",reason="配股或股改条款需要专用核算",date=day)
            cash = event.get("interest",0)
            shares = 1 + event.get("stock_bonus",0) + event.get("stock_gift",0)
            if before[prior]<=cash or shares<=0:
                issues.append(dict(date=day,reason="公司行为条款无效"))
                continue
            expected = shares*before[prior]/(before[prior]-cash)
            checked.append(day)
        # Allow a half-tick on each three-decimal adjusted close and on the
        # exchange ex-reference used by the archived provider.
        tolerance = price_tick * .51 * sum(1/v for v in values)
        if abs(factor/expected-1)>tolerance:
            issues.append(dict(date=day,observed=factor,expected=expected,tolerance=tolerance,
                               reason="除权因子不符" if event else "出现未解释的复权跳变"))
    absent = sorted(d for d in terms if days[0]<d<=days[-1] and d not in before)
    return dict(status="failed" if issues or absent else "checked" if checked else "no_event_in_window",
                checked_events=checked,missing_event_dates=absent,issues=issues)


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
    action_rows = {}
    if dataset:
        from .source_drift import read_actions
        try:
            captured = read_actions(qmt_roots()[0], [normalize(s) for s in symbols])
            action_rows = {r["symbol"]:r["events"] for r in captured["rows"]}
        except (OSError,ValueError,RuntimeError) as error:
            report["event_error"] = str(error)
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
                actions=action_rows.get(normalize(symbol))
                if actions is not None and 'anchored' in dataset['prices'][symbol]:
                    adjusted=decode_frame(dataset['prices'][symbol]['anchored'])
                    adjusted.index=dates(adjusted)
                    adj=[dict(date=str(d.date()),close=v) for d,v in adjusted.loc[start:end,'close'].items()]
                    tick = next(iter(info.values()),{}).get('PriceTick') or (.01 if kind in {'index','stock'} else .001)
                    item['adjustment_diagnostic']=adjustment_diagnostic(reference,adj,actions,tick)
                if item['archived_comparison']['status']!='passed':
                    item['status']='limited' if item['format_diagnostic']['status']=='compatible_with_declared_losses' else 'failed'
                if item.get('adjustment_diagnostic',{}).get('status')=='failed':
                    item['status']='failed'
            else:item['archived_comparison']={'status':'unavailable'}
            report['securities'].append(item)
        except (ValueError,OSError,KeyError) as error:report['securities'].append({'security':symbol,'status':'failed','error':str(error)})
    report['status']='failed' if any(s['status'] in {'failed','empty'} for s in report['securities']) else 'limited' if any(s['status']=='limited' for s in report['securities']) else 'passed'
    checked=[s.get('adjustment_diagnostic',{}).get('status') for s in report['securities']]
    if 'failed' in checked:
        report['qualification']['adjustment']='failed'
    elif checked and all(s=='checked' for s in checked):
        report['qualification']['adjustment']='checked_for_observed_events_only'
    if report['status']!='failed':report['qualification']['raw_reading']='decoded_for_scoped_files; provider-unit conversion not enabled'
    directory=runtime.root/'data-health'/'offline-validation';directory.mkdir(parents=True,exist_ok=True)
    from .frozen import write
    write(directory/'latest.json',report)
    return report
