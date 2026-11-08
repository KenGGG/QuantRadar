"""Freeze the two HMM papers' local Big QMT inputs, without broker calls.

Coverage is evidence, not an assertion that the authors' Wind data or conventions
have been recovered. Missing daily records are not filled with synthetic quotes.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
from datetime import datetime, timezone, timedelta

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from quantradar2.kronos_panel import read_historical_membership
from quantradar2.qmt_files import StreamReader, read_file, provenance
from quantradar2.qmt_history import StHistory

QMT = Path('D:/国信iQuant策略交易平台')
OUT = ROOT / 'var/quantradar2/research/hmm-papers/intake'


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2,
                              allow_nan=False, default=str) + '\n', encoding='utf-8')


def freeze(path, destination):
    raw = path.read_bytes()
    identity = hashlib.sha256(raw).hexdigest()
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(raw)
    if digest(path) != identity or digest(destination) != identity:
        raise ValueError('Source changed while freezing: ' + str(path))
    return {'source': str(path), 'sha256': identity, 'bytes': len(raw),
            'snapshot': str(destination.relative_to(OUT))}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    if (OUT / 'manifest.json').exists():
        raise SystemExit('Frozen intake exists; retain it and use a new output for a new capture')
    report = {'schema': 1, 'created_at': datetime.now(timezone.utc).isoformat(),
              'source': 'existing BigQMT local files; no download or broker calls',
              'parser': provenance(), 'prices': [], 'stock_coverage': [], 'gaps': []}
    for symbol, start, end in [('000300.SH', '2005-01-01', '2016-12-31'),
                                ('510300.SH', '2014-01-01', '2016-12-31'),
                                ('000905.SH', '2007-02-01', '2018-08-15')]:
        code, market = symbol.split('.')
        source = QMT / 'datadir' / market / '86400' / (code + '.DAT')
        row = {'symbol': symbol, 'start': start, 'end': end, 'exists': source.is_file()}
        if source.is_file():
            row.update(freeze(source, OUT / 'raw/prices' / (symbol + '.DAT')))
            frame = pd.DataFrame(read_file(source))
            frame = frame[(frame.date >= start) & (frame.date <= end)]
            bad = frame[(frame[['open', 'high', 'low', 'close']] <= 0).any(axis=1) |
                        (frame.high < frame[['open', 'close', 'low']].max(axis=1)) |
                        (frame.low > frame[['open', 'close', 'high']].min(axis=1))]
            frame.to_csv(OUT / (symbol + '.csv'), index=False, lineterminator='\n')
            row.update(rows=len(frame), first=frame.date.min(), last=frame.date.max(),
                       invalid_ohlc_dates=bad.date.tolist(),
                       zero_volume_dates=frame.loc[frame.volume <= 0, 'date'].tolist(),
                       calendar_qualified=False)
        report['prices'].append(row)
    source = QMT / 'bin.x64/dataapi_file/上证行情/财务数据/成分历史/000905.txt.0'
    report['membership'] = freeze(source, OUT / 'raw/000905-membership.bin')
    members, info = read_historical_membership(source)
    report['membership']['schema'] = info
    members.to_csv(OUT / 'membership.csv', index=False, lineterminator='\n')
    calendar = pd.read_csv(OUT / '000300.SH.csv').date.tolist()
    # CSI300's actual daily timestamps provide a cross-index comparison, not an
    # independent official exchange calendar qualification.
    days = [d for d in calendar if '2007-02-01' <= d <= '2018-08-15']
    days += pd.read_csv(OUT / '000905.SH.csv').query('date > "2016-12-31"').date.tolist()
    counts = [{'date': day, 'members': int(((members.start <= day) &
               (members.end_exclusive > day)).sum())} for day in sorted(set(days))]
    pd.DataFrame(counts).to_csv(OUT / 'membership-counts.csv', index=False)
    report['membership'].update(first=members.start.min(),
        count_range=[min(r['members'] for r in counts), max(r['members'] for r in counts)],
        checkpoints={d: int(((members.start <= d) & (members.end_exclusive > d)).sum())
                     for d in ['2007-02-01', '2010-01-04', '2018-08-15']},
        historical_revision_vintage='capture time; original author vintage unavailable')
    eligible = members[(members.start <= '2018-08-15') & (members.end_exclusive > '2007-02-01')]
    symbols = sorted(set(eligible.symbol))
    st_source = QMT / 'data/SH_XXXXXX_2011_86400000.csv'
    report['st'] = freeze(st_source, OUT / 'raw/st-transitions.csv')
    st = StHistory.from_file(st_source)
    report['st'].update(symbols_with_events=len(st._by_symbol),
        first=min(d for series in st._by_symbol.values() for d, flag in series),
        caveat='No-event-before-date means non-ST in existing parser; completeness needs independent checks')
    china = timezone(timedelta(hours=8))
    with StreamReader() as reader:
        for i, symbol in enumerate(symbols):
            code, market = symbol.split('.')
            row = {'symbol': symbol}
            path = QMT / 'datadir' / market / '86400' / (code + '.DAT')
            row['price_exists'] = path.is_file()
            intervals = eligible[eligible.symbol == symbol]
            need_start = max('2006-01-01', intervals.start.min())
            need_end = min('2018-08-15', intervals.end_exclusive.max())
            row.update(member_start=intervals.start.min(), member_end_exclusive=intervals.end_exclusive.max())
            if path.is_file():
                try:
                    row['price_source'] = freeze(path, OUT / 'raw/stocks' / (symbol + '.DAT'))
                    prices = reader.read(path)
                    dates = [datetime.fromtimestamp(r['timestamp_ms']/1000, china).date().isoformat() for r in prices]
                    row.update(first=dates[0] if dates else None, last=dates[-1] if dates else None,
                               study_rows=sum('2006-01-01' <= d <= '2018-08-15' for d in dates),
                               includes_member_start=bool(dates and dates[0] <= need_start),
                               reaches_member_end=bool(dates and dates[-1] >= need_end))
                except Exception as error:
                    row['price_error'] = str(error)
            capital = QMT / 'datadir/Finance' / market / '86400' / (code + '_7004.DAT')
            row['capital_exists'] = capital.is_file()
            if capital.is_file():
                try:
                    row['capital_source'] = freeze(capital, OUT / 'raw/capital' / (symbol + '.DAT'))
                    values = reader.read(capital, 'finance')
                    row['capital_rows'] = len(values)
                    row['capital_first_report'] = min((r['report_date'][:10] for r in values), default=None)
                    row['capital_sample'] = values[:1]
                except Exception as error:
                    row['capital_error'] = str(error)
            row['dividend_database_exists'] = (QMT / 'datadir/DividData').is_dir()
            row['dividend_symbol_coverage'] = 'not queried; existence of LevelDB is not symbol coverage'
            report['stock_coverage'].append(row)
            if (i+1) % 100 == 0:
                dump(OUT / 'progress.json', {'done': i+1, 'total': len(symbols)})
                print(json.dumps({'done': i+1, 'total': len(symbols)}), flush=True)
    report['summary'] = {'historical_union': len(symbols),
        'missing_daily': [r['symbol'] for r in report['stock_coverage'] if not r['price_exists']],
        'missing_capital': [r['symbol'] for r in report['stock_coverage'] if not r['capital_exists']],
        'parse_errors': [r['symbol'] for r in report['stock_coverage'] if 'price_error' in r or 'capital_error' in r],
        'daily_no_study_rows': [r['symbol'] for r in report['stock_coverage'] if r.get('study_rows') == 0]}
    report['industry'] = {'directory': str(QMT / 'bin.x64/dataapi_file/上证行情/财务数据/所属行业'),
        'files': len(list((QMT / 'bin.x64/dataapi_file/上证行情/财务数据/所属行业').glob('*'))),
        'historical_sw1_qualified': False}
    report['gaps'] = ['official calendar comparison pending', 'historical SW1 industry membership and weights pending',
        'float shares field units/effective-date calibration pending', 'daily suspension flags and corporate action coverage pending',
        'S&P500 QMT availability probe pending; existing Yahoo inputs not yet qualified',
        'early rolling-training historical-universe convention not disclosed by author']
    dump(OUT / 'manifest.json', report)
    print(json.dumps(report['summary']), flush=True)


if __name__ == '__main__':
    main()
