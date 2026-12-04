"""Recover only the missing HMM study inputs from the existing QMT RPC."""
import json
from pathlib import Path
import sys
from datetime import datetime
import hashlib
import time

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
QMT = Path('D:/国信iQuant策略交易平台')
OUT = ROOT / 'var/quantradar2/research/hmm-papers/recovery'


def main():
    sys.path.append(str(QMT / 'bin.x64/Lib/site-packages'))
    from qmt_api.net.RPCClient import RPCClient
    manifest = json.loads((OUT.parent / 'intake/manifest.json').read_text(encoding='utf-8'))
    OUT.mkdir(parents=True, exist_ok=True)
    records = []
    tasks = [('calendar-SZ-index', 'getTradingDates', {'stockCode': '399001.SZ',
        'startDate': '20050101', 'endDate': '20180815', 'count': 10000, 'period': '1d'})]
    for symbol in manifest['summary']['missing_daily']:
        tasks.append((symbol, 'getMarketData', {'fields': ['open', 'high', 'low', 'close', 'volume', 'amount'],
            'stockCodes': [symbol], 'startTime': '20060101', 'endTime': '20180815',
            'period': '1d', 'dividendType': 'none', 'count': -1}))
    for name, fn, params in tasks:
        row = {'name': name, 'function': fn, 'params': params}
        path = OUT / (name + '.json')
        client = None
        try:
            if path.exists():
                value = json.loads(path.read_text(encoding='utf-8'))
                row['reused'] = True
            else:
                client = RPCClient('127.0.0.1', 58600, timeout=25)
                value = client.request(fn, params)
                path.write_text(json.dumps(value, ensure_ascii=False, default=str), encoding='utf-8')
            row.update(status='returned', sha256=hashlib.sha256(path.read_bytes()).hexdigest())
            if fn == 'getMarketData':
                result = value.get('result', [])
                series = result[1] if len(result) == 2 and result[0] == name else []
                quotes = []
                for i in range(0, len(series), 2):
                    day = str(series[i])
                    fields = series[i+1]
                    quote = dict(zip(fields[::2], fields[1::2]))
                    quote['date'] = datetime.strptime(day[:8], '%Y%m%d').date().isoformat()
                    quotes.append(quote)
                frame = pd.DataFrame(quotes)
                if not frame.empty:
                    if frame.date.duplicated().any() or not frame.date.is_monotonic_increasing:
                        raise ValueError('Duplicate/unordered RPC prices')
                    frame.to_csv(OUT / (name + '.csv'), index=False, lineterminator='\n')
                    row.update(rows=len(frame), first=frame.date.iloc[0], last=frame.date.iloc[-1])
                else:
                    row.update(rows=0, status='empty')
        except Exception as error:
            row.update(status='error', error=type(error).__name__ + ': ' + str(error))
        finally:
            if client is not None:
                client.socket.close()
        records.append(row)
        (OUT / 'index.json').write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps({'name': name, 'status': row['status'], 'rows': row.get('rows')}), flush=True)


if __name__ == '__main__':
    main()
