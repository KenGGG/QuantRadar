# coding: utf-8
"""Read-only native QMT historical membership probe; no orders or subscriptions.

Load in QMT Python strategy editor and run init once. Output stays in QuantRadar.
"""
import json
import time
from pathlib import Path
OUTPUT=Path('D:/Projects/QuantDev/QuantRadar2/var/kronos/qmt-native-membership.json')
OUTPUT.with_name('qmt-probe-loaded.json').write_text(json.dumps({'stage':'module_loaded'}),encoding='utf-8')


def init(ContextInfo):
    records=[]
    OUTPUT.write_text(json.dumps({'stage':'init_started','records':records}),encoding='utf-8')
    for day in ['2014-10-17','2020-01-02','2024-12-31']:
        stamp=int(time.mktime(time.strptime(day,'%Y-%m-%d'))*1000)
        for method,arg in [('get_sector','000852.SH'),('get_stock_list_in_sector','中证1000')]:
            OUTPUT.write_text(json.dumps({'stage':'querying','date':day,'method':method,'records':records},ensure_ascii=False),encoding='utf-8')
            try:
                values=getattr(ContextInfo,method)(arg,stamp)
                row=dict(date=day,method=method,timestamp_ms=stamp,values=list(values or []))
            except Exception as error:
                row=dict(date=day,method=method,error=type(error).__name__+': '+str(error))
            records.append(row)
            OUTPUT.write_text(json.dumps({'stage':'query_returned','records':records},ensure_ascii=False),encoding='utf-8')
    OUTPUT.parent.mkdir(parents=True,exist_ok=True)
    OUTPUT.write_text(json.dumps(dict(source='QMT native ContextInfo; explicit historical milliseconds',
        read_only=True,records=records),ensure_ascii=False,indent=2),encoding='utf-8')
    print('KRONOS_READONLY_MEMBERSHIP_DONE '+str(OUTPUT))


def handlebar(ContextInfo):
    pass
