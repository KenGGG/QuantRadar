"""Validated QMT index-session archive for the November/December 2026 comparison.

Data are observed Big QMT daily bars. Never tag these as a qmt_online receipt.
No reconstructed prices, forward filling or inferred open/close dates.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from pathlib import Path
import sys
import math

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))

from quantradar2.data_health import qmt_roots
from quantradar2.qmt_files import read_file
from quantradar2.frozen import canonical
from quantradar2.prepared import load_snapshot, publish_cache
from quantradar2.qmt_session_archive import archived_calendar

SYMBOLS = ('000300.SH', '000001.SH', '399001.SZ', '399300.SZ', '000905.SH')
START, OVERLAP, END = '2026-11-02', '2026-11-30', '2026-12-28'
NOTICE = 'https://www.szse.cn/disclosure/notice/t20251222_618087.html'


def observed(bars, prior):
    # No scheduled mainland exchange holiday falls in this particular interval.
    # Weekdays act only as an independent rejection check, never as input bars.
    first = date.fromisoformat(START)
    n = (date.fromisoformat(END) - first).days + 1
    expected = [d.isoformat() for d in (first + timedelta(days=i) for i in range(n)) if d.weekday() < 5]
    calendar = [r['date'] for r in bars[SYMBOLS[0]]]
    if calendar != expected or [d for d in calendar if d <= OVERLAP] != prior:
        raise ValueError('Index sessions disagree with the published closures or November QMT archive')
    for symbol in SYMBOLS:
        if [r['date'] for r in bars[symbol]] != calendar:
            raise ValueError('Mismatch in QMT index sessions ' + symbol)
        for r in bars[symbol]:
            if not all(math.isfinite(r[k]) and r[k] > 0 for k in ['open','high','low','close','volume','amount']):
                raise ValueError('Invalid QMT index bar ' + symbol + ' ' + r['date'])
            if not r['low'] <= min(r['open'],r['close']) <= max(r['open'],r['close']) <= r['high']:
                raise ValueError('Inconsistent QMT OHLC ' + symbol)
    if [r['close'] for r in bars['000300.SH']] != [r['close'] for r in bars['399300.SZ']]:
        raise ValueError('CSI 300 close differs between Shanghai and Shenzhen feeds')
    return calendar


def archive(cache, hub, data):
    """Use the native checksum-protected archive for a calendar-only dataset."""
    # Restrict the overlap test to the hub's independent, earlier online
    # receipts, so a repeated export never validates itself from the new cache.
    previous = archived_calendar(hub, hub, START, OVERLAP)
    if previous is None or not all(item['source'] == 'hub' for item in previous[1]):
        raise ValueError('Missing earlier November QMT calendar')
    hashes, bars = {}, {}
    for symbol in SYMBOLS:
        code, exchange = symbol.split('.')
        path = data / exchange / '86400' / (code + '.DAT')
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        bars[symbol] = [r for r in read_file(path, 'daily') if START <= r['date'] <= END]
        if before != hashlib.sha256(path.read_bytes()).hexdigest():
            raise ValueError('Index file changed during read ' + symbol)
        hashes[symbol] = before
    days = observed(bars, previous[0])
    identity = dict(kind='big_qmt_index_session_evidence', version=1, start=START, end=END,
                    securities=[s.replace('.SH','.XSHG').replace('.SZ','.XSHE') for s in SYMBOLS],
                    source='qmt_file', files=hashes, calendar_only=True)
    key = hashlib.sha256(canonical(identity)).hexdigest()
    folder = cache / ('qmt-index-sessions-' + key)
    dataset = dict(kind=identity['kind'], source='qmt_file', calendar_only=True, run_start=START,
                   run_end=END, calendar=days, observations=bars, files=hashes, closure_check=NOTICE)
    if not (folder / 'dataset-manifest.json').exists():
        publish_cache(folder, dataset, identity)
    actual, receipt = load_snapshot(folder, identity)
    if actual != dataset:
        raise ValueError('Unexpected archive content')
    full = archived_calendar(cache, hub, '2020-09-10', END)
    if not full or [d for d in full[0] if d >= START] != days:
        raise ValueError('Full interval failed QMT calendar consistency check')
    return dict(path=str(folder), sha256=receipt['sha256'], source='qmt_file', checks=SYMBOLS,
                days=days, verified_overlap=len(previous[0]), independent_receipts=previous[1],
                files=hashes, evidence=full[1])


if __name__ == '__main__':
    from quantradar2.runtime import Runtime
    evidence = archive(Runtime.from_env().root / 'data-cache', ROOT / 'var/qdata1/runtime/data-hub/calendar',
                       qmt_roots()[0])
    print(json.dumps(evidence, ensure_ascii=False))
