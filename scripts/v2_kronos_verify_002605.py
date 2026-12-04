"""Check the metadata-header fix against native QMT in independent snapshots.

No manual writes to QMT files. QMT history reads may populate its own cache.
"""
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import sys
import pandas as pd
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.data_health import connect,qmt_roots
from quantradar2.qmt_files import read_file,executable
from quantradar2.runtime import Runtime


def freeze(source,destination):
    before=source.stat();data=source.read_bytes();after=source.stat()
    if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):
        raise ValueError('QMT source changed during snapshot; retry')
    destination.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def main():
    identity=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    output=ROOT/'var/kronos/repair-002605'/identity;output.mkdir(parents=True)
    source=next((p for root in qmt_roots() for p in [root/'SZ/86400/002605.DAT'] if p.is_file()),None)
    if source is None:raise ValueError('002605 local file missing')
    before_hash=freeze(source,output/'before.DAT')
    provider=connect(Runtime.from_env())
    try:
        native=provider.get_price('002605.XSHE',start_date='2010-01-01',end_date='2024-12-31',
            frequency='daily',fields=['open','high','low','close','volume','money'],fq='none',skip_paused=False)
    finally:provider._connection.close()
    native.index=pd.to_datetime(native.index).strftime('%Y-%m-%d');native.index.name='date'
    native.to_csv(output/'native-qmt.csv')
    after_hash=freeze(source,output/'after.DAT')
    rows=read_file(output/'after.DAT');raw=pd.DataFrame(rows).set_index('date')
    raw.to_csv(output/'parsed.csv')
    joined=raw.join(native,how='inner',lsuffix='_file',rsuffix='_native')
    if joined.empty:raise ValueError('No overlapping quote observations')
    price_error=max(float(abs(joined[c+'_file']-joined[c+'_native']).max()) for c in ['open','high','low','close'])
    volume_error=float(abs(joined.volume_file*100-joined.volume_native).max())
    amount_error=float(abs(joined.amount*100-joined.money).max())
    extra=native.loc[native.index.difference(raw.index)]
    assert price_error==0 and volume_error==0 and amount_error<=2
    assert (extra.volume==0).all() and (extra.money==0).all()
    # The parser must leave the snapshot byte-for-byte intact.
    assert hashlib.sha256((output/'after.DAT').read_bytes()).hexdigest()==after_hash
    result=dict(passed=True,symbol='002605.XSHE',snapshot=str(output),source=str(source),
        before_sha256=before_hash,after_sha256=after_hash,
        source_cache_changed_during_native_query=before_hash!=after_hash,manual_qmt_file_write=False,
        sentinel_present=(output/'after.DAT').read_bytes()[:8].hex()=='feffffffffffff7f',
        metadata_header_bytes=64,quote_records=len(rows),first_quote=rows[0]['date'],last_quote=rows[-1]['date'],
        native_rows=len(native),matched_quote_rows=len(joined),native_only_zero_volume_rows=len(extra),
        ohlc_max_error=price_error,volume_max_error_shares=volume_error,amount_max_error_yuan=amount_error,
        amount_tolerance_yuan=2,reader_sha256=hashlib.sha256(executable().read_bytes()).hexdigest())
    (output/'verification.json').write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding='utf-8')
    (ROOT/'var/kronos/reproduction/002605-parser-repair.json').write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':main()
