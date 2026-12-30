"""Read-only reconciliation after a White Horse backtest. No orders are submitted.

Example: python scripts/v2_white_horse_audit.py --main ID --reference FILE --out DIR
Optional comparison runs can be either workbench IDs or completed runner directories.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from quantradar2.dynamic_prepared import DynamicProvider, jq, qmt, sha
from quantradar2.runtime import Runtime


def read(path):
    return json.loads(path.read_bytes())


def rows(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def source_digest(path):
    # Workbench writes CRLF on Windows. Compare the text read by the runner.
    text = (path / 'strategy.py').read_text(encoding='utf-8')
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def run_path(key):
    path = Path(key)
    if not path.is_dir():
        path = Runtime.from_env().run_dir(key)
    done = read(path / 'completion.json')
    require(done['status'] == 'SUCCEEDED', 'Run failed ' + str(path))
    for entry in done['artifacts']:
        if entry['name'].endswith(('.csv', '.json', '.py')):
            require(sha(path / entry['name']) == entry['sha256'], 'Modified run artifact ' + entry['name'])
    return path


def trade_map(records, reference=False):
    result = {}
    for r in records:
        if reference:
            key = (r['交易时间'], r['合约/证券代码'], r['买卖方向'])
            amounts = [r[k] for k in ('成交数量', '成交价格', '佣金', '税费', '交易成本')]
        else:
            key = (r['时间'], qmt(r['标的']), {'买入': 'BUY', '卖出': 'SELL'}[r['方向']])
            amounts = [r[k] for k in ('数量', '价格', 'commission', 'tax', 'cost')]
        require(key not in result, 'Ambiguous duplicate timestamp, code and side ' + repr(key))
        qty, price, fee, tax, total = map(float, amounts)
        require(qty.is_integer() and qty != 0 and math.isfinite(price) and price > 0, 'Bad quantity or price')
        require(abs(fee + tax - total) < .000001, 'Inconsistent source fees')
        result[key] = (int(abs(qty)), price, fee, tax, total)
    return result


def compare_trades(path, reference):
    actual = trade_map(rows(path / 'trades.csv'))
    common = sorted(set(actual) & set(reference))
    matches = []
    for key in common:
        a, b = actual[key], reference[key]
        matches.append(dict(time=key[0], code=key[1], side=key[2], shares=a[0], reference_shares=b[0],
                            price=a[1], reference_price=b[1], commission=a[2], tax=a[3], cost=a[4],
                            reference_cost=b[4], qty_ok=a[0] == b[0], price_ok=abs(a[1] - b[1]) <= .00005001,
                            fee_ok=max(abs(a[i] - b[i]) for i in (2, 3, 4)) <= .000001))
    counts = dict(n=len(actual), common=len(common),
                  exact=sum(m['qty_ok'] and m['price_ok'] and m['fee_ok'] for m in matches),
                  only_run=sorted(set(actual) - set(reference)), only_file=sorted(set(reference) - set(actual)))
    return counts, matches


def run_summary(path, reference):
    result, _ = compare_trades(path, reference)
    metrics = read(path / 'metrics.json')['metrics']
    request = read(path / 'request.json')
    daily = rows(path / 'daily_records.csv')
    values = np.array([float(r['total_value']) for r in daily])
    drawdowns = values / np.maximum.accumulate(values) - 1
    trough = int(drawdowns.argmin())
    peak = int(values[:trough+1].argmax())
    result.update(id=path.name, start=daily[0]['date'][:10], end=daily[-1]['date'][:10],
                  initial=request['initial_cash'], final=values[-1], days=len(daily), cash=float(daily[-1]['cash']),
                  cumulative=(values[-1] / request['initial_cash'] - 1) * 100,
                  cagr=((values[-1] / request['initial_cash']) ** (250 / len(daily)) - 1) * 100,
                  benchmark=float(daily[-1]['benchmark_returns_pct']), dd=100 * drawdowns[trough],
                  peak=daily[peak]['date'][:10], trough=daily[trough]['date'][:10],
                  sharpe=metrics['夏普比率'], params=request['extras'])
    for key, label in [('cumulative', '策略收益'), ('cagr', '策略年化收益'), ('dd', '最大回撤')]:
        require(abs(result[key] - metrics[label]) <= .00501, 'Metric mismatch ' + label)
    return result


def reconcile(path, reference, *, snapshot_path=None, review_dates=None, allow_resize=False):
    """Revalue the supplied fills independently, using only frozen raw bars and actions."""
    source = snapshot_path or path
    provider = DynamicProvider(source / 'prepared')
    try:
        return _revalue(path, reference, source, provider, review_dates, allow_resize)
    finally:
        provider._connection.close()


def _revalue(path, reference, source, provider, review_dates, allow_resize):
    data = provider.dataset
    snapshot = read(source / 'request.json')
    ledger = rows(path / 'daily_records.csv')
    audit = read(path / 'selection_audit.json')
    queries = read(path / 'financial_queries.json')
    qdays = data['calendar']
    idx = {day: i for i, day in enumerate(qdays)}
    days = [day for day in qdays if snapshot['start_date'] <= day <= snapshot['end_date']]
    require([r['date'][:10] for r in ledger] == days, 'Unexpected daily calendar')
    expected = review_dates if review_dates is not None else [
        d for i, d in enumerate(days) if i == 1 or (i > 1 and d[:7] != days[i - 1][:7])]
    require([r['date'] for r in audit] == expected, 'Unexpected rebalance schedule')
    require(len(queries) == len(audit), 'Unexpected additional financial queries')

    @lru_cache(None)
    def bars(symbol):
        with np.load(source / 'prepared/market' / (jq(symbol) + '.npz')) as array:
            return array['values']

    actions = defaultdict(list)
    for s, events in provider.actions.items():
        for event in events:
            actions[event['date']].append((qmt(s), event))
    positions = defaultdict(dict)
    for row in rows(path / 'daily_positions.csv'):
        positions[row['date'][:10]][qmt(row['code'])] = int(float(row['amount']))
    orders = defaultdict(list)
    for (time, code, side), values in reference.items():
        orders[time[:10]].append((code, side, *values))
    require(set(orders) <= set(expected), 'Trades outside the review schedule')
    cash, pos = float(snapshot['initial_cash']), {}
    fees = tax_paid = payouts = max_error = slippage = 0.
    dividend_count = 0
    curve, lots, annual = [], {}, {}
    benchmark_base = bars('000001.SH')[idx[days[0]] - 1, 3]
    for day, row in zip(days, ledger):
        i = idx[day]
        for code, action in actions[day]:
            if code in pos:
                require(not any(action[k] for k in ('stock_bonus', 'stock_gift', 'allot_num')),
                        'Ledger requires explicit split/rights processing')
                amount = pos[code] * action['interest']
                if amount:
                    dividend_count += 1
                    payouts += amount
                    cash += amount
        for code, side, qty, displayed, commission, tax, cost in sorted(
                orders.get(day, ()), key=lambda r: r[1] != 'SELL'):
            quote = bars(code)[i]
            require(not quote[6] and quote[0] > 0, 'Trade on unavailable day ' + day + code)
            fill = quote[0] * (1.001 if side == 'BUY' else .999)
            require(abs(fill - displayed) <= .00005001, 'Open mismatch ' + day + code)
            gross = fill * qty
            slippage += abs(fill - quote[0]) * qty
            require(abs(max(5., gross * .00025) - commission) < .000001, 'Commission mismatch ' + day + code)
            require(abs((0 if side == 'BUY' else .001 * gross) - tax) < .000001, 'Tax mismatch ' + day + code)
            fees += commission
            tax_paid += tax
            if side == 'SELL':
                held = pos.pop(code, 0)
                require(held == qty or (allow_resize and 0 < qty < held), 'Sold stock not held ' + day + code)
                if held > qty:
                    pos[code] = held - qty
                cash += gross - cost
            else:
                require((allow_resize or code not in pos) and qty % 100 == 0,
                        'Unexpected reference add-on ' + day + code)
                pos[code] = pos.get(code, 0) + qty
                cash -= gross + cost
            require(cash >= -1e-6, 'Negative cash ' + day)
        require(pos == positions[day], 'Daily position mismatch ' + day)
        value = sum(qty * bars(code)[i, 3] for code, qty in pos.items())
        total = value + cash
        benchmark = (bars('000001.SH')[i, 3] / benchmark_base - 1) * 100
        require(abs(benchmark - float(row['benchmark_returns_pct'])) < .000001, 'Benchmark mismatch ' + day)
        errors = [abs(float(row[k]) - amount) for k, amount in
                  [('total_value', total), ('cash', cash), ('positions_value', value)]]
        max_error = max(max_error, *errors)
        require(max(errors) < .01, 'Ledger error over one cent ' + day)
        if day in expected:
            lots[day] = pos.copy()
        curve.append([day, round(float(row['returns_pct']), 5), round(benchmark, 5), round(cash, 2), len(pos)])
        annual[day[:4]] = (day, total, 1 + benchmark / 100)
    performance = []
    basis, benchmark_prev = snapshot['initial_cash'], 1.
    for year, (end, total, b) in annual.items():
        performance.append([year, end, (total / basis - 1) * 100, (b / benchmark_prev - 1) * 100])
        basis, benchmark_prev = total, b
    require(abs(sum(float(r['cash_in']) for r in rows(path / 'dividend_split_events.csv')) - payouts) < .01,
            'Dividend amount mismatch')
    counts, trades = compare_trades(path, reference)
    require(counts['n'] == counts['exact'] == len(reference), 'Reference trade mismatch')
    sequences = defaultdict(list)
    for time, s, side in trade_map(rows(path / 'trades.csv')):
        sequences[time, side].append(s)
    file_sequences = defaultdict(list)
    for time, s, side in reference:
        file_sequences[time, side].append(s)
    out_of_order = [(t, side) for (t, side), codes in file_sequences.items() if codes != sequences[t, side]]
    for m, q in zip(audit, queries):
        day = m['date']
        i = idx[day]
        require(q['asof'] == m['asof'] == qdays[i-1], 'Financial cutoff mismatch ' + day)
        require(lots[day] == {qmt(code): n for code, n in m['after'].items()}, 'Holdings mismatch ' + day)
        index = bars('000300.SH')[i-220:i, 3]
        height = (index[-5:].mean() - index.min()) / (index.max() - index.min())
        require(abs(height - m['height']) < 1e-8, 'Index cutoff mismatch ' + day)
        require(m['selected'] == [r['code'] for r in m['top'][:6]], 'Rank mismatch ' + day)
        population = set(provider.get_index_stocks('000300.XSHG', day))
        for r in m['top']:
            s = r['code']
            require(s in population and s.startswith(('60', '00')) and not provider.st.is_st(qmt(s), day)
                    and not bars(s)[i, 6], 'Ineligible candidate ' + day + s)
            require(r['publication_date'] <= int(q['asof'].replace('-', '')), 'Unpublished report ' + day + s)
    return dict(orders=trades, monthly=audit, curve=curve, annual=performance,
                proof=dict(ledger_error=max_error, dividends=payouts, distributions=dividend_count, slippage=slippage,
                           commission=fees, tax=tax_paid, count=len(reference), stocks=len({k[1] for k in reference}),
                           trade_dates=len(orders), buys=sum(k[2] == 'BUY' for k in reference),
                           holdings=dict(Counter(len(v) for v in lots.values())),
                           regimes=dict(Counter(m['temperature'] for m in audit)),
                           complete=sum(m['complete'] for m in audit), pool=sum(m['pool'] for m in audit),
                           reordering=out_of_order, missing_files=data['missing'],
                           symbols=len(data['symbols']), dataset=provider.manifest['dataset_key']))


def verify_replay(source, replay):
    validation = read(replay / 'replay_validation.json')
    require(validation['source_run'] == source.name and validation['network_fallback'] is False,
            'Replay used an unexpected source')
    names = sorted(p.name for p in source.glob('*.csv')) + ['selection_audit.json', 'financial_queries.json']
    hashes = {name: sha(source / name) for name in names}
    require(all(sha(replay / name) == value for name, value in hashes.items()), 'Replay output changed')
    require(read(source / 'metrics.json')['metrics'] == read(replay / 'metrics.json')['metrics'],
            'Replay performance changed')
    return dict(id=replay.name, hashes=hashes, offline=True)


def make_report(main, reference_path, others, replay=None, coverage=None):
    reference_rows = rows(reference_path)
    # The supplied export is in reverse chronological order, including ties.
    if reference_rows[0]['交易时间'] > reference_rows[-1]['交易时间']:
        reference_rows.reverse()
    ref = trade_map(reference_rows, reference=True)
    result = reconcile(main, ref)
    result['reference_sha256'] = sha(reference_path)
    result['strategy_sha256'] = source_digest(main)
    result['cases'] = {'main': run_summary(main, ref)}
    result['cases']['main']['months'] = len(result['monthly'])
    if replay:
        result['replay'] = verify_replay(main, replay)
    if coverage:
        result['coverage'] = read(coverage)
    common = result['monthly']
    for label, path in others.items():
        require(result['strategy_sha256'] == source_digest(path), 'Strategy source changed ' + label)
        variant = run_summary(path, ref)
        audit = read(path / 'selection_audit.json')
        variant['months'] = sum(a['date'] == b['date'] and set(a['after']) == set(b['after'])
                                for a, b in zip(audit, common))
        if label == 'strict':
            require(max(len(a['after']) for a in audit) <= 5, 'Strict-five cap was exceeded')
            require([a['selected'] for a in audit] == [a['selected'] for a in common],
                    'Strict-five selection changed')
            result['strict_curve'] = [float(r['returns_pct']) for r in rows(path / 'daily_records.csv')]
        if label == 'october':
            require(variant['days'] > result['cases']['main']['days'], 'No new sessions in extension')
            rows0 = rows(main / 'daily_records.csv')
            rows1 = rows(path / 'daily_records.csv')
            require(rows1[:len(rows0)] == rows0, 'Extending the data changed the historical path')
            require(audit == common and sha(path / 'trades.csv') == sha(main / 'trades.csv'),
                    'October extension contains extra or altered trades')
        result['cases'][label] = variant
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference', type=Path, required=True)
    parser.add_argument('--main', required=True)
    parser.add_argument('--out', required=True, type=Path)
    labels = ('strict', 'raw', 'rounded', 'october')
    for label in (*labels, 'replay'):
        parser.add_argument('--' + label)
    parser.add_argument('--coverage', type=Path)
    args = parser.parse_args()
    other = {k: run_path(getattr(args, k)) for k in labels if getattr(args, k)}
    result = make_report(run_path(args.main), args.reference, other,
                         run_path(args.replay) if args.replay else None, args.coverage)
    args.out.mkdir(exist_ok=True, parents=True)
    payload = json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    (args.out / 'reconciliation.json').write_text(payload + '\n', encoding='utf-8')
    template = Path(__file__).with_name('white_horse_report.html')
    (args.out / 'report.html').write_text(template.read_text(encoding='utf-8').replace(
        '__EVIDENCE__', payload.replace('<', r'\u003c')), encoding='utf-8')
    print(json.dumps({k: result[k] for k in ('cases', 'proof')}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
