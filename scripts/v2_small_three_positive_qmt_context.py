# coding: utf-8
"""QMT-native data-only probe. No order, broker or subscription calls."""
import json
import time
import traceback
from pathlib import Path

OUT = Path('D:/Projects/QuantDev/QuantRadar2/var/quantradar2/research/small-three-positive/qmt-probe/context')
RECORDS = []


def export(name, fn):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'progress.json').write_text(json.dumps({'stage': name, 'records': RECORDS}), encoding='utf-8')
    try:
        value = fn()
        if hasattr(value, 'to_json'):
            value = json.loads(value.to_json(orient='split'))
        if isinstance(value, dict):
            value = {k: json.loads(v.to_json(orient='split')) if hasattr(v, 'to_json') else v
                     for k, v in value.items()}
        (OUT / (name + '.json')).write_text(json.dumps(value, ensure_ascii=False, default=str), encoding='utf-8')
        RECORDS.append({'name': name, 'status': 'returned'})
    except Exception as error:
        RECORDS.append({'name': name, 'status': 'error', 'error': repr(error), 'traceback': traceback.format_exc()})
    (OUT / 'index.json').write_text(json.dumps(RECORDS, ensure_ascii=False, indent=2), encoding='utf-8')


def init(C):
    for code in ['600599.SH', '000004.SZ', '600381.SH', '000001.SZ']:
        export('st-' + code, lambda: C.get_his_st_data(code))
    for code in ['399317.SZ', '000300.SH']:
        export('historical-index-' + code, lambda: C.get_his_index_data(code))
    for day in ['20190102', '20220104', '20251231']:
        stamp = int(time.mktime(time.strptime(day, '%Y%m%d')) * 1000)
        export('members-' + day, lambda: C.get_sector('399317.SZ', stamp))
    fields = ['CAPITALSTRUCTURE.total_capital', 'CAPITALSTRUCTURE.m_anntime',
              'CAPITALSTRUCTURE.m_timetag', 'ASHAREBALANCESHEET.tot_shrhldr_eqy_excl_min_int',
              'ASHAREINCOME.revenue_inc', 'ASHAREINCOME.m_anntime', 'ASHAREINCOME.m_timetag',
              'ASHARECASHFLOW.net_cash_flows_oper_act', 'PERSHAREINDEX.adjusted_earnings_per_share',
              'PERSHAREINDEX.du_return_on_equity', 'PERSHAREINDEX.m_anntime', 'PERSHAREINDEX.m_timetag']
    for report_type in ['announce_time', 'report_time']:
        export('financial-' + report_type,
               lambda: C.get_financial_data(fields, ['600381.SH'], '20180901', '20190510', report_type))
    for symbol in ['600381.SH', '511220.SH']:
        for day in ['20190102', '20251231']:
            export('download-' + symbol + '-' + day,
                   lambda: download_history_data(symbol, '1m', day + '093000', day + '094000'))
            export('minute-' + symbol + '-' + day,
                   lambda: C.get_market_data_ex(['open', 'high', 'low', 'close', 'volume', 'amount', 'suspendFlag'],
                           [symbol], period='1m', start_time=day+'093000', end_time=day+'094000',
                           count=-1, dividend_type='none', fill_data=False, subscribe=False))
    (OUT / 'done.json').write_text(json.dumps({'status': 'complete', 'records': RECORDS}), encoding='utf-8')
    print('QR_SMALL_THREE_POSITIVE_DATA_PROBE_COMPLETE')


def handlebar(C):
    pass
