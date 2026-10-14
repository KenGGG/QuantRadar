# coding: utf-8
"""Load this script in the QMT strategy editor and run init once.

Only ContextInfo.get_market_data_ex is called: no orders, subscriptions,
download_history_data or modifications of QMT files. Output lives in QuantRadar.
Compatible with QMT Python 3.6. This script is evidence export, not a strategy.
"""
import json
from pathlib import Path

EVIDENCE=Path('D:/Projects/QuantDev/QuantRadar2/var/quantradar2/data-health/validation')


def init(ContextInfo):
    request=json.loads((EVIDENCE/'context-request.json').read_text(encoding='utf-8'))
    values={}
    for fq in ['none','front']:
        data=ContextInfo.get_market_data_ex(['open','high','low','close','volume','amount'],request['securities'],
            period='1d',start_time=request['start'].replace('-',''),end_time=request['end'].replace('-',''),
            count=-1,dividend_type=fq,fill_data=False,subscribe=False)
        # The official QMT context returns symbol -> DataFrame.
        import pandas as pd
        tables={field:pd.DataFrame({symbol:frame[field] for symbol,frame in data.items() if field in frame}).T
                for field in ['open','high','low','close','volume','amount']}
        values[fq]={field:json.loads(frame.to_json(orient='split',date_format='iso')) for field,frame in tables.items()}
    (EVIDENCE/'context-official.json').write_text(json.dumps({'status':'observed',
        'source':'QMT ContextInfo.get_market_data_ex','fill_data':False,'request':request,'values':values},ensure_ascii=False),encoding='utf-8')


def handlebar(ContextInfo):
    pass
