"""Read-only, scoped QMT file inspection. This is not a market database."""
from __future__ import annotations
from .core.errors import DomainValidationError
from collections import Counter
from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import re
import struct
import uuid

CHINA = timezone(timedelta(hours=8))
from .runtime import DEFAULT_QMT_ROOT as DEFAULT_ROOT
DEFAULT_SYMBOLS = ['600519.XSHG', '000001.XSHE', '510300.XSHG', '000300.XSHG']


def qmt_roots():
    root = Path(os.environ.get('QUANTRADAR2_QMT_ROOT', str(DEFAULT_ROOT)))
    return [root/'datadir', root/'userdata_mini'/'datadir']


def normalize(symbol):
    if not isinstance(symbol, str) or not re.fullmatch(r'\d{6}\.(XSHG|XSHE|SH|SZ)', symbol):
        raise DomainValidationError('Invalid scoped security')
    return symbol.replace('.XSHG', '.SH').replace('.XSHE', '.SZ')


def daily_records(path):
    """Actual upstream qmt-parser raw structs; never its derived preClose."""
    from .qmt_files import read_file
    return read_file(path,'daily')


def inventory(roots):
    """Count names without parsing every security or guessing its asset class."""
    counts = Counter()
    for root in roots:
        for market in ('SH', 'SZ', 'BJ'):
            directory = root/market/'86400'
            if directory.is_dir():
                with os.scandir(directory) as entries:
                    counts[market] += sum(e.is_file() and re.fullmatch(r'\d{6}\.dat', e.name, re.I) is not None for e in entries)
    return {'daily_files_by_market':dict(counts), 'asset_counts':'unverified: filenames are not security classifications',
            'roots':[{'path':str(r), 'exists':r.is_dir()} for r in roots]}


def financial_presence(roots, symbol):
    code, market = normalize(symbol).split('.')
    candidates = [r/'Finance'/market/'86400'/(code+'_7001.DAT') for r in roots]
    path = next((p for p in candidates if p.is_file()), None)
    if path is None:return {'exists':False, 'status':'unverified'}
    from .qmt_files import read_file
    rows=read_file(path,'finance')
    if not rows:return {'exists':True, 'status':'limited', 'reason':'Empty balance sheet'}
    reports, announcements, invalid = [], [], 0
    for row in rows:
        rd=row['report_date'][:10];ad=row['announce_date'][:10]
        reports.append(rd)
        if not ('1990-01-01' <= rd <= ad <= datetime.now(CHINA).date().isoformat()):invalid+=1
        else:announcements.append(ad)
    return {'exists':True, 'table':'7001', 'records':len(rows), 'latest_report_period':max(reports) if reports else None,
            'valid_announcement_records':len(announcements), 'invalid_announcement_records':invalid,
            'status':'limited', 'reason':'Field presence checked; historical publication/revision semantics unverified'}


def inspect(symbols, start=None, end=None, calendar=None, infos=None, roots=None, scope='explicit', calendar_error=None):
    symbols=sorted(set(symbols))
    if not symbols or len(symbols)>100:raise DomainValidationError('Specify 1 to 100 research securities')
    for symbol in symbols:normalize(symbol)
    if start and end and start>end:raise DomainValidationError('End precedes start')
    roots=roots if roots is not None else qmt_roots()
    calendar=sorted(set(str(d)[:10] for d in calendar)) if calendar is not None else None
    expected=calendar[-1] if calendar else None
    details=[]
    for symbol in symbols:
        code,market=normalize(symbol).split('.')
        candidates=[r/market/'86400'/(code+'.DAT') for r in roots]
        found=[p for p in candidates if p.is_file()]
        item={'security':symbol,'files':[str(p) for p in found], 'status':'missing' if not found else 'unverified'}
        info=(infos or {}).get(symbol) or {}
        item['type']=str(info.get('type','unverified'))
        item['listing_date']=str(info.get('start_date',''))[:10] or None
        try:
            parsed=[(p,daily_records(p)) for p in found]
            usable=[(p,rows) for p,rows in parsed if rows]
            if usable:
                path,rows=max(usable,key=lambda pair:pair[1][-1]['date'])
                days={r['date'] for r in rows}
                delisting=str(info.get('end_date') or '')[:10]
                needed=[d for d in (calendar or []) if (not start or d>=start) and (not end or d<=end)
                        and (not item['listing_date'] or d>=item['listing_date']) and (not delisting or d<=delisting)]
                gaps=sorted(set(needed)-days)
                item.update(first_date=rows[0]['date'],last_date=rows[-1]['date'],records=len(rows),
                            file_updated_at=datetime.fromtimestamp(path.stat().st_mtime,CHINA).isoformat(),
                            expected_sessions=len(needed),observed_sessions=len(set(needed)&days),gap_dates=gaps,
                            status='stale' if expected and rows[-1]['date']<expected and expected in needed else 'limited' if gaps else 'observed' if calendar is not None else 'unverified',
                            reason='Gaps require listing/suspension evidence; absence alone is not a missing-bar verdict' if gaps else 'Raw file observed; official comparison and historical-state qualification are separate')
            elif found:item.update(status='invalid',reason='Empty daily file')
        except (OSError,ValueError,struct.error) as error:item.update(status='invalid',reason=str(error))
        try:item['financial']=financial_presence(roots,symbol)
        except (OSError,ValueError,struct.error) as error:item['financial']={'status':'limited','reason':str(error)}
        details.append(item)
    states=Counter(i['status'] for i in details)
    return {'checked_at':datetime.now(CHINA).isoformat(),'scope':scope,'start_date':start,'end_date':end,
            'expected_trade_date':expected,'calendar_error':calendar_error,'inventory':inventory(roots),
            'daily_price':{'expected_symbols':len(symbols),'checked_symbols':len(details),
                           'up_to_date_symbols':sum(bool(expected and i.get('last_date','')>=expected) for i in details),
                           'missing_symbols':states['missing'],'stale_symbols':states['stale'],
                           'status':'limited' if any(s not in {'observed'} for s in states) else 'observed'},
            'current_state':{'security_list':'observed' if infos and len(infos)==len(symbols) else 'unverified',
                             'st':'unverified','suspension':'unverified'},
            'historical_state':{'st':'unverified','suspension':'unverified','constituents':'unverified','industry':'unverified'},
            'securities':details,'limitations':['File observation is not proof of full market coverage or research eligibility.']}


from .data_service import connect


def cached_calendar(runtime,start,end):
    """Reuse an already saved official calendar; never infer it from prices."""
    from .prepared import load_snapshot
    from .calendar_archive import lookup
    archived = lookup(runtime, start, end)
    if archived is not None:
        return archived
    import sqlite3
    database=runtime.root/'metadata.sqlite3'
    if not database.is_file():return None,{},None
    with sqlite3.connect(database.resolve().as_uri()+'?mode=ro',uri=True) as db:
        runs=db.execute("SELECT id FROM runs WHERE status='SUCCEEDED' ORDER BY created_at DESC LIMIT 15").fetchall()
    for (identity,) in runs:
        directory=runtime.run_dir(identity)/'prepared'
        if not (directory/'dataset-manifest.json').is_file():continue
        try:
            data,_=load_snapshot(directory)
            if data.get('lower','9999')>start or data.get('upper','0000')<end:continue
            days=[d for d in data['calendar'] if start<=d<=end]
            if days!=sorted(set(days)):continue
            infos={symbol:records[max(records)] for symbol,records in data.get('info',{}).items() if records}
            return days,infos,{'kind':'saved_official_calendar','run_id':identity,'acquired_at':data.get('acquired_at')}
        except (ValueError,OSError,KeyError):continue
    return None,{},None


def check(runtime, symbols=None, start=None, end=None, scope='explicit',use_official=False):
    provider=None;calendar=None;infos={};error=None;calendar_source=None
    symbols=symbols or DEFAULT_SYMBOLS
    for symbol in symbols:normalize(symbol)
    now=datetime.now(CHINA)
    # No claim that today's daily bar is complete before the close.
    end=end or (now.date() if now.hour>=16 else (now-timedelta(days=1)).date()).isoformat()
    start=start or (datetime.fromisoformat(end)-timedelta(days=30)).date().isoformat()
    if use_official:
        try:
            provider=connect(runtime)
            calendar=provider.get_trade_days(start,end)
            calendar_source={'kind':'official_api'}
            from .calendar_archive import archive
            calendar_source['sha256'] = archive(runtime, start, end, calendar)
            for symbol in symbols:
                try:
                    raw=provider.get_security_info(symbol)
                    infos[symbol]=raw if isinstance(raw,dict) else vars(raw)
                except Exception:pass
        except Exception as exc:error=type(exc).__name__+': data service/calendar unavailable'
        finally:
            if provider:provider._connection.close()
    else:
        calendar,infos,calendar_source=cached_calendar(runtime,start,end)
        if calendar is None:error='No saved official calendar covers this interval; raw file inspection still available'
    report=inspect(symbols,start,end,calendar,infos,scope=scope,calendar_error=error)
    from .qmt_files import provenance
    report['parser']=provenance();report['calendar_source']=calendar_source
    if not use_official and infos:
        report['current_state']['security_list']='unverified'
        report['metadata_source']='saved experiment metadata; not a current full security list'
    save_report(runtime,report)
    return report


def save_report(runtime,report):
    directory=runtime.root/'data-health';directory.mkdir(parents=True,exist_ok=True)
    temp=directory/(uuid.uuid4().hex+'.tmp')
    temp.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    temp.replace(directory/'latest.json')
