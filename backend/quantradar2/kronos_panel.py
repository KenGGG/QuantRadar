"""Local QMT corporate-action reconstruction for frozen Kronos stock panels."""
from datetime import date
import numpy as np
import pandas as pd


def adjust_stock(raw, events, start, end, reference):
    """Use local event facts, actual prior quote, tick rounding and fixed anchor.

    This deliberately ignores the legacy DB's placeholder adjust_factor slot.
    Raw volume is lots for A shares; raw amount uses the parser's /100 scale.
    """
    from bullet_trade.data.qmt_adjustment import adjust_bars
    frame=raw.copy()
    if 'date' not in frame:raise ValueError('Missing date')
    frame.index=pd.to_datetime(frame.pop('date'))
    if frame.index.has_duplicates or not frame.index.is_monotonic_increasing:
        raise ValueError('Unordered or duplicate stock quotes')
    if not start<=end<=reference:raise ValueError('Invalid split/anchor dates')
    lower=min(pd.Timestamp(start),pd.Timestamp(reference))
    upper=max(pd.Timestamp(end),pd.Timestamp(reference))
    facts=[];seen=set()
    for event in sorted(events,key=lambda row:row['date']):
        stamp=pd.Timestamp(event['date'])
        if not lower<stamp<=upper:continue
        if event['date'] in seen:raise ValueError('Duplicate corporate action')
        seen.add(event['date'])
        previous=frame[(frame.index<stamp)&(frame.close>0)&(frame.volume>0)]
        if previous.empty:raise ValueError('Missing actual pre-action quote')
        facts.append(dict(date=event['date'],cash_per_share=float(event['interest']),
            gift=float(event['stock_bonus']),transfer=float(event['stock_gift']),rights=float(event['allot_num']),
            rights_price=float(event['allot_price']),share_reform=bool(event['gugai']),
            previous_close=float(previous.close.iloc[-1]),previous_close_date=str(previous.index[-1].date())))
    selected=frame.loc[start:end,['open','high','low','close','volume','amount']].copy()
    if selected.empty:raise ValueError('No quotes in requested split')
    values=selected.to_numpy(dtype=float)
    if not np.isfinite(values).all() or (selected[['open','high','low','close']]<=0).any().any():
        raise ValueError('Invalid raw stock quote')
    selected.volume=selected.volume*100
    selected.amount=selected.amount*100
    adjusted=adjust_bars(selected,facts,fq='pre',price_decimals=2,reference_date=reference,
        event_coverage_start=start,event_coverage_end=reference,events_complete=True,include_factor=True)
    adjusted.index.name='date'
    return adjusted.reset_index(),facts


def eligible_endpoints(frame, intervals, window=256):
    """Membership is checked at a sample's last timestamp, not with future lists."""
    days=frame.date.astype(str).str[:10].to_numpy()
    valid=np.zeros(len(frame),dtype=bool)
    for lower,upper in intervals:valid|=(days>=lower)&(days<=upper)
    return np.flatnonzero(valid & (np.arange(len(frame))>=window-1)).tolist()


def read_historical_membership(path):
    """Decode QMT's versioned dataapi_file header plus GB18030 JSON payload."""
    import json
    from pathlib import Path
    content=Path(path).read_bytes()
    offset=content.find(b'{"colName"')
    if offset<0:raise ValueError('Historical membership payload missing')
    document,consumed=json.JSONDecoder().raw_decode(content[offset:].decode('gb18030'))
    if document.get('colName')!=['tradingcode','market',['indate','outdate']]:
        raise ValueError('Unsupported membership schema')
    rows=[]
    for code,market,intervals in document['lineValue']:
        if not isinstance(code,str) or len(code)!=6 or not code.isdigit() or market not in ['SH','SZ']:
            raise ValueError('Invalid historical constituent')
        previous=None
        for begin,end in intervals:
            start=pd.to_datetime(str(begin),format='%Y%m%d').strftime('%Y-%m-%d')
            stop=pd.to_datetime(str(end),format='%Y%m%d').strftime('%Y-%m-%d') if end else '2099-12-31'
            if start>=stop or (previous is not None and start<previous):raise ValueError('Invalid membership interval')
            previous=stop
            rows.append(dict(symbol=code+'.'+market,start=start,end_exclusive=stop))
    frame=pd.DataFrame(rows)
    if frame.duplicated().any():raise ValueError('Duplicate membership interval')
    return frame,dict(payload_offset=offset,columns=document['colName'],securities=len(document['lineValue']))
