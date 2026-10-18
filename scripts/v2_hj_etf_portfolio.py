"""Frozen-file BulletTrade experiment; never connect to QMT or the application API."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
OUT = ROOT / 'docs/research/hj-etf-01-phase2'
SYMBOL = '510500.XSHG'


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding='utf-8')


def cases():
    result = [{'key': 'signal_no_stop', 'mode': 'signal', 'stop': 0.},
              {'key': 'signal_stop8', 'mode': 'signal', 'stop': .08},
              {'key': 'buy_hold', 'mode': 'hold', 'stop': 0.},
              {'key': 'cash', 'mode': 'cash', 'stop': 0.},
              {'key': 'matched_state', 'mode': 'matched', 'stop': 0.}]
    result += [{'key': f'sensitivity_{t}_{c}', 'mode': 'signal', 'stop': 0.,
                'threshold': t, 'cooldown': c} for t in [1.5, 2., 3.] for c in [0, 20, 60]
               if (t, c) != (2., 60)]
    result += [{'key': f'cost_{m}x', 'mode': 'signal', 'stop': 0., 'cost_multiplier': m} for m in [2, 3]]
    return result


def matched_entries(raw, calendar):
    """Retrospective outcome-blind state matching, not an independent test."""
    import numpy as np
    import pandas as pd
    x = raw.copy()
    x['return20'] = x.close / x.close.shift(20) - 1
    x['vol20'] = x.close.pct_change().rolling(20).std() * np.sqrt(250)
    # 20-day trend is available at the original study's November warmup.
    x['trend_up'] = x.close >= x.close.rolling(20).mean()
    x['ratio'] = x.money / x.money.shift(1).rolling(20).mean()
    x['index'] = np.arange(len(x))
    eligible = x[(x.index >= '2019-01-01') & (x.index <= '2026-10-14')].dropna()
    events = []
    last = -100000
    for date, row in eligible.iterrows():
        if row.ratio >= 2 and row['index'] - last > 60:
            events.append((date, row)); last = row['index']
    pool = eligible[eligible.ratio < 2]
    selected = []
    for date, event in events:
        # Fixed state bins, same calendar year, and 60-record spacing. Never
        # inspect outcomes; report distance and unmatched events explicitly.
        decline_bin = lambda r: -1 if r <= -.05 else 1 if r >= .05 else 0
        candidates = pool[(pool.index.year == date.year) & (pool.trend_up == event.trend_up)]
        candidates = candidates[candidates.return20.map(decline_bin) == decline_bin(event.return20)]
        candidates = candidates[(candidates.vol20 >= .8 * event.vol20) & (candidates.vol20 <= 1.2 * event.vol20)]
        candidates = candidates[[all(abs(row['index'] - old['control_index']) > 60 for old in selected if old.get('control_index') is not None)
                                 for _, row in candidates.iterrows()]] if len(candidates) else candidates
        candidates = candidates[candidates['index'] + 20 < len(raw)]
        if candidates.empty:
            selected.append({'signal_date': str(date.date()), 'status': 'unmatched', 'control_index': None})
            continue
        distance = abs(candidates.return20 - event.return20) / .05 + abs(candidates.vol20 - event.vol20) / .1
        control_date = distance.sort_values(kind='stable').index[0]
        control = candidates.loc[control_date]
        entry = raw.index[int(control['index']) + 1]
        selected.append({'signal_date': str(date.date()), 'status': 'matched',
                         'control_date': str(control_date.date()), 'entry_date': str(entry.date()),
                         'control_index': int(control['index']), 'distance': float(distance.loc[control_date]),
                         'event_return20': float(event.return20), 'control_return20': float(control.return20),
                         'event_vol20': float(event.vol20), 'control_vol20': float(control.vol20),
                         'event_trend_up': bool(event.trend_up), 'control_trend_up': bool(control.trend_up)})
    return selected


def freeze():
    import numpy as np
    import pandas as pd
    from quantradar2.prepared import decode_frame, encode_frame, save_snapshot, load_snapshot
    from quantradar2.runtime import engine_identity
    if (OUT / 'DESIGN.json').exists():
        raise RuntimeError('Frozen design already exists')
    official = json.loads((OUT / f'evidence/{SYMBOL}-official.json').read_text(encoding='utf-8'))
    raw = decode_frame(official)
    actions = json.loads((OUT / f'evidence/{SYMBOL}-actions.json').read_text(encoding='utf-8'))
    old = ROOT / 'var/quantradar2/runs/64732f339486429ab8f624c60c85f834/prepared'
    archive, _ = load_snapshot(old)
    first_calendar = pd.read_csv(ROOT / 'docs/research/etf-volume-event-study/calendar.csv')
    # Fixed phase-one official calendar, no live queries.
    calendar = first_calendar.iloc[:, 0].astype(str).tolist()
    sessions = [d for d in calendar if '2019-01-01' <= d <= '2026-10-14']
    if len(raw) != len(calendar) or raw.index.strftime('%Y-%m-%d').tolist() != calendar:
        raise ValueError('510500 daily/calendar mismatch')
    source = (ROOT / 'examples/v2/hj_etf_phase2.py').read_bytes()
    # Raw mode is used by strategy and execution. Pre is needed for engine
    # benchmark/reporting only: compute from disclosed QMT events/ex-reference.
    pre = raw.copy()
    original = pd.read_csv(ROOT / 'docs/research/etf-volume-event-study/prices_raw.csv')
    # Do not invent pre-close fields absent from the frozen subset. Use the
    # verified events' published QMT adjustment dr as the explicit model input.
    factor = np.ones(len(raw))
    for event in actions:
        factor[raw.index < pd.Timestamp(event['date'])] /= float(event['qmt_dr'])
    for col in ['open', 'high', 'low', 'close']:
        pre[col] = np.round(pre[col].to_numpy() * factor, 3)
    pre['volume'] = np.round(pre.volume / factor)
    # Minimal identity metadata, explicitly static and not PIT-qualified. No
    # present-day share totals, limits or ST state inserted into history.
    info = {'code': SYMBOL, 'name': '510500', 'display_name': '中证500ETF南方', 'type': 'fund',
            'start_date': '2013-03-15', 'end_date': '2099-12-31', 'PriceTick': .001}
    dataset = {'lower': calendar[0], 'upper': '2026-10-21', 'run_start': '2019-01-01',
               'run_end': '2026-10-14', 'reference_date': '2026-10-14', 'warmup_bars': 84,
               'consistent_fund_reference': True,
               'calendar': sorted(set(calendar + [d for d in archive['calendar'] if '2026-10-14' < d <= '2026-10-21'])),
               'prices': {SYMBOL: {'raw': official, 'pre': encode_frame(pre), 'anchored': encode_frame(pre)}},
               'events': {SYMBOL: actions}, 'info': {SYMBOL: {d: info for d in sessions}},
               'limitations': 'CONDITIONAL model: QMT action precision, ex-date cash, static fund identity, estimated limits'}
    # Interval extends only for engine calendar/pause checks; prices are never
    # forward-filled or invented beyond the observed end.
    matched = matched_entries(raw, calendar)
    pd.DataFrame(matched).to_csv(OUT / 'matched_dates.csv', index=False)
    design = {'frozen_at': pd.Timestamp.now(tz='Asia/Shanghai').isoformat(),
              'sample_end': '2026-10-14', 'exploratory': True, 'cases': cases(),
              'initial_cash': 500000, 'allocation': .99, 'volume_cap': .01,
              'fee': '0.0003 each side, minimum 5 yuan each order, zero fund stamp tax',
              'slippage': 'FixedSlippage(0.001 yuan); 2x/3x sensitivity included',
              'stop': '8% vs ledger adjusted cost, close confirmation -> next open; no intraday fill assertion',
              'expiry': 'entry day=1; day20 close auction model, partial/rejected sell retried next open',
              'failed_entry': 'no retry after its next-open opportunity',
              'cash': 'zero interest', 'terminal': 'mark remaining holdings, no fictitious terminal liquidation',
              'engine': engine_identity(), 'source_sha256': hashlib.sha256(source).hexdigest(),
              'strict_tradable_gate': 'BLOCKED; all outputs conditional',
              'sessions': sessions, 'matched_entry_dates': [x['entry_date'] for x in matched if x['status'] == 'matched']}
    save_snapshot(OUT / 'prepared', dataset, {'study': 'HJ-ETF-01 phase2', 'design_source_sha256': design['source_sha256']})
    dump(OUT / 'DESIGN.json', design)


def run_case(key, replay=False):
    from quantradar2.prepared import PreparedProvider
    from quantradar2.compat_engine import JoinQuantBacktestEngine
    from bullet_trade.data.api import set_data_provider
    from bullet_trade.core.analysis import generate_report
    design = json.loads((OUT / 'DESIGN.json').read_text(encoding='utf-8'))
    stress = json.loads((OUT / 'STRESS_DESIGN.json').read_text(encoding='utf-8'))['cases'] if (OUT / 'STRESS_DESIGN.json').exists() else []
    supplemental = json.loads((OUT / 'SUPPLEMENTAL_DESIGN.json').read_text(encoding='utf-8'))['cases'] if (OUT / 'SUPPLEMENTAL_DESIGN.json').exists() else []
    case = next(x for x in design['cases'] + stress + supplemental if x['key'] == key)
    directory = OUT / ('replay' if replay else 'runs') / key
    if directory.exists():
        if (directory / 'DONE.json').exists():
            raise RuntimeError('Completed run exists; preserve it')
        import time
        archived = OUT / 'failed' / (key + '-' + str(time.time_ns()))
        if not directory.resolve().is_relative_to(OUT.resolve()) or not archived.resolve().is_relative_to(OUT.resolve()):
            raise ValueError('Unsafe archive path')
        archived.parent.mkdir(parents=True, exist_ok=True)
        directory.rename(archived)
    directory.mkdir(parents=True)
    source = (ROOT / 'examples/v2/hj_etf_phase2.py').read_bytes()
    if hashlib.sha256(source).hexdigest() != design['source_sha256']:
        raise ValueError('Frozen strategy changed')
    (directory / 'strategy.py').write_bytes(source)
    extras = dict(case, sessions=design['sessions'], entry_dates=design['matched_entry_dates'])
    if case.get('entry_dates') is not None:
        extras['entry_dates'] = case['entry_dates']
    dump(directory / 'request.json', extras)
    class RawExecutionProvider(PreparedProvider):
        """Research-only dynamic reference adapter, using frozen QMT actions.

        The application PreparedProvider intentionally supports a single fixed
        reference; raw-price current-data needs the day's reference instead.
        Neither the existing provider nor engine is modified.
        """
        def get_split_dividend(self, *args, **kwargs):
            from datetime import date
            events = super().get_split_dividend(*args, **kwargs)
            # Native engine compares action date to datetime.date. JSON archive
            # uses ISO strings; normalize at this study adapter boundary.
            for event in events:
                event['date'] = date.fromisoformat(str(event['date'])[:10])
            return events

        def get_price(self, security, **kwargs):
            import numpy as np
            import pandas as pd
            reference = kwargs.get('pre_factor_ref_date')
            if kwargs.get('fq', 'pre') == 'pre' and reference is not None:
                requested = dict(kwargs, fq='none', pre_factor_ref_date=None)
                frame = super().get_price(security, **requested)
                factor = np.ones(len(frame))
                ref = pd.Timestamp(reference).normalize()
                for event in self.dataset['events'][self.security(security)]:
                    event_day = pd.Timestamp(event['date'])
                    if event_day <= ref:
                        factor[frame.index < event_day] /= float(event['qmt_dr'])
                    else:
                        factor[frame.index >= event_day] *= float(event['qmt_dr'])
                for field in ['open', 'high', 'low', 'close']:
                    if field in frame:
                        frame[field] = np.round(frame[field].to_numpy() * factor, 3)
                if 'volume' in frame:
                    frame['volume'] = np.round(frame.volume / factor)
                return frame
            return super().get_price(security, **kwargs)
    provider = RawExecutionProvider(OUT / 'prepared', None)
    if case.get('stress_zero_volume_date'):
        import pandas as pd
        for variant in provider.prices[SYMBOL].values():
            variant.loc[pd.Timestamp(case['stress_zero_volume_date']), 'volume'] = 0
        dump(directory / 'synthetic_stress.json', {'zero_volume_date': case['stress_zero_volume_date'],
            'historical_claim': False, 'purpose': 'zero executable liquidity; exercise rejection/retry without modifying engine'})
    # Native engine asks for 60 calendar sessions before its first day even
    # though this strategy needs only 21 price bars. Supplement only earlier
    # dates from the already checksummed official archive; do not invent bars.
    from quantradar2.prepared import load_snapshot
    archive_path = ROOT / 'var/quantradar2/runs/64732f339486429ab8f624c60c85f834/prepared'
    archived_calendar, calendar_meta = load_snapshot(archive_path)
    earlier = [d for d in archived_calendar['calendar'] if d < provider.dataset['lower']]
    provider.dataset['calendar'] = sorted(set(earlier + provider.dataset['calendar']))
    provider.dataset['lower'] = provider.dataset['calendar'][0]
    dump(directory / 'calendar-supplement.json', {'source_dataset_sha256': calendar_meta['sha256'], 'earlier_dates': earlier})
    set_data_provider(provider)
    # Fixed reference for benchmark, no clock-dependent anchor.
    bootstrap = directory / 'bootstrap.py'
    bootstrap.write_text('exec(compile(open(' + repr(str(directory / 'strategy.py')) + ", encoding='utf-8').read(), 'hj_etf_phase2.py', 'exec'), globals())\n"
                         + "_initialize = initialize\ndef initialize(context):\n    from datetime import date\n    set_option('fq_ref_date', date(2026,10,14))\n    _initialize(context)\n", encoding='utf-8')
    result = JoinQuantBacktestEngine(strict_data=True, strategy_file=str(bootstrap), start_date='2019-01-01',
                 end_date='2026-10-14', frequency='day', initial_cash=500000, benchmark=SYMBOL,
                 extras=extras, log_file=str(directory / 'backtest.log')).run()
    if provider._connection.errors:
        raise RuntimeError(provider._connection.errors)
    log = (directory / 'backtest.log').read_text(encoding='utf-8', errors='replace')
    if '[ERROR]' in log:
        raise RuntimeError('Engine errors; inspect preserved log')
    generate_report(result, output_dir=str(directory), gen_images=False, gen_csv=True, gen_html=False)
    from quantradar2.runner import plain
    from bullet_trade.core.settings import get_settings
    dump(directory / 'corporate_events.json', plain(result.get('events', [])))
    settings = get_settings()
    dump(directory / 'settings.json', {name: plain(getattr(settings, name, None)) for name in
        ['options', 'order_cost', 'order_cost_overrides', 'slippage', 'slippage_map']})
    dump(directory / 'DONE.json', {'case': key, 'offline': True, 'used': sorted(map(str, provider._connection.used))})
    print('DONE', key, flush=True)


def run_all():
    design = json.loads((OUT / 'DESIGN.json').read_text(encoding='utf-8'))
    stress = json.loads((OUT / 'STRESS_DESIGN.json').read_text(encoding='utf-8'))['cases'] if (OUT / 'STRESS_DESIGN.json').exists() else []
    supplemental = json.loads((OUT / 'SUPPLEMENTAL_DESIGN.json').read_text(encoding='utf-8'))['cases'] if (OUT / 'SUPPLEMENTAL_DESIGN.json').exists() else []
    for case in design['cases'] + stress + supplemental:
        if (OUT / 'runs' / case['key'] / 'DONE.json').exists():
            continue
        console = OUT / 'console'
        console.mkdir(exist_ok=True)
        with (console / (case['key'] + '.log')).open('wb') as log:
            proc = subprocess.run([sys.executable, __file__, 'case', '--key', case['key']], cwd=ROOT,
                                  stdout=log, stderr=subprocess.STDOUT,
                                  creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if proc.returncode:
            raise RuntimeError('Failed preserved case: ' + case['key'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['freeze', 'all', 'case', 'replay'])
    parser.add_argument('--key')
    args = parser.parse_args()
    {'freeze': freeze, 'all': run_all, 'case': lambda: run_case(args.key),
     'replay': lambda: run_case(args.key, replay=True)}[args.action]()
