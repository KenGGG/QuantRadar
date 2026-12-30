"""Explicit local or read-only service fetch. Idempotent, per-symbol updates."""
from __future__ import annotations

import argparse
from datetime import date, timedelta
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'backend'))

from quantradar2.hub_client import ResearchData
from quantradar2.hub_sources import period, symbol_of
from quantradar2.runtime import Runtime


def window(hub, code, source, start, end, overlap):
    """Never skip the requested early history if the series starts too late."""
    versions = hub.store.versions(code, 'daily', source)
    if not versions or versions[-1]['start'] > start or versions[-1]['end'] > end:
        return start
    last = date.fromisoformat(versions[-1]['end'])
    return max(start, (last - timedelta(days=overlap)).isoformat())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--symbols', nargs='+', required=True)
    parser.add_argument('--start', required=True)
    parser.add_argument('--end', required=True)
    parser.add_argument('--source', choices=('qmt_file','qmt_online'), default='qmt_file')
    parser.add_argument('--frequency', choices=('daily','minute'), default='daily')
    parser.add_argument('--incremental', action='store_true',
                        help='Daily tail only. Use a full date range without this flag to check older gaps.')
    parser.add_argument('--overlap', type=int, default=7, help='Calendar days before last stored daily bar')
    parser.add_argument('--reference', action='store_true',
                        help='Also read trade calendar and actions from the configured QMT service')
    parser.add_argument('--runtime', type=Path, default=ROOT/'var/qdata1/runtime')
    args = parser.parse_args()
    if args.incremental and args.frequency != 'daily' or not 0 <= args.overlap <= 3660:
        parser.error('Incremental mode requires daily bars. Overlap must be between 0 and 3660.')
    codes = list(dict.fromkeys(map(symbol_of, args.symbols)))
    a, b = period(args.start, args.end, args.frequency)
    hub = ResearchData(Runtime(args.runtime, Runtime.from_env().data_config))
    if args.reference:
        print(json.dumps({'references': hub.sync_reference(a, b, codes)}))
    failures = []
    for code in codes:
        try:
            start = window(hub, code, args.source, a, b, args.overlap) if args.incremental else a
            meta = hub.sync(code, args.frequency, args.source, start, b)
            print(json.dumps(dict(request_start=start, request_end=b, **meta)))
        except (OSError, ValueError, RuntimeError) as exc:
            failures.append(code)
            print(f'{code}: {exc}', file=sys.stderr)
    if failures:
        raise SystemExit('Failed: ' + ', '.join(failures))


if __name__ == '__main__':
    main()
