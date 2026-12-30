"""Inventory only: can local Big QMT cover the screenshot after the CSV ends?"""
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from quantradar2.data_health import qmt_roots
from quantradar2.qmt_files import CHINA, StreamReader
from quantradar2.qmt_history import IndexHistory, StHistory
from quantradar2.qmt_quarterly import records


def day(row):
    return datetime.fromtimestamp(row['timestamp_ms'] / 1_000, CHINA).date().isoformat()


def coverage():
    data = qmt_roots()[0]
    transitions = data.parent / 'data'
    index = IndexHistory.from_file(transitions / 'SH_XXXXXX_2012_86400000.csv', '000300.SH')
    st = StHistory.from_file(transitions / 'SH_XXXXXX_2011_86400000.csv')
    result = dict(index_file_date=datetime.fromtimestamp(index.source['mtime_ns'] / 1e9, CHINA).date().isoformat(),
                  st_file_date=datetime.fromtimestamp(st.source['mtime_ns'] / 1e9, CHINA).date().isoformat(),
                  last_index_change=index.last_transition_date, index_latest={}, checks=[])
    with StreamReader() as reader:
        dates = []
        for code in ['000300', '000001']:
            rows = reader.read(data / 'SH' / '86400' / (code + '.DAT'), 'daily')
            observed = [day(r) for r in rows if r['close'] > 0]
            result['index_latest'][code] = observed[-1]
            if code == '000300':
                dates = observed
        checks = {}
        for month in ['2026-10', '2026-11', '2026-12']:
            first = next((i for i, d in enumerate(dates) if d.startswith(month)), None)
            if first is None:
                continue
            d = dates[first]
            # This is only a coverage diagnostic. Later index/ST transitions
            # may be missing. Do not pass inferred dates to the trading engine.
            pool = {s for s in index.members(d) if s.startswith(('60', '00')) and not st.is_st(s, d)}
            checks[d] = dict(date=d, asof=dates[first-1], pool=pool, eligible=0,
                             income=Counter(), joint=Counter(), missing_daily=0)
        latest = Counter()
        for symbol in sorted(set().union(*(c['pool'] for c in checks.values()))):
            code, market = symbol.split('.')
            bars = reader.read(data / market / '86400' / (code + '.DAT'), 'daily')
            latest[day(bars[-1])] += 1
            trading = {day(r) for r in bars if r['volume'] > 0}
            financials = {}
            for t in (7001, 7002, 7003):
                path = data / 'Finance' / market / '86400' / f'{code}_{t}.DAT'
                financials[t] = records(t, path, reader.read(path, 'finance'), '2025-01-01') if path.exists() else []
            for d, c in checks.items():
                if symbol not in c['pool']:
                    continue
                if d not in trading:
                    c['missing_daily'] += 1
                    continue
                c['eligible'] += 1
                periods = {t: {p for a, _, p, _ in rs if a <= c['asof']} for t, rs in financials.items()}
                c['income'][max(periods[7002], default='unavailable')] += 1
                c['joint'][max(set.intersection(*periods.values()), default='unavailable')] += 1
        result['latest_bar_counts'] = latest
        for c in checks.values():
            c['pool'] = len(c['pool'])
            result['checks'].append(c)
    return result


if __name__ == '__main__':
    print(json.dumps(coverage(), ensure_ascii=False, indent=2))
