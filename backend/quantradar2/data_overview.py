"""Read-only, bounded evidence for the two existing data paths."""
from datetime import datetime
from .data_health import qmt_roots, DEFAULT_SYMBOLS, normalize, CHINA
from .qmt_files import read_file
from .offline_validation import latest_prepared
from .prepared import load_snapshot, decode_frame, dates


def extent(values):
    values = sorted(str(v)[:10] for v in values if v)
    return {'start': values[0] if values else None, 'end': values[-1] if values else None}


def overview(runtime):
    roots = qmt_roots()
    offline, errors = [], []
    specs = [('daily', '日线 OHLC / 成交量 / 成交额', '86400', None),
             ('minute', '分钟 OHLC / 成交量 / 成交额', '60', None)]
    names = ['资产负债表', '利润表', '现金流量表', '股本结构', '股东人数', '十大股东', '十大流通股东', '财务指标']
    specs += [('finance', f'{label}（{kind}）', '86400', kind) for kind, label in enumerate(names, 7001)]
    samples = [normalize(s).split('.') for s in DEFAULT_SYMBOLS]
    for operation, label, period, kind in specs:
        paths = set()
        for root in roots:
            for market in ('SH', 'SZ', 'BJ'):
                folder = root / 'Finance' / market / period if kind else root / market / period
                paths.update(folder.glob(f'*_{kind}.DAT' if kind else '[0-9][0-9][0-9][0-9][0-9][0-9].DAT'))
        selected = sorted(p for p in paths if any(p.name == (f'{code}_{kind}.DAT' if kind else f'{code}.DAT') and market in p.parts for code, market in samples))
        details = []
        for path in selected:
            try:
                rows = read_file(path, operation)
                details.append({'security': path.stem, 'file': str(path), 'records': len(rows),
                                **extent(r.get('report_date') if kind else r.get('date') for r in rows)})
            except (ValueError, OSError) as error:
                errors.append({'file': str(path), 'error': str(error)})
        offline.append({'type': label, 'files': len(paths), 'parsed_files': len(details),
                        **extent(v for d in details for v in (d['start'], d['end'])), 'details': details})
    native = []
    identity = latest_prepared(runtime)
    acquired = None
    if identity:
        dataset, _ = load_snapshot(runtime.run_dir(identity) / 'prepared')
        acquired = dataset.get('acquired_at')
        for variant, label in [('raw', '日线原始行情'), ('pre', '前复权日线'), ('anchored', '参考日复权日线')]:
            details = []
            for security, variants in dataset['prices'].items():
                if variant not in variants: continue
                frame = decode_frame(variants[variant])
                details.append({'security': security, 'records': len(frame), **extent(d.date().isoformat() for d in dates(frame))})
            native.append({'type': label, **extent(v for d in details for v in (d['start'], d['end'])), 'details': details})
        for key, label in [('calendar', '交易日历'), ('info', '证券信息（查询日期，非历史状态覆盖）'), ('events', '分红除权事件（已有事件日期）')]:
            value = dataset.get(key, [])
            values = value if key == 'calendar' else [date for records in value.values() for date in records] if key == 'info' else [event.get('date') for events in value.values() for event in events]
            native.append({'type': label, **extent(values), 'details': [], 'records': len(values)})
    return {'checked_at': datetime.now(CHINA).isoformat(), 'offline': offline, 'errors': errors,
            'roots': [str(p) for p in roots], 'native': native, 'archive_run': identity, 'acquired_at': acquired,
            'network_used': False, 'scope': DEFAULT_SYMBOLS}
