"""Use QuantRadar's existing data-only QMT provider to recover missing histories."""
import json
import sys
from pathlib import Path
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from quantradar2.data_health import connect
from quantradar2.runtime import Runtime


def main():
    base = ROOT / 'var/quantradar2/research/hmm-papers'
    out = base / 'gateway-recovery'
    out.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((base / 'intake/manifest.json').read_text(encoding='utf-8'))
    symbols = manifest['summary']['missing_daily']
    provider = connect(Runtime.from_env())
    records = []
    try:
        for symbol in symbols:
            row = {'symbol': symbol, 'start': '2006-01-01', 'end': '2018-08-15'}
            started = time.monotonic()
            try:
                frame = provider.get_price(symbol.replace('.SH', '.XSHG').replace('.SZ', '.XSHE'),
                    start_date=row['start'], end_date=row['end'], frequency='daily',
                    fields=['open', 'high', 'low', 'close', 'volume', 'money', 'paused', 'pre_close'],
                    fq='none', skip_paused=True)
                frame.to_csv(out / (symbol + '.csv'), index_label='date', lineterminator='\n')
                row.update(rows=len(frame), first=str(frame.index[0]) if len(frame) else None,
                           last=str(frame.index[-1]) if len(frame) else None,
                           status='returned' if len(frame) else 'empty')
            except Exception as error:
                row.update(status='error', error=type(error).__name__ + ': ' + str(error))
            row['seconds'] = time.monotonic() - started
            records.append(row)
            (out / 'index.json').write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding='utf-8')
            print(json.dumps(row, ensure_ascii=False), flush=True)
    finally:
        provider._connection.close()


if __name__ == '__main__':
    main()
