"""Cross-check two real QMT feeds, then replay pinned daily inputs offline.

Explicitly contacts the configured read-only local data service. No live trading.
The examples exercise infrastructure, not the investable universe.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))

from quantradar2.hub_client import ResearchData
from quantradar2.hub_replay import replay
from quantradar2.hub_sources import compare, digest
from quantradar2.runtime import Runtime

# Keep the high-priced control. Start the bank after its July dividend.
CASES = {
    '600519.SH': ('stock', '2026-07-01'),
    '510300.SH': ('etf', '2026-07-01'),
    '600036.SH': ('stock', '2026-07-13'),
}
SOURCES = ('qmt_file', 'qmt_online')
END = '2026-11-30'
MINUTE = '2026-12-03'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def round_trip(hub, code, source, days, first, last):
    args = (code, 'daily', source)
    # Test the full requested window, never just the dates returned by a feed.
    raw = hub.bars(*args, first, last)['rows']
    require([r['date'] for r in raw] == days, f'{args}: truncated calendar or missing bars')
    mid = len(days) // 2
    prior = hub.sync(*args, first, days[mid])
    old = hub.store.history(*args, first, last, version=prior['version'])
    latest = hub.sync(*args, days[mid - 1], last)
    again = hub.sync(*args, first, last)
    require(again['version'] == latest['version'] and again['unchanged'] == len(days),
            f'{args}: repeated sync changed data or incomplete range')
    require(hub.store.history(*args, first, last, version=prior['version']) == old,
            f'{args}: previous revision changed')
    current = hub.store.history(*args, first, last, version=latest['version'])
    require([r['date'] for r in current] == days, f'{args}: calendar mismatch')
    return current, dict(first=prior, last=latest, repeated=again, rows_sha256=digest(current))


def daily(hub, code, kind, start, refs):
    days = hub.get_trade_days(start, END, snapshot=refs['calendar'])
    actions = hub.get_split_dividend(code, start, END, snapshot=refs[code])
    require(len(days) > 20 and not actions, f'{code}: insufficient history or corporate actions')
    if kind == 'stock':
        require(not any(hub.history.st_status(code, d) for d in days), f'{code}: risk warning')
    data = [round_trip(hub, code, src, days, start, END) for src in SOURCES]
    rows = [t[0] for t in data]
    check = compare(*rows)
    require(len(days) == check['matched'] and not check['differences'], f'{code}: daily mismatch')
    require(all(math.isclose(a['volume'] * 100, b['volume'], rel_tol=1e-5)
                for a, b in zip(*rows)), f'{code}: unverified volume units')
    results = []
    for src, (_, meta) in zip(SOURCES, data):
        version = meta['last']['version']
        result = replay(hub.store, code, src, version, days, kind=kind, actions=actions)
        prefix = replay(hub.store, code, src, version, days[:-5], kind=kind, actions=actions)
        require(result['days'][:-5] == prefix['days'], f'{code}: prefix mismatch')
        results.append(result)
    left, right = results
    require(left['days'] == right['days'] and left['metrics'] == right['metrics'],
            f'{code}: source-dependent ledger')
    fills = [dict(execution_date=d['date'], **f)
             for d in left['days'] for f in d['fills'] if f['shares']]
    buys = sum(f['shares'] > 0 for f in fills)
    sells = sum(f['shares'] < 0 for f in fills)
    return dict(symbol=code, kind=kind, start=start, end=END, sessions=len(days),
                sources=[t[1] for t in data], check=check, metrics=left['metrics'],
                notes=[*left['notes'], right['notes'][-1]], buys=buys, sells=sells,
                actions=len(actions), ledger_sha256=digest(left['days']), prefix_match=True,
                ledger_match=True, fills=fills)


def minute(hub, code):
    groups = []
    for source in SOURCES:
        args = (code, 'minute', source, MINUTE, MINUTE)
        meta = hub.sync(*args)
        items = hub.bars(*args, stored=True, version=meta['version'])['rows']
        groups.append({r['time']: r for r in items})
    a, b = groups
    shared = sorted(a.keys() & b.keys())
    require(shared, f'{code}: no shared minutes')
    differences = [dict(time=d, field=k, offline=a[d][k], online=b[d][k])
                   for d in shared for k in ('open','high','low','close')
                   if not math.isclose(a[d][k], b[d][k], rel_tol=0, abs_tol=1e-7)]
    matched = len(shared) - len({item['time'] for item in differences})
    return dict(symbol=code, date=MINUTE, offline=len(a), online=len(b), shared=len(shared),
                differences=differences, interchangeable=False,
                matched=matched, only_file=sorted(a.keys()-b.keys()), only_online=sorted(b.keys()-a.keys()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime', type=Path, default=ROOT/'var/qdata1/acceptance')
    parser.add_argument('--config', type=Path, default=Runtime.from_env().data_config)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    hub = ResearchData(Runtime(args.runtime, args.config))
    refs = hub.sync_reference(min(c[1] for c in CASES.values()), END, CASES)
    results = [daily(hub, code, *params, refs) for code, params in CASES.items()]
    for kind in ('stock', 'etf'):
        require(any(r['kind'] == kind and r['buys'] and r['sells'] for r in results),
                f'{kind}: buy and sell not both exercised')
    report = dict(research_only=True, references=refs, daily=results,
                  minute=[minute(hub, s) for s in ('600519.SH', '510300.SH')],
                  index_members=len(hub.get_index_stocks('000300.SH', END)),
                  financial=hub.get_fundamentals('600519.SH', END))
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open('x', encoding='utf-8') as out:
            json.dump(report, out, ensure_ascii=False, indent=2, allow_nan=False)
    for r in results:
        print(r['symbol'], r['sessions'], r['buys'], r['sells'], r['metrics'])
    print(report['minute'])


if __name__ == '__main__':
    main()
