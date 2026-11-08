"""Read-only evidence intake for the original Gyron strategy. No broker calls.

The existing QMT research RPC and pinned file parser are used directly; current
index constituents are never promoted to historical constituents.
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
QMT = Path('D:/国信iQuant策略交易平台')
OUT = ROOT / 'var/quantradar2/research/small-three-positive/qmt-probe'


def dump(path, value):
    # RPC uses IEEE NaN for missing financials. Preserve missingness as JSON null
    # and distinguish it from transport errors; never coerce it to zero.
    def clean(item):
        if isinstance(item, float) and not math.isfinite(item):
            return None
        if isinstance(item, dict):
            return {k: clean(v) for k, v in item.items()}
        if isinstance(item, (list, tuple)):
            return [clean(v) for v in item]
        return item
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(clean(value), ensure_ascii=False, indent=2,
                               allow_nan=False, default=str), encoding='utf-8')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def file_probe():
    from quantradar2.qmt_files import read_file
    result = {'source': str(QMT), 'financial': [], 'weight': [], 'prices': []}
    for name in ['sectorChange.txt', 'sectorWeightData.txt']:
        path = QMT / 'datadir/Weight' / name
        entry = {'path': str(path), 'exists': path.is_file()}
        if path.is_file():
            text = path.read_text(encoding='gb18030', errors='replace')
            lines = text.splitlines()
            entry.update(sha256=digest(path), bytes=path.stat().st_size,
                         index_prefixes=[line.split(';')[0] for line in lines],
                         target_lines=[line for line in lines if line.startswith(('399317.', 'SZ399317;'))])
        result['weight'].append(entry)
    for symbol in ['000001.SZ', '600519.SH', '600381.SH']:
        code, market = symbol.split('.')
        for table in range(7001, 7009):
            path = QMT / 'datadir/Finance' / market / '86400' / f'{code}_{table}.DAT'
            entry = {'symbol': symbol, 'table': table, 'path': str(path), 'exists': path.is_file()}
            if path.is_file():
                before = digest(path)
                try:
                    rows = read_file(path, 'finance')
                    dump(OUT / 'files' / f'{code}_{table}.json', rows)
                    reports = [r['report_date'][:10] for r in rows]
                    announces = [r['announce_date'][:10] for r in rows]
                    entry.update(rows=len(rows), first_report=min(reports) if rows else None,
                                 last_report=max(reports) if rows else None,
                                 first_announcement=min(announces) if rows else None,
                                 invalid_announcement_rows=sum(a < r or a > '2026-11-08'
                                                               for a, r in zip(announces, reports)),
                                 sample=rows[:1], sha256=before,
                                 unchanged_during_read=before == digest(path))
                except Exception as error:
                    entry['error'] = type(error).__name__ + ': ' + str(error)
            result['financial'].append(entry)
    for symbol in ['399317.SZ', '000300.SH', '511220.SH', '518880.SH', '513500.SH', '600381.SH']:
        code, market = symbol.split('.')
        for operation, folder in [('daily', '86400'), ('minute', '60')]:
            path = QMT / 'datadir' / market / folder / f'{code}.DAT'
            entry = {'symbol': symbol, 'operation': operation, 'path': str(path), 'exists': path.is_file()}
            if path.is_file():
                try:
                    rows = read_file(path, operation)
                    subset = [r for r in rows if '2019-01-01' <= r['date'] <= '2025-12-31']
                    at0935 = [r for r in subset if r['time'][11:16] == '09:35']
                    entry.update(rows=len(rows), first=rows[0]['time'] if rows else None,
                                 last=rows[-1]['time'] if rows else None, study_rows=len(subset),
                                 study_0935_rows=len(at0935), sha256=digest(path))
                    if operation == 'daily':
                        dump(OUT / 'files' / f'{code}-daily.json', subset)
                    else:
                        dump(OUT / 'files' / f'{code}-0935.json', at0935)
                except Exception as error:
                    entry['error'] = type(error).__name__ + ': ' + str(error)
            result['prices'].append(entry)
    dump(OUT / 'file-inventory.json', result)
    print(json.dumps({'file_probe': 'complete', 'financial_files': sum(r['exists'] for r in result['financial']),
                      'weight_targets': [len(r.get('target_lines', [])) for r in result['weight']]}))


def rpc_probe():
    # Load pandas before appending the Python 3.6 vendor directory. Only the
    # vendor's pure-Python BSON/RPC transport is imported from that directory.
    import pandas  # noqa: F401
    sys.path.append(str(QMT / 'bin.x64/Lib/site-packages'))
    from qmt_api.net.RPCClient import RPCClient
    calls = []

    def query(label, func, params):
        started = time.monotonic()
        row = {'label': label, 'function': func, 'params': params}
        client = None
        try:
            client = RPCClient('127.0.0.1', 58600, timeout=15)
            value = client.request(func, params)
            dump(OUT / 'rpc' / (label + '.json'), value)
            row.update(status='returned', response_file=label + '.json',
                       response_type=type(value).__name__,
                       response_keys=list(value)[:20] if isinstance(value, dict) else None)
        except Exception as error:
            row.update(status='error', error=type(error).__name__ + ': ' + str(error))
        finally:
            if client is not None:
                client.socket.close()
        row['seconds'] = round(time.monotonic() - started, 3)
        calls.append(row)
        dump(OUT / 'rpc-index.json', calls)
        print(json.dumps(row, ensure_ascii=False), flush=True)

    for day in ['2019-01-02', '2022-01-04', '2025-12-31', '2026-11-06']:
        stamp = int(datetime.fromisoformat(day + 'T00:00:00+08:00').timestamp() * 1000)
        query('sector-' + day, 'getSector', {'sectorCode': '399317.SZ', 'realtime': stamp})
        query('stock-list-' + day, 'getStockListInSector', {'sectorName': '国证A指', 'realtime': stamp})
    fields = ['CAPITALSTRUCTURE.total_capital', 'ASHAREBALANCESHEET.total_equity_attribto_pal',
              'ASHAREINCOME.net_profit_excl_min_int_inc', 'ASHARECASHFLOW.net_cash_flows_oper_act',
              'ASHAREINCOME.revenue', 'PERSHAREINDEX.s_fa_deductedprofit',
              'PERSHAREINDEX.s_fa_roe_deducted']
    for report_type in ['announce_time', 'report_time']:
        for day in ['20190102', '20190429', '20190430', '20251231']:
            query('finance-' + report_type + '-' + day, 'getFinancialData',
                  {'fieldList': fields, 'stockList': ['600381.SH', '000001.SZ'],
                   'startDate': day, 'endDate': day, 'reportType': report_type})
    for symbol in ['600381.SH', '511220.SH']:
        query('minute-' + symbol, 'getMarketData', {'fields': ['open', 'high', 'low', 'close', 'volume', 'amount'],
              'stockCodes': [symbol], 'startTime': '20190102093000', 'endTime': '20190102094000',
              'period': '1m', 'dividendType': 'none', 'count': -1})
    actual_fields = ['CAPITALSTRUCTURE.total_capital', 'CAPITALSTRUCTURE.m_anntime',
                     'CAPITALSTRUCTURE.m_timetag', 'ASHAREBALANCESHEET.tot_shrhldr_eqy_excl_min_int',
                     'ASHAREINCOME.revenue_inc', 'ASHAREINCOME.m_anntime', 'ASHAREINCOME.m_timetag',
                     'ASHARECASHFLOW.net_cash_flows_oper_act', 'PERSHAREINDEX.adjusted_earnings_per_share',
                     'PERSHAREINDEX.du_return_on_equity', 'PERSHAREINDEX.m_anntime', 'PERSHAREINDEX.m_timetag']
    query('finance-official-fields', 'getFinancialData', {'fieldList': actual_fields,
          'stockList': ['600381.SH', '600519.SH', '000001.SZ'], 'startDate': '20180901',
          'endDate': '20190510', 'reportType': 'announce_time'})
    query('factor-samples', 'getFactorData', {'fieldList': ['总市值', '市净率', '扣非roe',
          '迟经营活动产生的现金流量净额比主营业务收入'], 'stockList': ['600381.SH', '000001.SZ'],
          'startDate': '20190102', 'endDate': '20251231'})
    query('calendar-2019-2025', 'getTradingDates', {'stockCode': '000001.SH',
          'startDate': '20190101', 'endDate': '20251231', 'count': 3000, 'period': '1d'})


def gateway_probe():
    from quantradar2.data_health import connect
    from quantradar2.runtime import Runtime
    provider = connect(Runtime.from_env())
    records = []
    try:
        for symbol in ['511220.XSHG', '600381.XSHG']:
            for day in ['2019-01-02', '2025-12-31']:
                row = {'symbol': symbol, 'day': day}
                params = {'security': symbol, 'frequency': '1m',
                          'start': day + ' 09:30:00', 'end': day + ' 09:40:00'}
                try:
                    row['download'] = provider._connection.request('data.ensure_cache', params, timeout=45)
                    frame = provider.get_price(symbol, start_date=params['start'], end_date=params['end'],
                            frequency='1m', fields=['open', 'high', 'low', 'close', 'volume', 'money', 'paused'],
                            fq='none', skip_paused=False)
                    filename = symbol + '-' + day + '.json'
                    dump(OUT / 'gateway' / filename, json.loads(frame.to_json(orient='split', date_format='iso')))
                    row.update(rows=len(frame), columns=list(frame.columns), response_file=filename)
                except Exception as error:
                    row['error'] = type(error).__name__ + ': ' + str(error)
                records.append(row)
                dump(OUT / 'gateway-index.json', records)
                print(json.dumps(row, ensure_ascii=False), flush=True)
    finally:
        provider._connection.close()


def history_snapshot():
    from quantradar2.qmt_history import IndexHistory, StHistory
    index_file = QMT / 'data/SH_XXXXXX_2012_86400000.csv'
    st_file = QMT / 'data/SH_XXXXXX_2011_86400000.csv'
    index = IndexHistory.from_file(index_file, '399317.SZ')
    st = StHistory.from_file(st_file)
    destination = OUT / 'historical-state'
    destination.mkdir(parents=True, exist_ok=True)
    with (destination / '399317-transitions.csv').open('w', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream)
        for day, symbol, action in index.events:
            writer.writerow([index.index, symbol, day, action])
    with (destination / 'st-transitions.csv').open('w', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream)
        for symbol, series in sorted(st._by_symbol.items()):
            for day, flag in series:
                writer.writerow([symbol, symbol, day, flag])
    calendar = json.loads((OUT / 'rpc/calendar-2019-2025.json').read_text(encoding='utf-8'))['result']
    days = [str(day).replace('-', '')[:8] for day in calendar]
    # Date parsing in members/status rejects malformed or out-of-order coverage.
    if not days or days != sorted(set(days)) or days[0] < '20190101' or days[-1] > '20251231':
        raise ValueError('Invalid QMT official trading calendar')
    counts = []
    for day in days:
        members = index.members(day)
        counts.append({'date': day, 'members': len(members),
                       'non_st_members': sum(not st.is_st(code, day) for code in members)})
    with (destination / 'daily-universe-counts.csv').open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=['date', 'members', 'non_st_members'])
        writer.writeheader(); writer.writerows(counts)
    # Reopen the frozen transitions, not the live QMT source, for parity.
    frozen_index = IndexHistory.from_file(destination / '399317-transitions.csv', index.index)
    frozen_st = StHistory.from_file(destination / 'st-transitions.csv')
    for day in days:
        members = index.members(day)
        if members != frozen_index.members(day) or any(
                st.status(code, day) != frozen_st.status(code, day) for code in members):
            raise ValueError('Frozen historical state replay mismatch')
    if digest(index_file) != index.source['sha256'] or digest(st_file) != st.source['sha256']:
        raise ValueError('Live source changed during historical snapshot')
    manifest = {'index_source': index.source, 'st_source': st.source,
                'index': index.index, 'index_transitions': len(index.events),
                'st_transitions': sum(map(len, st._by_symbol.values())), 'st_symbols': len(st._by_symbol),
                'trading_days': len(days), 'first': counts[0], 'last': counts[-1],
                'frozen_replay': 'all study dates and historical member ST states match',
                'effective_dates': 'inclusive start; transition ends preceding state exclusively',
                'files': {p.name: digest(p) for p in sorted(destination.glob('*.csv'))},
                'scope': 'Historical state evidence only; financial and execution eligibility unchanged'}
    dump(destination / 'manifest.json', manifest)
    print(json.dumps(manifest, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=['files', 'rpc', 'gateway', 'history'])
    args = parser.parse_args()
    if args.mode == 'files':
        file_probe()
    elif args.mode == 'rpc':
        rpc_probe()
    elif args.mode == 'gateway':
        gateway_probe()
    else:
        history_snapshot()
