"""Read-only QMT technical-method diagnostic, with frozen report boundaries.

This command never places orders, calls Hermes or modifies a research database.
It does not claim strict reproduction of five reports from index prices.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
import numpy as np
import pandas as pd
from quantradar2.data_health import qmt_roots
from quantradar2.qmt_files import read_file, provenance
from quantradar2.policy_flow import default_price_signals, default_technical_signals, capitalized_diagnostic_account

ROOT = Path(__file__).resolve().parents[1]
INDEXES = [
    ('000001.SH', '1990-12-20'), ('000300.SH', '2002-01-07'),
    ('000905.SH', '2005-01-04'), ('000016.SH', '2004-01-02'),
    ('399006.SZ', '2010-06-01'), ('399001.SZ', '1991-04-04'),
    ('000688.SH', '2020-01-02'), ('000852.SH', '2005-01-04'),
]


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2,
                               allow_nan=False) + '\n', encoding='utf-8')


def audit_account(ledger, cost_bps):
    """Independent scalar cash/unit account at each next-close execution."""
    initial_cash = float(ledger.equity_cny.iloc[0])
    cash, units = initial_cash, 0.
    error = 0.
    previous_target = 0.
    signal = ledger.signal.fillna(0).tolist()
    for i, row in enumerate(ledger.itertuples()):
        target = signal[i - 1] if i else 0.
        if target != previous_target:
            value = cash + units * row.close
            if target == 1:
                cash, units = 0., value * (1 - cost_bps / 1e4) / row.close
            else:
                cash, units = value * (1 - cost_bps / 1e4), 0.
        value = cash + units * row.close
        error = max(error, abs(value / initial_cash - row.nav),
                    abs(cash - row.cash_cny) / initial_cash,
                    abs(units * row.close - row.market_value_cny) / initial_cash)
        previous_target = target
    return error


def run(output, all_defaults=False, macd_dea=None, cci_deviation=None, initial_cash=100000.):
    if all_defaults and (macd_dea is None or cci_deviation is None):
        raise ValueError('All-default diagnostics require explicit MACD DEA and CCI conventions')
    output.mkdir(parents=True, exist_ok=True)
    inputs = output / 'inputs'
    ledgers = output / 'ledgers'
    inputs.mkdir(exist_ok=True)
    ledgers.mkdir(exist_ok=True)
    coverage, metrics, audits = [], [], []
    for security, report_start in INDEXES:
        code, market = security.split('.')
        paths = [r / market / '86400' / (code + '.DAT') for r in qmt_roots()]
        path = next((p for p in paths if p.is_file()), None)
        if path is None:
            coverage.append(dict(security=security, status='missing'))
            continue
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        rows = read_file(path)
        if hashlib.sha256(path.read_bytes()).hexdigest() != before:
            raise ValueError('QMT source changed during snapshot')
        frame = pd.DataFrame(rows).set_index('date')
        frame = frame.loc[(frame.index >= report_start) & (frame.index <= '2021-07-21')]
        if len(frame) < 30:
            coverage.append(dict(security=security, status='insufficient_history'))
            continue
        close = frame.close.astype(float)
        frame.to_csv(inputs / (security + '.csv'), float_format='%.15g', lineterminator='\n')
        coverage.append(dict(security=security, source=str(path), sha256=before,
            report_start=report_start, actual_start=str(frame.index[0]),
            actual_end=str(frame.index[-1]), observations=len(frame),
            start_matches=frame.index[0] == report_start,
            status='alternative_source_unqualified_calendar',
            calendar_coverage='not proven by matching first/last dates'))
        if all_defaults:
            bad = frame[(frame.high < frame.close) | (frame.low > frame.close) |
                        (frame.high < frame.low) | (frame.low <= 0)]
            if not bad.empty:
                coverage[-1].update(status='rejected_inconsistent_ohlc',
                    invalid_rows=len(bad), invalid_dates=list(bad.index))
                bad.to_csv(inputs / (security + '-rejected-ohlc.csv'),
                           float_format='%.15g', lineterminator='\n')
                continue
        compute = (lambda data: default_technical_signals(data, macd_dea=macd_dea,
            cci_deviation=cci_deviation)) if all_defaults else (lambda data: default_price_signals(data.close))
        signals = compute(frame)
        # Future perturbation must not alter any earlier input-derived signal.
        cut = len(close) * 3 // 4
        changed = frame.copy()
        changed.loc[changed.index[cut:], ['close', 'high', 'low']] *= 2
        causal = signals.iloc[:cut].equals(compute(changed).iloc[:cut])
        for name in signals:
            for cost in (0, 20):
                result, ledger = capitalized_diagnostic_account(close, signals[name],
                    cost_bps=cost, initial_cash=initial_cash)
                error = audit_account(ledger, cost)
                if error > 1e-8 or not causal:
                    raise ValueError('Independent cash or causality audit failed')
                label = f'{security}-{name}-{cost}bp'
                ledger.to_csv(ledgers / (label + '.csv'), float_format='%.15g', lineterminator='\n')
                metrics.append(dict(security=security, indicator=name, **result))
                audits.append(dict(account=label, independent_max_nav_error=error,
                                   causal_future_perturbation=causal))
        baseline, ledger = capitalized_diagnostic_account(close, pd.Series(1., index=close.index),
            initial_cash=initial_cash)
        error = audit_account(ledger, 0)
        if error > 1e-8:
            raise ValueError('Independent baseline cash audit failed')
        label = f'{security}-BUY_HOLD_NEXT_CLOSE-0bp'
        ledger.to_csv(ledgers / (label + '.csv'), float_format='%.15g', lineterminator='\n')
        audits.append(dict(account=label, independent_max_nav_error=error,
                           causal_future_perturbation=True))
        metrics.append(dict(security=security, indicator='BUY_HOLD_NEXT_CLOSE', **baseline))
    # Only the pre-frozen four MA20 exhibit values are compared here.
    local = next((r for r in metrics if r['security'] == '000001.SH' and
                  r['indicator'] == 'MA' and r['cost_bps'] == 0), None)
    differences = []
    for key, target, tolerance in [('annual_return', .2484, .00005),
            ('volatility', .2968, .00005), ('sharpe', .84, .005),
            ('max_drawdown', .3678, .00005)]:
        value = local[key] if local else None
        differences.append(dict(metric=key, target=target, actual=value,
            tolerance=tolerance, difference=value-target if value is not None else None,
            within_display_tolerance=abs(value-target)<=tolerance if value is not None else False,
            strict_reproduced=False))
    result = dict(status='partial_method_diagnostic', strict_reports_passed=0,
        etf_qualified=False, initial_cash=initial_cash, currency='CNY',
        implemented_default_indicators=14 if all_defaults else 5,
        required_default_indicators=14, coverage=coverage, metrics=metrics,
        frozen_target_comparisons=differences, assumptions=dict(source='QMT, not Wind',
            execution='signal t close -> execute t+1 close -> earns t+1 to t+2',
            positions='fractional index, 0/1 long-only; warmup cash',
            std_ddof=1, annual_days=250, risk_free=0,
            costs='0 and 20bp per side diagnostic, no minimum commission',
            missing_conventions='not resolved from source; not tuned to fit exhibit'))
    if all_defaults:
        result['assumptions'].update(macd_dea=macd_dea, cci_deviation=cci_deviation,
            ema='adjust=False; first value seed; full-window min_periods',
            kdj='seed K=D=50; flat range RSV=50; smoothing alpha=1/3',
            dma='both lines positive/negative and same-day increasing/decreasing',
            cci='TP=close, strict crossings at -100/+100; ties hold')
    dump(output / 'result.json', result)
    dump(output / 'audit.json', dict(passed=True, account_audits=audits,
         parser=provenance(), no_orders=True, external_model_calls=0,
         implementation_sha256={str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in [Path(__file__).resolve(), ROOT/'backend/quantradar2/policy_flow.py']},
         libraries=dict(numpy=np.__version__, pandas=pd.__version__),
         caveat='Method audit only; not five-report acceptance or ETF qualification'))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'var/china-etf-policy/diagnostic')
    parser.add_argument('--check-inputs', type=Path,
                        help='Inspect external CSV export folder only; does not run diagnostics')
    parser.add_argument('--all-defaults', action='store_true')
    parser.add_argument('--macd-dea', choices=['sma', 'ema'])
    parser.add_argument('--cci-deviation', choices=['absolute', 'printed_signed'])
    parser.add_argument('--initial-cash', type=float, default=100000.)
    args = parser.parse_args()
    if args.check_inputs is not None:
        from quantradar2.policy_intake import inspect_inputs
        args.output.mkdir(parents=True, exist_ok=True)
        gate = inspect_inputs(args.check_inputs)
        dump(args.output / 'data-gate.json', gate)
        print(json.dumps(dict(status=gate['status'], optimization_allowed=False,
                             datasets={r['dataset']: r['status'] for r in gate['datasets']})))
        sys.exit(2)
    if args.all_defaults and args.output.resolve() == (ROOT / 'var/china-etf-policy/diagnostic').resolve():
        parser.error('Use a new --output directory to preserve the frozen five-indicator run')
    if (args.output / 'result.json').exists():
        parser.error('Output already contains a frozen result; choose a new --output directory')
    result = run(args.output, args.all_defaults, args.macd_dea, args.cci_deviation, args.initial_cash)
    print(json.dumps(dict(status=result['status'], accounts=len(result['metrics']),
        strict_reports_passed=0, etf_qualified=False)))
