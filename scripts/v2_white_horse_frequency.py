"""Offline comparisons on one existing, verified Big QMT snapshot.

Use one new process per case so no strategy globals can carry across cases.
Only the comparison directory is written. No QMT or order service is used.
"""
from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
EXAMPLES = ROOT / 'examples/v2'
OFFSETS = dict(tuesday=1, wednesday=2, thursday=3, friday=4)
SIZING = ('', '_strict', '_equal')
PRIMARY = tuple(day + sizing for sizing in SIZING for day in ('monthly', 'weekly'))
WEEKDAY = tuple(day + sizing for sizing in SIZING for day in OFFSETS)
# Post-hoc concentration check only. Keep these separate from the frequency tests.
OMITTED = '603986.XSHG'
DIAGNOSTIC = tuple('omit_' + case for case in PRIMARY)
CASES = PRIMARY + WEEKDAY + DIAGNOSTIC


def trade(context, quotes, candidates):
    """Rebalance both retained and newly bought names toward equal weights."""
    before = holdings(context)
    cash = float(context.portfolio.available_cash)
    opening_equity = cash + sum(n * quotes[s].last_price for s, n in before.items())
    # Keep the same 1% cash reserve and round buys down to exchange lots.
    budget = .99 * opening_equity / TARGET
    skipped = {}
    for s, n in before.items():
        q = quotes[s]
        target = affordable_lot(q.last_price, budget) if s in candidates[:BUFFER] else 0
        if n <= target:
            continue
        if q.paused or q.last_price <= q.low_limit:
            skipped[s] = 'sell_paused_or_lower_limit'
            continue
        bar = get_price(s, end_date=context.previous_date, count=1, frequency='daily',
                        fields=['close', 'high_limit'], fq='none').iloc[-1]
        if bar['close'] >= bar['high_limit']:
            skipped[s] = 'previous_limit_up'
            continue
        order_target(s, target)
    retained = holdings(context)
    cash = float(context.portfolio.available_cash)
    # A retained number six occupies a slot. Blocked names outside the
    # buffer remain untouched and consume a slot until actually sold.
    for s in candidates[:BUFFER]:
        if s not in retained and (s not in candidates[:TARGET] or len(holdings(context)) >= TARGET):
            continue
        q = quotes[s]
        desired = affordable_lot(q.last_price, budget)
        delta = desired - retained.get(s, 0)
        if delta <= 0:
            continue
        if q.paused or q.last_price <= q.low_limit or q.last_price >= q.high_limit:
            skipped[s] = 'buy_paused_or_limit'
            continue
        amount = min(delta, affordable_lot(q.last_price, context.portfolio.available_cash))
        if amount > 0:
            order(s, amount)
        else:
            skipped[s] = 'below_one_lot'
    return dict(before=before, retained=retained, after=holdings(context), skipped=skipped,
                cash_after_sells=cash, budget=budget, cash_after_buys=float(context.portfolio.available_cash))


def source_for(case):
    if case not in CASES:
        raise ValueError('Unknown comparison case')
    if case in DIAGNOSTIC:
        source = source_for(case.removeprefix('omit_'))
        line = '    selected = ranked.code.tolist()[:BUFFER]'
        if source.count(line) != 1:
            raise ValueError('Unexpected ranking step')
        return source.replace(line, f'    ranked = ranked[ranked.code != "{OMITTED}"]\n' + line)
    weekly = not case.startswith('monthly')
    name = 'white_horse_weekly.py' if weekly else 'white_horse_rotation.py'
    source = (EXAMPLES / name).read_text('utf-8')
    if case.endswith('_equal'):
        first = source.index('def trade(')
        end = source.index('def rebalance(', first)
        source = source[:first] + inspect.getsource(trade) + '\n\n' + source[end:]
        source = source.replace('g.strict_five = False', 'g.strict_five = True')
        source = source.replace('"""白马冷热切换', '"""每期重新等权，最多五只 · 白马冷热切换', 1)
    day = case.split('_')[0]
    if day in OFFSETS:
        # Each boundary is the first trading session on/after the given weekday.
        # All cases enter on the same day. Do not rebalance twice in the first week.
        start = source.index('    # 首日建立')
        stop = source.index('    closes = get_price', start)
        offset = OFFSETS[day]
        schedule = f'''    if g.sessions == 1:
        return
    if g.sessions == 2:
        g.entry_week = today.isocalendar()[:2]
    else:
        if today.isocalendar()[:2] == g.entry_week:
            return
        if (today.toordinal() - 1 - {offset}) // 7 == (asof.toordinal() - 1 - {offset}) // 7:
            return
'''
        source = source[:start] + schedule + source[stop:]
        source = source.replace('每个自然周第一个交易日检查一次，周一休市时顺延。',
                                '每周' + '一二三四五'[offset] + '检查，休市时顺延至下一交易日。')
    return source


def read(path):
    return json.loads(path.read_bytes())


def run(snapshot_id, case, path):
    from bullet_trade.data.api import set_data_provider
    from bullet_trade.core.analysis import generate_report
    from quantradar2.compat_engine import JoinQuantBacktestEngine
    from quantradar2.dynamic_prepared import DynamicProvider
    from quantradar2.runner import write_json
    from quantradar2.runtime import Runtime, engine_identity

    original = Runtime.from_env().run_dir(snapshot_id)
    if read(original / 'completion.json')['status'] != 'SUCCEEDED':
        raise ValueError('A successful prepared monthly run is required')
    request = read(original / 'request.json')
    if request.get('execution_model') != 'daily_open_approximation' or request.get('frequency') != 'day':
        raise ValueError('The same daily-open execution model is required')
    if (original / 'strategy.py').read_text('utf8') != source_for('monthly'):
        raise ValueError('Unexpected monthly control source')
    identity = engine_identity()
    original_env = read(original / 'environment.json')
    for key in ('source_fingerprint', 'adapter_fingerprint', 'native_config_fingerprint', 'dependency_versions'):
        if original_env[key] != identity[key]:
            raise ValueError('Engine differs from the historical control: ' + key)
    provider = DynamicProvider(original / 'prepared')
    set_data_provider(provider)
    source = source_for(case)
    path.mkdir(exist_ok=False, parents=True)
    (path / 'strategy.py').write_text(source, encoding='utf8')
    template = (original / 'bootstrap.py').read_text('utf8')
    old_path = repr(str((original / 'strategy.py').resolve()))
    if template.count(old_path) != 2:
        raise ValueError('The stored bootstrap does not reference the control source')
    code = template.replace(old_path, repr(str((path / 'strategy.py').resolve())))
    (path / 'bootstrap.py').write_text(code, encoding='utf8')
    params = {'strict_five': True} if case.endswith('_strict') else {}
    write_json(path / 'case.json', dict(case=case, extras=params, control=snapshot_id,
               input_key=provider.manifest['dataset_key'], source_sha256=hashlib.sha256(source.encode()).hexdigest(),
               engine=identity['adapter_fingerprint'], start=request['start_date'], end=request['end_date']))
    engine = JoinQuantBacktestEngine(strict_data=True, strategy_file=str(path / 'bootstrap.py'),
              start_date=request['start_date'], end_date=request['end_date'], frequency=request['frequency'],
              initial_cash=request['initial_cash'], benchmark=request['benchmark'], extras=params,
              log_file=str(path / 'backtest.log'))
    try:
        result = engine.run()
        log = (path / 'backtest.log').read_text('utf-8', errors='replace')
        if provider._connection.errors or '[ERROR]' in log:
            raise ValueError('Provider or strategy call failed, inspect ' + str(path / 'backtest.log'))
        write_json(path / 'selection_audit.json', list(engine.dynamic_selection_audit.values()))
        write_json(path / 'financial_queries.json', provider.query_audit)
        generate_report(result, output_dir=str(path), gen_images=False, gen_csv=True, gen_html=False)
        audited = [*sorted(path.glob('*.csv')), path / 'selection_audit.json', path / 'financial_queries.json',
                   path / 'metrics.json', path / 'case.json', path / 'strategy.py']
        hashes = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in audited}
        write_json(path / 'hashes.json', hashes)
    finally:
        provider._connection.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot', required=True, help='Monthly workbench run ID')
    parser.add_argument('--case', choices=CASES, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    os.environ.setdefault('LOG_DIR', str(args.out.resolve()))
    run(args.snapshot, args.case, args.out.resolve() / args.case)


if __name__ == '__main__':
    main()
