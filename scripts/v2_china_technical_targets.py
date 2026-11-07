"""Extract all eight published default-indicator tables from the hashed PDF.

Requires the optional PyMuPDF reading environment, not the production API.
Printed decimals determine tolerance; extraction does not certify reproduction.
"""
import argparse
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
NAMES = ['BOLL', 'Aberration', 'MA', 'SMA', 'BBI', 'BIAS', 'MACD',
         'ROC', 'TRIX', 'CCI', 'KDJ', 'RSI', 'DMA', 'CMO']
INDEXES = [('000001.SH', '上证指数'), ('000300.SH', '沪深300'),
           ('000905.SH', '中证500'), ('000016.SH', '上证50'),
           ('399006.SZ', '创业板指'), ('399001.SZ', '深证成指'),
           ('000688.SH', '科创50'), ('000852.SH', '中证1000')]
METRICS = ['annual_return', 'volatility', 'sharpe', 'signed_max_drawdown', 'annual_switches']


def extract(pdf, expected_hash):
    import fitz
    raw = pdf.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_hash:
        raise ValueError('PDF identity differs from frozen source')
    doc = fitz.open(stream=raw, filetype='pdf')
    targets = []
    for page, (security, index_name) in zip(range(22, 30), INDEXES):
        text = doc[page-1].get_text()
        table = re.search(r'图表(\d+)：[^\n]*统计量', text)
        if not table:
            raise ValueError(f'Published table missing on page {page}')
        content = text[table.end():].split('资料来源')[0]
        tokens = [s.strip() for s in content.splitlines() if s.strip()]
        first = tokens.index('BOLL')
        tokens = tokens[first:]
        for indicator in [*NAMES, index_name]:
            if not tokens or tokens.pop(0) != indicator:
                raise ValueError(f'Unexpected row on page {page}: {indicator}')
            count = 4 if indicator == index_name else 5
            for metric in METRICS[:count]:
                printed = tokens.pop(0)
                if not re.fullmatch(r'-?\d+\.\d+%?', printed):
                    raise ValueError(f'Invalid cell {printed}')
                decimal = Decimal(printed.rstrip('%'))
                scale = Decimal(100) if printed.endswith('%') else Decimal(1)
                tolerance = Decimal(5).scaleb(decimal.as_tuple().exponent-1) / scale
                targets.append(dict(security=security,
                    indicator='BUY_HOLD_NEXT_CLOSE' if indicator == index_name else indicator,
                    metric=metric, printed=printed, value=float(decimal/scale),
                    tolerance=float(tolerance), page=page, table=int(table[1]),
                    strict_reproduced=False))
        if tokens:
            raise ValueError(f'Unparsed table cells on page {page}')
    if len(targets) != 592:
        raise ValueError('Expected 592 original numerical cells')
    return dict(source_sha256=expected_hash, tables=8, indicator_rows=112,
                benchmark_rows=8, numerical_cells=len(targets), targets=targets)


def compare(targets, results):
    local = {(r['security'], r['indicator']): r for r in results['metrics'] if r['cost_bps'] == 0}
    rows = []
    for target in targets['targets']:
        account = local.get((target['security'], target['indicator']))
        key = target['metric']
        value = None
        if account:
            if key == 'signed_max_drawdown':
                value = -account['max_drawdown']
            elif key == 'annual_switches':
                value = account['turnover'] * account['annual_days'] / account['observations']
            else:
                value = account[key]
        difference = value-target['value'] if value is not None else None
        rows.append(target | dict(actual=value, difference=difference,
            within_display_tolerance=abs(difference)<=target['tolerance'] if difference is not None else False,
            comparison_status='alternative_source_diagnostic' if value is not None else
                'undefined_statistic' if account is not None else 'not_computed',
            strict_reproduced=False))
    return dict(status='alternative_source_diagnostic', strict_reproduced=False,
        target_cells=len(rows), compared_cells=sum(r['actual'] is not None for r in rows),
        within_display_tolerance=sum(r['within_display_tolerance'] for r in rows),
        missing_cells=sum(r['actual'] is None for r in rows),
        caveat='Tolerance agreement does not resolve source, sample, execution or formula differences.',
        comparisons=rows)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path,
        default=ROOT/'docs/research/china-etf-policy/technical-default-targets.json')
    parser.add_argument('--compare-results', type=Path,
        help='Compare saved results to saved targets, without PDF dependencies')
    parser.add_argument('--targets', type=Path,
        default=ROOT/'docs/research/china-etf-policy/technical-default-targets.json')
    args = parser.parse_args()
    if args.compare_results:
        result = compare(json.loads(args.targets.read_text(encoding='utf-8')),
                         json.loads(args.compare_results.read_text(encoding='utf-8')))
        if args.output.resolve() == args.targets.resolve():
            parser.error('Comparison output must not overwrite the frozen target matrix')
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        print(json.dumps({k: v for k, v in result.items() if k != 'comparisons'}))
        raise SystemExit(0)
    sources = json.loads((ROOT/'docs/research/china-etf-policy/sources.json').read_text(encoding='utf-8'))
    source = next(r for r in sources if r['id'] == 'technical-timing')
    result = extract(Path(source['source_path']), source['sha256'])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(f"Extracted {result['tables']} tables and {result['numerical_cells']} numerical cells")
