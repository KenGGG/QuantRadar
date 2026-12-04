# coding: utf-8
"""Run with the installed QMT Python 3.6; data queries/downloads only."""
import sys
sys.dont_write_bytecode = True
import json
from pathlib import Path
import time
import traceback

MODERN = '--modern' in sys.argv
OUT = Path('D:/Projects/QuantDev/QuantRadar2/var/quantradar2/research/small-three-positive/qmt-probe') / ('sdk-modern' if MODERN else 'sdk')
OUT.mkdir(parents=True, exist_ok=True)
RESULTS = []


def dump(name, value):
    (OUT / (name + '.json')).write_text(json.dumps(value, ensure_ascii=False,
                                                 indent=2, default=str), encoding='utf-8')


def record(name, fn):
    dump('progress', {'stage': name, 'started_at': time.time(), 'results': RESULTS})
    started = time.time()
    try:
        value = fn()
        if hasattr(value, 'to_json'):
            value = json.loads(value.to_json(orient='split'))
        if isinstance(value, dict):
            value = {k: json.loads(v.to_json(orient='split')) if hasattr(v, 'to_json') else v
                     for k, v in value.items()}
        dump(name, value)
        RESULTS.append({'name': name, 'status': 'returned', 'seconds': time.time() - started})
    except Exception as error:
        RESULTS.append({'name': name, 'status': 'error', 'error': repr(error),
                        'traceback': traceback.format_exc(), 'seconds': time.time() - started})
    dump('index', RESULTS)


try:
    dump('progress', {'stage': 'import_xtdata'})
    from xtquant import xtdata
    dump('progress', {'stage': 'xtdata_loaded', 'module': xtdata.__file__})
    if MODERN:
        xtdata.enable_hello = False
        record('connect', lambda: str(xtdata.connect('127.0.0.1', 58610)))
        record('data-dir', lambda: xtdata.get_data_dir())
        record('authorized-markets', lambda: xtdata.get_authorized_market_list())
        record('download-st', lambda: xtdata.download_his_st_data())
        for symbol in ['600599.SH', '000004.SZ', '600381.SH', '000001.SZ']:
            record('st-' + symbol, lambda: xtdata.get_his_st_data(symbol))
        record('periods', lambda: xtdata.get_period_list())
        for day in ['20190102', '20220104', '20251231']:
            stamp = int(time.mktime(time.strptime(day, '%Y%m%d')) * 1000)
            record('members-' + day, lambda: xtdata.get_stock_list_in_sector('国证A指', stamp))
    record('index-weight', lambda: xtdata.get_index_weight('399317.SZ'))
    for symbol in ['600381.SH', '511220.SH']:
        for day in ['20190102', '20251231']:
            record('download-' + symbol + '-' + day,
                   lambda: xtdata.download_history_data(symbol, '1m', day + '093000', day + '094000'))
            record('minute-' + symbol + '-' + day,
                   lambda: xtdata.get_market_data(['open', 'high', 'low', 'close', 'volume', 'amount'],
                                                 [symbol], '1m', day + '093000', day + '094000', -1,
                                                 'none', False))
    dump('done', {'status': 'complete', 'results': RESULTS})
except BaseException as error:
    dump('done', {'status': 'error', 'error': repr(error), 'traceback': traceback.format_exc()})
