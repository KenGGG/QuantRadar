"""Reconcile the refreshed White Horse runs and build a local-only review pack.

Only read completed research runs. No broker, webhooks, recipients or scheduling.
"""
from __future__ import annotations

import argparse
from collections import Counter
import csv
from datetime import datetime, timezone, timedelta
import hashlib
import io
import json
from pathlib import Path
import sys
from zipfile import ZipFile, ZIP_DEFLATED

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.v2_white_horse_audit import (read, reconcile, require, rows, run_path, run_summary,
                                         sha, source_digest, trade_map, verify_replay)
from quantradar2.dynamic_prepared import qmt, verify

HEADERS = ('交易时间', '合约/证券代码', '标的名称', '买卖方向', '开平仓', '税费',
           '佣金', '成交数量', '成交价格', '交易成本', '盈利（%）')
SHANGHAI = timezone(timedelta(hours=8))
SCREEN = dict(end='2026-12-27', cumulative=271.10, cagr=29.64, dd=-23.14, n=223)


def trade_key(row):
    return row['交易时间'], row['合约/证券代码'], row['买卖方向']


def export_records(fills, open_price):
    """Generate export rows independently. No reference file is available here.

    Match the source export's arithmetic: additive slippage, fees on unrounded
    fills, and four-decimal displayed prices for the sell-leg percentage.
    Cash dividends are accounted for in NAV, not in this per-trade column.
    """
    out, entry = [], {}
    for r in fills:
        t, code, signed = r['时间'], r['标的'], int(r['数量'])
        require(signed and (signed > 0) == (r['方向'] == '买入'), 'Invalid trade direction')
        qty, side = abs(signed), 'BUY' if signed > 0 else 'SELL'
        price = float(open_price(code, t[:10]))
        fill = price + price * (.001 if signed > 0 else -.001)
        value = fill * qty
        fee, tax = max(5., value * .00025), 0. if signed > 0 else value * .001
        cost = fee + tax
        for label, n in [('价格', fill), ('commission', fee), ('tax', tax), ('cost', cost)]:
            require(abs(float(r[label]) - n) < .000001, 'Unexpected fill or fee at ' + t + code)
        shown = float(np.round(fill, 4))
        if signed > 0:
            require(code not in entry, 'Unexpected addition to existing holding')
            entry[code] = (qty, qty * shown + cost)
            gain = "'--"
        else:
            require(code in entry and entry[code][0] == qty, 'Expected a full-lot exit')
            paid = entry.pop(code)[1]
            gain = "'{:+.2f}%".format(((qty * shown - cost) / paid - 1) * 100)
        symbol = qmt(code)
        values = (t, symbol, symbol, side, '', tax, fee, float(qty), shown, cost, gain)
        out.append(dict(zip(HEADERS, map(str, values))))
    require(len({trade_key(t) for t in out}) == len(out), 'Duplicate execution keys')
    return out


def price_lookup(run):
    metadata = read(run / 'prepared/dataset.json')
    index = {day: i for i, day in enumerate(metadata['calendar'])}
    known = {}

    def price(code, day):
        if code not in known:
            with np.load(run / 'prepared/market' / (code + '.npz'), allow_pickle=False) as data:
                known[code] = data['values'][:, 0]
        return known[code][index[day]]
    return price


def encode_records(records):
    stream = io.StringIO(newline='')
    writer = csv.DictWriter(stream, fieldnames=HEADERS, quoting=csv.QUOTE_ALL, lineterminator='\r\n')
    writer.writeheader()
    writer.writerows(records)
    return stream.getvalue().removesuffix('\r\n').encode('utf-8')


def compare_export(records, original):
    """The original controls only the display order of concurrent trades."""
    require(original and tuple(original[0]) == HEADERS, 'Unexpected reference schema')
    a = {trade_key(r): r for r in records}
    require(len(a) == len(records) and len(set(map(trade_key, original))) == len(original),
            'Duplicate trade key in reconciliation')
    ordered, differences = [], []
    counts = Counter()
    for ref in original:
        k = trade_key(ref)
        if k not in a:
            differences.append(dict(key=k, field='缺少成交'))
            continue
        row = a.pop(k)
        ordered.append(row)
        for field in HEADERS:
            if row[field] != ref[field]:
                differences.append(dict(key=k, field=field, source=ref[field], actual=row[field]))
            else:
                counts[field] += 1
    for k, r in a.items():
        ordered.append(r)
        differences.append(dict(key=k, field='多出成交'))
    return ordered, dict(fields=counts, differences=differences, comparisons=len(original)*len(HEADERS))


def change_list(t):
    before, after = t['before'], t['after']
    return {qmt(s): after.get(s, 0) - before.get(s, 0) for s in sorted(set(before) | set(after))
            if after.get(s, 0) != before.get(s, 0)}


def preview(t, day, issues, seen):
    """Demonstrate one-way Feishu text, with zero network operations."""
    if not t or day != t['date']:
        return dict(type='no_review', body=None)
    changes = change_list(t)
    if issues:
        kind = 'data_alert'
        text = ('【QuantRadar｜历史数据预警 · 仅预览】\n白马冷热切换 · ' + day +
                '\n数据截至 ' + t['asof'] + '\n' + '\n'.join(issues) +
                '\n已暂停生成买卖清单。请先更新并重新核验。')
    elif not changes:
        return dict(type='no_change', body=None)
    else:
        kind = 'simulation'
        lines = ['【QuantRadar｜历史演示 · 未发送】', '白马冷热切换 · ' + day,
                 '数据截至 ' + t['asof'] + '，市场判定为' + {'cold':'冷','warm':'温','hot':'热'}[t['temperature']]]
        for sign, label in [(-1, '模拟减少'), (1, '模拟新增')]:
            changed = [s for s, delta in changes.items() if delta * sign > 0]
            if changed:
                lines.append(label + '　' + '、'.join(changed))
        lines.append('仅展示历史模拟组合。未核对真实持仓，不可据此下单。')
        text = '\n'.join(lines)
    key = ('white_horse_rotation', day, kind)
    if key in seen:
        return dict(type='duplicate', body=None)
    seen.add(key)
    return dict(type=kind, body=dict(msg_type='text', content={'text': text}))


def checked_run(run, ref):
    require(read(run / 'completion.json')['status'] == 'SUCCEEDED', 'Failed job')
    cfg = read(run / 'request.json')
    prep = read(run / 'data_preparation.json')
    manifest = verify(run / 'prepared')
    require(cfg['frequency'] == 'day' and cfg['execution_model'] == 'daily_open_approximation'
            and cfg['extras'] == {} and cfg['refresh_data'] and prep['cache_hit'] is False
            and manifest['dataset_key'] == prep['dataset_key'], 'Expected a fresh, unchanged run')
    summary = run_summary(run, ref)
    fills = rows(run / 'trades.csv')
    ledger = reconcile(run, trade_map(fills))
    evidence = ledger['proof']
    require(evidence['ledger_error'] < .01, 'Ledger mismatch')
    summary.update(dataset=manifest['dataset_key'], reviews=len(ledger['monthly']),
                   securities=prep['securities'], commission=evidence['commission'], tax=evidence['tax'],
                   dividend_count=evidence['distributions'], dividends=evidence['dividends'],
                   slippage=evidence['slippage'], max_error=evidence['ledger_error'])
    return summary, export_records(fills, price_lookup(run)), ledger['monthly']


def assert_prefix(a, b):
    """No future data in a longer window may change an overlapping trading day."""
    for f in ('daily_records.csv','daily_positions.csv','trades.csv','dividend_split_events.csv'):
        require((b / f).read_bytes().startswith((a / f).read_bytes()), 'Overlapping records changed in ' + f)
    for f in ('financial_queries.json','selection_audit.json'):
        brief = read(a / f)
        require(read(b / f)[:len(brief)] == brief, 'Overlapping decisions changed in ' + f)


def session_quality(run, audit, queries):
    """Diagnose period lag from the frozen factors, even when no input files are missing."""
    dataset = read(run / 'prepared/dataset.json')
    spec = dataset['source_spec']

    def stamp(src):
        return datetime.fromtimestamp(src['mtime_ns'] / 1e9, SHANGHAI).date().isoformat()
    index_day = stamp(spec['index_source']['000300.XSHG'])
    st_day = stamp(spec['st_source'])
    feature = np.load(run / 'prepared/financial.npy', mmap_mode='r')
    symbols = {code:i for i,code in enumerate(dataset['symbols'])}
    offset = dataset['features'].index('indicator.report_period')
    quality, lag = [], []
    for t, query in zip(audit, queries, strict=True):
        if t['date'] < '2026-10-01':
            continue
        issues = []
        day = t['date']
        require(t['asof'] == query['asof'] and len(query['codes']) == t['pool'], 'Financial scope mismatch')
        cut = dataset['financial_calendar'].index(t['asof'])
        counts = Counter()
        for s in query['codes']:
            cells = feature[symbols[s],cut]
            period = str(int(cells[offset])) if np.isfinite(cells[offset]) else '缺失'
            counts[period] += 1
            if (day >= '2026-11-01' and period < '20260930') or period == '缺失':
                lag.append([day,t['asof'],qmt(s),period])
        require(counts == Counter(t['periods']) + Counter({'缺失':t['pool']-sum(t['periods'].values())}),
                'Audit and frozen financial periods disagree')
        quarter = counts.get('20260930',0)
        if day >= '2026-11-01' and quarter < t['pool']:
            issues.append('候选股中三季报因子可用 ' + str(quarter) + '/' + str(t['pool']) + '，需补核公告与报表。')
        if day > min(index_day,st_day):
            issues.append('历史成分或 ST 变更文件早于本次调仓日。')
        if t['complete'] < t['pool']:
            issues.append(str(t['pool']-t['complete'])+' 只候选股缺少完整指标。')
        if len(t['after']) > 5:
            issues.append('保留第六名导致模拟持仓超过五只，需确认仓位规则。')
        quality.append(dict(date=day, cutoff=t['asof'], pool=t['pool'], complete=t['complete'],
                            reports=counts, qualified=t['qualified'], height=t['height'], state=t['temperature'],
                            selected=t['selected'], after=t['after'], changes=change_list(t), issues=issues,
                            ranks={qmt(v['code']):i for i,v in enumerate(t['top'], 1)},
                            top_periods={qmt(v['code']):int(v['report_period']) for v in t['top'][:6]}))
    return dict(index_file=index_day, st_file=st_day, months=quality), lag


def file_periods(run, output):
    """Check the underlying QMT tables for the last stock pool, before archiving the evidence."""
    from quantradar2.qmt_files import StreamReader
    from quantradar2.data_health import qmt_roots
    from quantradar2.qmt_quarterly import records

    verified = verify(run / 'prepared')
    data = read(run / 'prepared/dataset.json')
    query = read(run / 'financial_queries.json')[-1]
    root = qmt_roots()[0]
    source = data['source_hashes']
    period = '2026-09-30'
    facts = []
    with StreamReader() as reader:
        for stock in query['codes']:
            code, exchange = qmt(stock).split('.')
            entry = dict(code=qmt(stock))
            for table in (7001,7002,7003,7008):
                path = root / 'Finance' / exchange / '86400' / f'{code}_{table}.DAT'
                expected = source.get(str(path))
                require(expected and sha(path) == expected, 'QMT files changed since the run ' + path.name)
                parsed = records(table, path, reader.read(path, 'finance'), '2025-01-01')
                require(sha(path) == expected, 'File updated during coverage check')
                entry[str(table)] = max((p for announce, _, p, _ in parsed if announce <= query['asof']),
                                        default='缺失')
            entry['missing'] = [t for t in ('7001','7002','7003','7008') if entry[t] != period]
            facts.append(entry)
    snapshot = dict(dataset=verified['dataset_key'], asof=query['asof'], rows=facts)
    output.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2)+'\n', encoding='utf8')
    return snapshot


def coverage_rows(snapshot, issues):
    raw = {e['code']: e for e in snapshot['rows']}
    names = {'7001':'资产负债表','7002':'利润表','7003':'现金流量表','7008':'主要指标'}
    for day, cutoff, code, period in issues:
        if cutoff == snapshot['asof']:
            item = raw[code]
            yield [day, cutoff, code, period, *(item[t] for t in names),
                   '、'.join(names[t] for t in item['missing']) or '检查指标对齐']
        else:
            yield [day, cutoff, code, period, '', '', '', '', '历史时点，仅列因子报告期']


def compute(root, reference, control, replay=True):
    paths = {name: run_path(read(root / (job + '.json'))['id'])
             for name, job in [('matching','matching'), ('image','close'), ('latest','latest')]}
    prior = run_path(control)
    seq = rows(reference)
    ref = trade_map(seq, True)
    summary, ordered, audit = {}, {}, {}
    for name, path in paths.items():
        require(source_digest(path) == source_digest(prior), 'Unexpected strategy change')
        env, previous = read(path/'environment.json'), read(prior/'environment.json')
        for k in ('source_fingerprint', 'adapter_fingerprint', 'native_config_fingerprint', 'dependency_versions'):
            require(env[k] == previous[k], 'Numerical environment changed ' + k)
        summary[name], ordered[name], audit[name] = checked_run(path, ref)
    assert_prefix(prior, paths['matching'])
    assert_prefix(paths['matching'], paths['image'])
    assert_prefix(paths['image'], paths['latest'])
    original_end = max(k[0][:10] for k in ref)
    require(summary['matching']['end'] == original_end, 'Reference interval changed')
    full_calendar = read(paths['latest'] / 'prepared/dataset.json')['calendar']
    final_session = max(day for day in full_calendar if day <= SCREEN['end'])
    require(read(paths['image'] / 'request.json')['end_date'] == summary['image']['end'] == final_session,
            'Wrong screenshot interval')
    matched, validation = compare_export(ordered['matching'], seq)
    source_bytes = encode_records(matched)
    validation.update(sha256=hashlib.sha256(source_bytes).hexdigest(), source=sha(reference),
                      equal=source_bytes == reference.read_bytes(), strategy_sha256=source_digest(prior))
    additions = [r for r in ordered['latest'] if r['交易时间'][:10] > original_end]
    require(ordered['latest'][:len(ordered['matching'])] == ordered['matching'], 'Export order changed')
    verify_repeats = {}
    if replay:
        for name in ('matching', 'latest'):
            other = run_path(read(root / (name + '-replay.json'))['id'])
            verify_repeats[name] = verify_replay(paths[name], other)
    latest = paths['latest']
    quality, lag = session_quality(latest, audit['latest'], read(latest / 'financial_queries.json'))
    table_file = root / 'financial-table-coverage.json'
    raw = read(table_file) if table_file.exists() else file_periods(latest, table_file)
    require(raw['dataset'] == summary['latest']['dataset'] and raw['asof'] == quality['months'][-1]['cutoff'],
            'Raw period report does not belong to this run')
    quality['statements'] = dict(cutoff=raw['asof'], count=len(raw['rows']),
        joint=sum(not (set(r['missing']) & {'7001','7002','7003'}) for r in raw['rows']),
        missing=Counter(k for r in raw['rows'] for k in r['missing']))
    lag = list(coverage_rows(raw, lag))
    sessions = read(root / 'sessions.json')
    dataset = read(latest / 'prepared/dataset.json')
    require(all(d in dataset['calendar'] for d in sessions['days']), 'Session evidence differs')
    require(any(x.get('sha256') == sessions['sha256'] for x in dataset['source_spec']['quarterly']['calendar']),
            'Missing index-session evidence')
    quality['sessions'] = dict(count=len(sessions['days']), overlap=sessions['verified_overlap'],
                               indexes=sessions['checks'], sha256=sessions['sha256'])
    # Only pre-recorded examples. Never assume a simulated holding is a real user holding.
    sample = next(t for t in audit['matching'] if t['date'] == '2026-06-01')
    require(sample['periods'] == {'20260331':sample['pool']} and sample['complete'] == sample['pool']
            and not sample['skipped'] and len(sample['after']) <= 5, 'Historical example needs review')
    current = audit['latest'][-1]
    issues = quality['months'][-1]['issues']
    seen = set()
    preview_pack = dict(
        simulated=preview(sample, sample['date'], [], seen),
        last_review=preview(current, current['date'], issues, seen),
        repeat=preview(current, current['date'], issues, seen)['type'],
        latest_close=preview(current, summary['latest']['end'], issues, seen)['type'],
        delivered=False, live_orders=False, schedule=False)
    record_columns = ('交易时间','合约/证券代码','买卖方向','成交数量','成交价格','佣金','税费','交易成本','盈利（%）')
    table = [[r[k].lstrip("'") for k in record_columns] for r in reversed(ordered['latest'])]
    report = dict(summary=summary, target=SCREEN, validated=validation, additional=additions, records=table,
                  replay=verify_repeats, quality=quality, previews=preview_pack, control=prior.name)
    return report, ordered, matched, lag


def write_result(report, ordered, matched, lag, out):
    out.mkdir(exist_ok=True, parents=True)
    (out / 'independent.csv').write_bytes(encode_records(list(reversed(ordered['matching']))))
    (out / 'aligned.csv').write_bytes(encode_records(matched))
    (out / 'latest.csv').write_bytes(encode_records(list(reversed(ordered['latest']))))
    (out / 'additional.csv').write_bytes(encode_records(list(reversed(report['additional']))))
    for filename, records in [('coverage.csv', lag),
                              ('missing.csv', [r for r in lag if r[1] == report['quality']['statements']['cutoff']])]:
        with (out / filename).open('w', newline='', encoding='utf-8-sig') as f:
            writer = csv.writer(f)
            writer.writerow(['检查日','财务截止日','股票代码','使用的报告期或缺失','资产负债表期末',
                             '利润表期末','现金流量表期末','主要指标期末','需复核'])
            writer.writerows(records)
    for name, data in [('audit',report),('preview',report['previews'])]:
        (out / (name + '.json')).write_text(json.dumps(data, ensure_ascii=False, indent=2,
                                                       allow_nan=False) + '\n', encoding='utf-8')
    render(report, out)


def render(report, out):
    page = Path(__file__).with_name('white_horse_refresh.html').read_text('utf8')
    require(page.count('__REPORT__') == 1, 'Missing report slot')
    data = json.dumps(report, ensure_ascii=False, allow_nan=False).replace('<', r'\u003c')
    (out / 'report.html').write_text(page.replace('__REPORT__', data), encoding='utf-8')
    with ZipFile(out / 'research.zip', 'w', compression=ZIP_DEFLATED) as z:
        for file in ('report.html','independent.csv','aligned.csv','latest.csv','additional.csv',
                     'coverage.csv','missing.csv','audit.json','preview.json'):
            z.write(out/file, file)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--reference', required=True, type=Path)
    parser.add_argument('--control', required=True)
    args = parser.parse_args()
    report, ordered, matched, lag = compute(args.root, args.reference, args.control)
    write_result(report, ordered, matched, lag, args.root/'result')
    print('CSV bytes equal:', report['validated']['equal'])
    for label, stat in report['summary'].items():
        print(label, stat['end'], stat['n'], stat['cumulative'], stat['dd'], stat['max_error'])


if __name__ == '__main__':
    main()
