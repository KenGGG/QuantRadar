"""Append-only signal observation, no orders, services, downloads or future prices."""
import argparse
from datetime import date, datetime
import hashlib
import json
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
OUT = ROOT / 'docs/research/hj-etf-01-phase2'


def selected_signals(rows):
    import math
    result = []; last = -100000
    for i in range(20, len(rows)):
        row = rows[i]
        if row['date'] < '2019-01-01':
            continue
        history = rows[i-20:i]
        if any(not math.isfinite(r['amount']) or r['amount'] <= 0 for r in history + [row]):
            raise ValueError('Invalid money data; refuse to infer signal')
        ratio = row['amount'] / (sum(r['amount'] for r in history) / 20)
        if ratio >= 2 and i - last > 60:
            result.append({'signal_date': row['date'], 'record_index': i, 'ratio': ratio})
            last = i
    return result


def track(asof):
    from quantradar2.qmt_files import read_file
    now = datetime.now(ZoneInfo('Asia/Shanghai'))
    if asof > now.date().isoformat():
        raise ValueError('Future as-of date forbidden')
    if asof == now.date().isoformat() and now.hour < 16:
        raise ValueError('Only end-of-day snapshots after 16:00 Asia/Shanghai are eligible')
    source = json.loads((ROOT / 'docs/research/etf-volume-event-study/source_manifest.json').read_text(encoding='utf-8'))
    path = Path(next(s['source'] for s in source['sources'] if s['symbol'] == '510500.XSHG'))
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    rows = [r for r in read_file(path) if '2018-11-01' <= r['date'] <= asof]
    if hashlib.sha256(path.read_bytes()).hexdigest() != before:
        raise ValueError('Source changed during read')
    if not rows or rows[-1]['date'] != asof:
        raise ValueError('As-of date has no observed daily bar; do not fill')
    signals = selected_signals(rows)
    forward = [s for s in signals if s['signal_date'] > '2026-10-16']
    value = {'asof': asof, 'observed_at': now.isoformat(), 'source_sha256': before,
             'cutoff_exclusive': '2026-10-16', 'symbol': '510500.XSHG',
             'new_sample_signal_count': len(forward), 'signals': forward,
             'last_selected_signal': signals[-1] if signals else None,
             'next_open_fill': 'unobserved; no assumed execution or future return',
             'net_subscription_arm': 'BLOCKED: verified timestamped shares missing',
             'execution_calendar_gate': 'future official sessions and daily data quality require verification; this is a signal observation only',
             'portfolio_rule': 'frozen DESIGN.json; no rule/ETF/threshold optimization on forward data',
             'order_calls': 0}
    destination = OUT / 'forward' / (asof + '.json')
    destination.parent.mkdir(exist_ok=True)
    if destination.exists():
        raise RuntimeError('Observation exists; append a separately named revision after investigating differences')
    destination.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    # Archive only the small ETF subset used for this observation, not a database.
    import pandas as pd
    pd.DataFrame(rows).to_csv(destination.with_suffix('.csv'), index=False, float_format='%.12g')
    print(json.dumps(value, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--asof', required=True, type=lambda x: date.fromisoformat(x).isoformat())
    track(parser.parse_args().asof)
