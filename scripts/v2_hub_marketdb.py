"""Local transfer from the official MarketDB schema. Never acquires a key or calls REST."""
from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys
import json

ROOT = Path(__file__).resolve().parents[1]


def _extract(db_path, code, start, end):
    """Run inside the separately installed SDK. Read only the official raw table."""
    import duckdb
    from marketdb.schema import check_compatibility

    with duckdb.connect(str(db_path), read_only=True,
                        config={'enable_external_access':'false','threads':'1'}) as con:
        check_compatibility(con)
        # Do not grant arbitrary views access to host files. Retain the 'none' guard
        # even if the user has different adjustment conventions in downstream views.
        rows = con.execute("""
            SELECT CAST(date AS VARCHAR), open, high, low, close, volume, turnover,
                   adjusted, currency, "interval"
            FROM raw_kline_daily
            WHERE thscode=? AND date BETWEEN ? AND ?
            ORDER BY date LIMIT 3661""", [code, start, end]).fetchall()
        if not rows or len(rows) > 3660:
            raise ValueError('No eligible rows or unexpected row count')
        if any(r[7] != 'none' or r[8] not in ('CNY','RMB') or r[9] != '1d' for r in rows):
            raise ValueError('Only unadjusted CNY daily records are supported')
    return [dict(zip(('date','open','high','low','close','volume','amount'),r[:7])) for r in rows]


def transfer(hub, path, security, start, end, interpreter):
    from quantradar2.hub_sources import period, symbol_of, validated

    code = symbol_of(security)
    start,end = period(start,end)
    path=Path(path).resolve(strict=True)
    if not path.is_file() or path.suffix.lower() not in {'.duckdb','.ddb'}:
        raise ValueError('需要已授权的本地 MarketDB 数据库。')
    before = path.stat()
    result = subprocess.run([str(interpreter),'-I','-B',str(Path(__file__).resolve()),
                             '_extract',str(path),code,start,end],capture_output=True,
                            timeout=90, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    after = path.stat()
    if result.returncode or (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):
        raise ValueError('读取失败。检查 SDK、库版本、币种、原价标记、记录范围或文件是否在更新。')
    rows = validated(json.loads(result.stdout),start,end,'daily')
    return hub._record(code,'daily','hithink',rows)


def main():
    if sys.argv[1:2]==['_extract']:
        print(json.dumps(_extract(*sys.argv[2:]),allow_nan=False))
        return
    sys.path.insert(0,str(ROOT/'backend'))
    from quantradar2.hub_client import ResearchData
    from quantradar2.runtime import Runtime

    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db',required=True,type=Path)
    parser.add_argument('--symbol',required=True)
    parser.add_argument('--start',required=True)
    parser.add_argument('--end',required=True)
    parser.add_argument('--runtime',type=Path,default=ROOT/'var/qdata1/runtime')
    args=parser.parse_args()
    sdk=ROOT/'var/qdata1/sdk/Scripts/python.exe'
    hub=ResearchData(Runtime(args.runtime,args.runtime/'unconfigured.env'))
    print(json.dumps(transfer(hub,args.db,args.symbol,args.start,args.end,sdk),indent=2))


if __name__=='__main__':
    main()
