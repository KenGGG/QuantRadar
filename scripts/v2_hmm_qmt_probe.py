"""Bounded data-only requests against the existing BigQMT research RPC."""
import hashlib
import json
from pathlib import Path
import sys
import time
from datetime import datetime

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'var/quantradar2/research/hmm-papers/qmt-probe'
QMT = Path('D:/国信iQuant策略交易平台')


def main():
    global OUT
    supplement = '--supplement' in sys.argv
    native_calendar = '--native-calendar' in sys.argv
    if supplement:
        OUT = OUT.parent / 'qmt-supplement'
    if native_calendar:
        OUT = OUT.parent / 'native-calendar'
    import pandas  # Load modern pandas before adding the vendor transport.
    sys.path.append(str(QMT / 'bin.x64/Lib/site-packages'))
    from qmt_api.net.RPCClient import RPCClient
    OUT.mkdir(parents=True, exist_ok=True)
    records = []

    def query(name, fn, params):
        client = None
        row = {'name': name, 'function': fn, 'params': params}
        started = time.monotonic()
        try:
            client = RPCClient('127.0.0.1', 58600, timeout=12)
            value = client.request(fn, params)
            raw = json.dumps(value, ensure_ascii=False, default=str).encode('utf-8')
            (OUT / (name + '.json')).write_bytes(raw)
            row.update(status='returned', sha256=hashlib.sha256(raw).hexdigest(),
                       bytes=len(raw), keys=list(value)[:20] if isinstance(value, dict) else None)
        except Exception as error:
            row.update(status='error', error=type(error).__name__ + ': ' + str(error))
        finally:
            if client is not None:
                client.socket.close()
        row['seconds'] = time.monotonic() - started
        records.append(row)
        (OUT / 'index.json').write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps({'name': name, 'status': row['status'], 'bytes': row.get('bytes')}), flush=True)

    if native_calendar:
        query('calendar', 'getTradingDates', {'stockCode': '000001.SH', 'startDate': '20060101',
            'endDate': '20180901', 'count': 10000, 'period': '1d'})
        return
    if supplement:
        query('missing-capital', 'getFinancialData', {
            'fieldList': ['CAPITALSTRUCTURE.total_capital', 'CAPITALSTRUCTURE.circulating_capital',
                          'CAPITALSTRUCTURE.m_timetag', 'CAPITALSTRUCTURE.m_anntime'],
            'stockList': ['000022.SZ', '000043.SZ'], 'startDate': '20060101', 'endDate': '20180815',
            'reportType': 'announce_time'})
        for day in ['20070201', '20180815']:
            stamp = int(datetime.fromisoformat(day[:4]+'-'+day[4:6]+'-'+day[6:]+'T00:00:00+08:00').timestamp()*1000)
            query('industry-exact-' + day, 'getStockListInSector', {'sectorName': 'SW1银行', 'realtime': stamp})
        query('industry-exact-name', 'getIndustry', {'industryName': 'SW1银行'})
        (OUT / 'done.json').write_text(json.dumps({'status': 'complete', 'calls': len(records)}), encoding='utf-8')
        return
    for market in ['SH', 'SZ']:
        query('calendar-' + market, 'getTradingDates', {'stockCode': '000001.' + market,
              'startDate': '20050101', 'endDate': '20180815', 'count': 10000, 'period': '1d'})
    for day in ['20070201', '20180815']:
        stamp = int(datetime.fromisoformat(day[:4]+'-'+day[4:6]+'-'+day[6:]+'T00:00:00+08:00').timestamp()*1000)
        query('members-' + day, 'getSector', {'sectorCode': '000905.SH', 'realtime': stamp})
        query('sw1-bank-' + day, 'getStockListInSector', {'sectorName': '申万银行', 'realtime': stamp})
    query('industry-bank', 'getIndustry', {'industryName': '银行'})
    query('float-capital-sample', 'getFinancialData', {
        'fieldList': ['CAPITALSTRUCTURE.total_capital', 'CAPITALSTRUCTURE.circulating_capital',
                      'CAPITALSTRUCTURE.free_float_capital', 'CAPITALSTRUCTURE.m_timetag',
                      'CAPITALSTRUCTURE.m_anntime'],
        'stockList': ['600000.SH', '000001.SZ'], 'startDate': '20060101', 'endDate': '20071231',
        'reportType': 'announce_time'})
    query('daily-fields-sample', 'getMarketData', {'fields': ['open', 'high', 'low', 'close',
        'volume', 'amount', 'suspendFlag', 'turnoverRate'], 'stockCodes': ['600000.SH'],
        'startTime': '20070201', 'endTime': '20070209', 'period': '1d', 'dividendType': 'none', 'count': -1})
    # Existing QMT DF market can contain overseas indices. Query exact candidates,
    # retaining empty/unsupported responses without inventing a supported code.
    for code in ['SPX.DF', 'SP500.DF', 'SPX.GI']:
        query('instrument-' + code, 'getInstrumentDetail', {'strOptionCode': code})
    (OUT / 'done.json').write_text(json.dumps({'status': 'complete', 'calls': len(records)}), encoding='utf-8')


if __name__ == '__main__':
    main()
