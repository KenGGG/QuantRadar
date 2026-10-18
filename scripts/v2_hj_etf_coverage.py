"""Ten-ETF file coverage and share-evidence audit; qmt-parser only."""
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
OUT = ROOT / 'docs/research/hj-etf-01-phase2'
POOL = ['510050.XSHG', '510300.XSHG', '510310.XSHG', '510330.XSHG', '159919.XSHE',
        '510500.XSHG', '512100.XSHG', '588000.XSHG', '159915.XSHE', '159949.XSHE']


def audit():
    import pandas as pd
    from quantradar2.data_health import qmt_roots
    from quantradar2.qmt_files import read_file
    if (OUT / 'coverage.json').exists():
        raise RuntimeError('Coverage evidence exists; preserve it')
    calendar = pd.read_csv(ROOT / 'docs/research/etf-volume-event-study/calendar.csv').date.tolist()
    study = {d for d in calendar if d >= '2019-01-01'}
    results = []
    frames = []
    for symbol in POOL:
        code, exchange = symbol.split('.')
        market = 'SH' if exchange == 'XSHG' else 'SZ'
        matches = [r / market / '86400' / (code + '.DAT') for r in qmt_roots()]
        matches = [p for p in matches if p.is_file()]
        record = {'symbol': symbol, 'daily_files': list(map(str, matches)), 'finance_capital': []}
        for path in matches:
            before = hashlib.sha256(path.read_bytes()).hexdigest()
            rows = read_file(path)
            after = hashlib.sha256(path.read_bytes()).hexdigest()
            if before != after:
                raise ValueError('File changed during read: ' + str(path))
            subset = [dict(r, symbol=symbol) for r in rows if '2018-11-01' <= r['date'] <= '2026-10-14']
            present = {r['date'] for r in subset}
            record.update({'raw_first': rows[0]['date'] if rows else None, 'raw_last': rows[-1]['date'] if rows else None,
                           'source_sha256': before, 'source_unchanged_during_read': True,
                           'study_present': len(present & study), 'study_expected': len(study),
                           'coverage_fraction': len(present & study) / len(study),
                           'missing_dates': sorted(study - present), 'subset_rows': len(subset)})
            # Keep only the first discovered file, with all alternatives declared.
            frames.append(pd.DataFrame(subset)); break
        for root in qmt_roots():
            capital = root / 'Finance' / market / '86400' / (code + '_7004.DAT')
            if capital.is_file():
                values = read_file(capital, 'finance')
                item = {'file': str(capital), 'rows': len(values),
                        'sha256': hashlib.sha256(capital.read_bytes()).hexdigest(),
                        'first': values[0] if values else None, 'last': values[-1] if values else None,
                        'qualified_etf_daily_shares': False,
                        'reason': 'reverse-engineered capital schema is not verified daily ETF units with publication timestamp'}
                record['finance_capital'].append(item)
        results.append(record)
    all_prices = pd.concat(frames, ignore_index=True)
    all_prices.to_csv(OUT / 'ten_etf_raw.csv', index=False, float_format='%.12g')
    complete = all_prices.pivot(index='date', columns='symbol', values='amount').reindex(columns=POOL).dropna()
    # Sum is not qualified: six additional ETFs have no full-history official
    # unit parity. Record potential coverage, never publish a false signal.
    report = {'pool': POOL, 'pool_source': 'user-provided exact ten ETF list, 2026-10-16',
              'sample_end': '2026-10-14', 'securities': results,
              'all_ten_present_sessions': len(complete),
              'all_ten_first': complete.index[0] if len(complete) else None,
              'all_ten_last': complete.index[-1] if len(complete) else None,
              'aggregate_signal_gate': 'BLOCKED: extra six unit parity and listing/suspension qualification incomplete',
              'historical_daily_shares_gate': 'BLOCKED: no verified daily ETF units series with availability timestamps',
              'shares_substituted_with_turnover': False}
    (OUT / 'coverage.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k != 'securities'}, ensure_ascii=False))


if __name__ == '__main__':
    audit()
