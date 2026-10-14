"""Read-only, scoped QMT file inspection. This is not a market database."""
from __future__ import annotations
from collections import Counter
from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import re
import struct
import uuid

CHINA = timezone(timedelta(hours=8))
DEFAULT_ROOT = Path('D:/国信iQuant策略交易平台')
DEFAULT_SYMBOLS = ['600519.XSHG', '000001.XSHE', '510300.XSHG', '000300.XSHG']


def qmt_roots():
    root = Path(os.environ.get('QUANTRADAR2_QMT_ROOT', str(DEFAULT_ROOT)))
    return [root/'datadir', root/'userdata_mini'/'datadir']


def normalize(symbol):
    if not isinstance(symbol, str) or not re.fullmatch(r'\d{6}\.(XSHG|XSHE|SH|SZ)', symbol):
        raise ValueError('Invalid scoped security')
    return symbol.replace('.XSHG', '.SH').replace('.XSHE', '.SZ')


def daily_records(path):
    """qmt-parser raw layout: 64-byte records, optional 8-byte file trailer.

    Derived preClose/suspension rules are deliberately not used.
    """
    before = path.stat()
    size = before.st_size
    if size % 64 not in (0, 8):
        raise ValueError('Unsupported daily file length')
    rows = []
    with path.open('rb') as stream:
        for _ in range(size//64):
            record = stream.read(64)
            if len(record) != 64: raise ValueError('File changed during inspection')
            stamp = struct.unpack_from('<I', record, 8)[0]
            day = datetime.fromtimestamp(stamp, CHINA).date().isoformat()
            if not '1990-01-01' <= day <= datetime.now(CHINA).date().isoformat():
                raise ValueError('Invalid raw daily timestamp')
            prices = [v/1000 for v in struct.unpack_from('<4I', record, 12)]
            rows.append(dict(date=day, open=prices[0], high=prices[1], low=prices[2], close=prices[3],
                             volume=struct.unpack_from('<I', record, 32)[0],
                             amount=struct.unpack_from('<Q', record, 40)[0]/100,
                             file_pre_close=struct.unpack_from('<I', record, 60)[0]/1000))
    if len({r['date'] for r in rows}) != len(rows) or rows != sorted(rows, key=lambda r:r['date']):
        raise ValueError('Duplicate or unordered daily records')
    after=path.stat()
    if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):
        raise ValueError('QMT file changed during inspection; retry after update completes')
    return rows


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
    size = path.stat().st_size
    if not size or size % 1264:return {'exists':True, 'status':'limited', 'reason':'Empty or unsupported balance-sheet layout'}
    reports, announcements, invalid = [], [], 0
    with path.open('rb') as stream:
        for _ in range(size//1264):
            block=stream.read(1264)
            if len(block)!=1264:raise ValueError('Financial file changed during inspection')
            report, announce=struct.unpack_from('<2q',block)
            try:
                rd=datetime.fromtimestamp(report/1000,CHINA).date().isoformat()
                ad=datetime.fromtimestamp(announce/1000,CHINA).date().isoformat()
                reports.append(rd)
                if not ('1990-01-01' <= rd <= ad <= datetime.now(CHINA).date().isoformat()):invalid+=1
                else:announcements.append(ad)
            except (ValueError,OverflowError,OSError):invalid+=1
    return {'exists':True, 'table':'7001', 'records':size//1264, 'latest_report_period':max(reports) if reports else None,
            'valid_announcement_records':len(announcements), 'invalid_announcement_records':invalid,
            'status':'limited', 'reason':'Field presence checked; historical publication/revision semantics unverified'}


def inspect(symbols, start=None, end=None, calendar=None, infos=None, roots=None, scope='explicit', calendar_error=None):
    symbols=sorted(set(symbols))
    if not symbols or len(symbols)>100:raise ValueError('Specify 1 to 100 research securities')
    for symbol in symbols:normalize(symbol)
    if start and end and start>end:raise ValueError('End precedes start')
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
                needed=[d for d in (calendar or []) if (not start or d>=start) and (not end or d<=end)
                        and (not item['listing_date'] or d>=item['listing_date'])]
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


def connect(runtime):
    from dotenv import dotenv_values
    from .provider import ResearchQmtProvider
    values=dotenv_values(runtime.data_config)
    if not values.get('QMT_SERVER_TOKEN'):raise ValueError('Data service is not configured')
    return ResearchQmtProvider({'host':'127.0.0.1','port':int(values.get('QMT_SERVER_PORT',58621)), 'token':values['QMT_SERVER_TOKEN']})


def check(runtime, symbols=None, start=None, end=None, scope='explicit'):
    provider=None;calendar=None;infos={};error=None
    symbols=symbols or DEFAULT_SYMBOLS
    for symbol in symbols:normalize(symbol)
    now=datetime.now(CHINA)
    # No claim that today's daily bar is complete before the close.
    end=end or (now.date() if now.hour>=16 else (now-timedelta(days=1)).date()).isoformat()
    start=start or (datetime.fromisoformat(end)-timedelta(days=30)).date().isoformat()
    try:
        provider=connect(runtime)
        calendar=provider.get_trade_days(start,end)
        for symbol in symbols:
            try:
                raw=provider.get_security_info(symbol)
                infos[symbol]=raw if isinstance(raw,dict) else vars(raw)
            except Exception:pass
    except Exception as exc:error=type(exc).__name__+': data service/calendar unavailable'
    finally:
        if provider:provider._connection.close()
    report=inspect(symbols,start,end,calendar,infos,scope=scope,calendar_error=error)
    save_report(runtime,report)
    return report


def save_report(runtime,report):
    directory=runtime.root/'data-health';directory.mkdir(parents=True,exist_ok=True)
    temp=directory/(uuid.uuid4().hex+'.tmp')
    temp.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    temp.replace(directory/'latest.json')
