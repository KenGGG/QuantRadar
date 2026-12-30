"""Audit and present one matched set of monthly and weekly White Horse backtests.

This script reads existing run output. It has no connection to a broker.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from datetime import date, timedelta
import hashlib
import json
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.v2_white_horse_audit import (read, reconcile, require, rows, run_path, sha,
                                           source_digest, trade_map)
from scripts.v2_white_horse_frequency import (CASES, DIAGNOSTIC, OFFSETS, OMITTED, PRIMARY,
                                               SIZING, source_for)
from quantradar2.dynamic_prepared import verify

SCHEDULE = {'monthly': '月初', 'weekly': '周一', 'tuesday': '周二', 'wednesday': '周三',
            'thursday': '周四', 'friday': '周五'}
LABEL = {'': '复现版', '_strict': '最多五只，平分新钱', '_equal': '每次调回五只等权'}


def expected_days(calendar, key):
    """Construct calendar anchors independently of the strategy's ISO week check."""
    days = [date.fromisoformat(d) for d in calendar]
    first = days[1]
    result = [first.isoformat()]
    if key == 'monthly':
        for dt, previous in zip(days[2:], days[1:]):
            if (dt.year, dt.month) != (previous.year, previous.month):
                result.append(dt.isoformat())
    else:
        offset = 0 if key == 'weekly' else OFFSETS[key]
        anchor = first + timedelta(days=7 - first.weekday() + offset)
        for dt in days[2:]:
            if dt >= anchor:
                result.append(dt.isoformat())
                while anchor <= dt:
                    anchor += timedelta(days=7)
    return result


def check_workbench(source, target, case_path):
    """Verify effective inputs and the 11 deterministic workbench outputs."""
    request = read(source / 'request.json')
    actual = read(target / 'request.json')
    for field in ('start_date', 'end_date', 'initial_cash', 'execution_model', 'frequency', 'benchmark'):
        require(request[field] == actual[field], 'Different ' + field)
    require(actual['extras'] == read(case_path / 'case.json')['extras'], 'Different extras')
    checks = []
    for folder in [source / 'prepared', target / 'prepared']:
        manifest = verify(folder)
        dataset = read(folder / 'dataset.json')
        ignored = {'acquired_at', 'corporate_action_source', 'source_hashes', 'source_spec'}
        files = {k: v for k, v in manifest['files'].items() if k not in ('dataset.json', 'corporate-actions.json')}
        # QMT's reserved 64-bit field is not consumed. Never discard a dated cash or share event.
        actions = read(folder / 'corporate-actions.json')
        events = Counter((r['symbol'], json.dumps({k: v for k, v in e.items() if k != 'unknown64_raw'},
                                                 sort_keys=True, allow_nan=False))
                         for r in actions['rows'] for e in r['events'] if e['date'] <= request['end_date'])
        checks.append((files, {k: v for k, v in dataset.items() if k not in ignored}, events))
    require(checks[0] == checks[1], 'Different effective QMT input ' + target.name)
    hashes = read(case_path / 'hashes.json')
    names = [n for n in hashes if n.endswith('.csv') or n in ('selection_audit.json', 'financial_queries.json')]
    require(len(names) == 11 and all(sha(target / n) == hashes[n] for n in names), 'Replay mismatch ' + target.name)
    require(read(target / 'metrics.json')['metrics'] == read(case_path / 'metrics.json')['metrics'],
            'Workbench metrics differ ' + target.name)
    require(source_digest(target) == source_digest(case_path), 'Workbench strategy differs ' + target.name)
    return dict(id=target.name, outputs=len(names), identical_files=len(checks[0][0]),
                events_checked=sum(checks[0][2].values()), raw_key=manifest['dataset_key'])


def pnl_by_code(path, final_day, trades):
    pnl = defaultdict(float)
    for r in trades:
        qty = int(r['数量'])
        require((qty > 0) == (r['方向'] == '买入'), 'Quantity sign mismatch')
        require(abs(float(r['价格']) * abs(qty) - float(r['金额'])) < .00001, 'Turnover mismatch')
        pnl[r['标的']] += -float(r['价格']) * qty - float(r['cost'])
    for r in rows(path / 'dividend_split_events.csv'):
        pnl[r['code']] += float(r['cash_in'])
    for r in rows(path / 'daily_positions.csv'):
        if r['date'][:10] == final_day:
            pnl[r['code']] += float(r['value'])
    return dict(pnl)


def case_info(case, path, source, request, calendar, dataset_key):
    settings = read(path / 'case.json')
    require((settings['case'], settings['input_key'], settings['control']) == (case, dataset_key, source.name),
            'Incorrect snapshot in ' + case)
    expected = hashlib.sha256(source_for(case).encode()).hexdigest()
    require(settings['source_sha256'] == expected == source_digest(path), 'Unexpected code ' + case)
    require(all(sha(path / name) == value for name, value in read(path / 'hashes.json').items()),
            'Changed output ' + case)
    day, _, size = case.removeprefix('omit_').partition('_')
    size = '_' + size if size else ''
    controls = expected_days(calendar, day)
    trades = rows(path / 'trades.csv')
    ledger = reconcile(path, trade_map(trades), snapshot_path=source, review_dates=controls,
                       allow_resize=(size == '_equal'))
    audit, proof = ledger['monthly'], ledger['proof']
    require(proof['dataset'] == dataset_key, 'Unexpected effective input')
    require(all(m['strict_five'] == bool(size) for m in audit), 'Wrong sizing mode ' + case)
    require(not size or max(proof['holdings']) <= 5, 'Over five positions ' + case)
    require(all(m['pb_mode'] == 'cold_buffer' for m in audit), 'Changed PB mode')
    pnl = pnl_by_code(path, calendar[-1], trades)
    if case in DIAGNOSTIC:
        require(OMITTED not in pnl and all(OMITTED not in m['selected'] for m in audit), 'Exclusion not applied')
    daily = rows(path / 'daily_records.csv')
    capital = request['initial_cash']
    values = np.array([float(r['total_value']) for r in daily])
    drawdowns = (values / np.maximum.accumulate(values) - 1) * 100
    low = int(drawdowns.argmin())
    high = int(values[:low+1].argmax())
    require(abs(sum(pnl.values()) + capital - values[-1]) < .01, 'P&L does not add up ' + case)
    metrics = read(path / 'metrics.json')['metrics']
    annual = ((values[-1] / capital) ** (250 / len(values)) - 1) * 100
    gain = (values[-1] / capital - 1) * 100
    for v, field in [(annual, '策略年化收益'), (gain, '策略收益'), (drawdowns[low], '最大回撤')]:
        require(abs(v - metrics[field]) < .00501, 'Metrics disagree ' + case + ' ' + field)
    fees = proof['commission'] + proof['tax']
    switches = sum(a['temperature'] != b['temperature'] for a, b in zip(audit, audit[1:]))
    stats = dict(case=case, sizing=LABEL[size], schedule=SCHEDULE[day], omit=case in DIAGNOSTIC,
                 final=values[-1], cumulative=gain, cagr=annual, dd=drawdowns[low], peak=calendar[high],
                 trough=calendar[low], sharpe=metrics['夏普比率'], volatility=metrics['策略波动率'],
                 n=len(trades), trading=proof['trade_dates'], reviews=len(audit), switches=switches,
                 turnover=sum(float(r['金额']) for r in trades), fees=fees, slippage=proof['slippage'],
                 dividends=proof['dividends'], proof=proof, years=ledger['annual'], pnl=pnl,
                 delayed=sum(date.fromisoformat(d).weekday() != 0 for d in controls) if day == 'weekly' else None)
    signal = [(m['date'], m['asof'], m['temperature'], m['selected']) for m in audit]
    return stats, signal, values, trades


def write_csv(path, fields, data):
    with path.open('w', newline='', encoding='utf-8-sig') as stream:
        writer = csv.writer(stream)
        writer.writerow(fields)
        writer.writerows(data)


def check_extension(extension, cases, calendar):
    source = run_path(read(extension / 'monthly/case.json')['control'])
    request = read(source / 'request.json')
    key = verify(source / 'prepared')['dataset_key']
    days = [d for d in read(source / 'prepared/dataset.json')['calendar']
            if request['start_date'] <= d <= request['end_date']]
    require(len(days) > len(calendar) and days[:len(calendar)] == calendar, 'Incompatible extension calendar')
    match = check_workbench(source, source, extension / 'monthly')
    results = {}
    for c in PRIMARY:
        stats, _, _, trades = case_info(c, extension / c, source, request, days, key)
        for csvfile in ('daily_records.csv', 'daily_positions.csv', 'trades.csv', 'dividend_split_events.csv'):
            require((extension / c / csvfile).read_bytes().startswith((cases / c / csvfile).read_bytes()),
                    'Overlap changed ' + c + ' ' + csvfile)
        base_audit = read(cases / c / 'selection_audit.json')
        require(read(extension / c / 'selection_audit.json')[:len(base_audit)] == base_audit,
                'Overlap signal changed ' + c)
        results[c] = dict(cagr=stats['cagr'], dd=stats['dd'], cumulative=stats['cumulative'],
                          final=stats['final'], sharpe=stats['sharpe'], reviews=stats['reviews'],
                          new_trades=sum(t['时间'][:10] > calendar[-1] for t in trades),
                          ledger_error=stats['proof']['ledger_error'])
    return dict(end=days[-1], extra_days=len(days)-len(calendar), snapshot=key, match=match, results=results)


def export(args):
    cases, out = args.cases, args.out
    source = run_path(read(cases / 'monthly/case.json')['control'])
    request = read(source / 'request.json')
    data = read(source / 'prepared/dataset.json')
    calendar = [d for d in data['calendar'] if request['start_date'] <= d <= request['end_date']]
    key = verify(source / 'prepared')['dataset_key']
    records = {'monthly': source.name, 'weekly': args.weekly, 'monthly_strict': args.monthly_strict,
               'weekly_strict': args.weekly_strict}
    matches = {c: check_workbench(source, run_path(r), cases / c) for c, r in records.items() if r}
    stats, curves, signals, fills = {}, {}, {}, {}
    for case in CASES:
        s, signal, values, trades = case_info(case, cases / case, source, request, calendar, key)
        stats[case], curves[case], fills[case] = s, values, trades
        group = case.removesuffix('_strict').removesuffix('_equal')
        require(signals.setdefault(group, signal) == signal, 'Different selection for same schedule ' + case)
        print(f"{case:25s} {s['cagr']:6.2f}% {s['dd']:6.2f}% {s['n']:4d} trades", flush=True)
    for suffix in SIZING:
        a, b = 'monthly' + suffix, 'weekly' + suffix
        entry = calendar[1]
        require([t for t in fills[a] if t['时间'].startswith(entry)] ==
                [t for t in fills[b] if t['时间'].startswith(entry)], 'Different initial positions')
        pa, pb = stats[a]['pnl'], stats[b]['pnl']
        diff = {s: pa.get(s, 0) - pb.get(s, 0) for s in sorted(set(pa) | set(pb))}
        stats[a]['pnl_gap'] = dict(sorted(diff.items(), key=lambda kv: -abs(kv[1])))
    summary = dict(start=calendar[0], end=calendar[-1], initial=request['initial_cash'], days=len(calendar),
                   snapshot=key, matches=matches, cases=stats, omitted=OMITTED)
    if args.extension:
        summary['extension'] = check_extension(args.extension, cases, calendar)
    out.mkdir(exist_ok=True, parents=True)
    (out / 'summary.json').write_text(json.dumps(summary, indent=2, ensure_ascii=False, allow_nan=False) + '\n', 'utf8')
    write_csv(out / 'comparison.csv', ['方案', '分配方式', '检查时间', '事后剔除603986', '期末元', '累计收益%',
              '年化收益%', '最大回撤%', '回撤起点', '回撤低点', '夏普', '年波动%', '检查次数', '冷热状态变化次数',
              '有成交天数', '成交笔数', '总成交额元', '佣金和印花税元', '开盘滑点元', '税前分红元'],
              ([s[k] for k in ('case', 'sizing', 'schedule', 'omit', 'final', 'cumulative', 'cagr', 'dd',
                                'peak', 'trough', 'sharpe', 'volatility', 'reviews', 'switches', 'trading', 'n',
                                'turnover', 'fees', 'slippage', 'dividends')] for s in stats.values()))
    write_csv(out / 'daily_equity.csv', ['日期', *CASES], zip(calendar, *(curves[c] for c in CASES)))
    write_csv(out / 'trades.csv', ['方案', *fills['monthly'][0].keys()],
              ([c, *t.values()] for c in CASES for t in fills[c]))
    write_csv(out / 'rankings.csv', ['检查方式', '调仓日', '数据截止', '冷热', '排名1至6'],
              ([k, d, asof, state, ' '.join(names)] for k, sig in signals.items() for d, asof, state, names in sig))
    payload = dict(summary, calendar=calendar, curve={k: np.round(curves[k], 2).tolist() for k in PRIMARY},
                   trades={k: [[r['时间'][:10], int(r['数量']), round(float(r['价格']), 5)]
                               for r in fills[k] if r['标的'] == OMITTED] for k in PRIMARY})
    render(out, cases, payload)


def render(out, cases, payload):
    template = Path(__file__).with_name('white_horse_frequency.html').read_text('utf8')
    require(template.count('__DATA__') == 1, 'Missing report data slot')
    inline = json.dumps(payload, ensure_ascii=False, separators=(',', ':'), allow_nan=False).replace('<', r'\u003c')
    (out / 'report.html').write_text(template.replace('__DATA__', inline), 'utf-8')
    with ZipFile(out / 'research.zip', 'w', compression=ZIP_DEFLATED) as archive:
        for item in ['summary.json', 'comparison.csv', 'daily_equity.csv', 'trades.csv', 'rankings.csv', 'report.html']:
            archive.write(out / item, item)
        for c in CASES:
            for name in ('strategy.py', 'case.json', 'hashes.json'):
                archive.write(cases / c / name, c + '/' + name)
    print(out / 'report.html')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cases', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--weekly')
    parser.add_argument('--monthly-strict')
    parser.add_argument('--weekly-strict')
    parser.add_argument('--extension', type=Path, help='Optional longer snapshot results for the six primary cases')
    export(parser.parse_args())


if __name__ == '__main__':
    main()
