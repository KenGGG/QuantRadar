"""Audit actual QMT daily files for a supplied pool; no SDK, network or writes to QMT.

Pool existence and raw bar coverage never qualify historical index membership.
"""
import argparse
import concurrent.futures
import hashlib
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.data_health import qmt_roots,normalize
from quantradar2.qmt_files import read_file,provenance


def inspect(symbol):
    code,market=normalize(symbol).split('.')
    path=next((path for root in qmt_roots() for path in [root/market/'86400'/(code+'.DAT')] if path.is_file()),None)
    if path is None:return dict(symbol=symbol,status='missing')
    for attempt in range(3):
        try:
            rows=read_file(path)
            return dict(symbol=symbol,status='readable',path=str(path),records=len(rows),
                first=rows[0]['date'] if rows else None,last=rows[-1]['date'] if rows else None,
                train_records=sum('2010-01-01'<=r['date']<='2022-12-31' for r in rows),
                validation_records=sum('2023-01-01'<=r['date']<='2024-12-31' for r in rows),
                source_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        except Exception as error:
            if attempt==2:return dict(symbol=symbol,status='failed',error=str(error))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--members',type=Path,default=ROOT/'var/kronos/members-2024-12-31.json')
    args=parser.parse_args()
    symbols=json.loads(args.members.read_text(encoding='utf-8'))
    if not isinstance(symbols,list) or not symbols or len(symbols)>5000:raise ValueError('Invalid pool')
    for symbol in symbols:normalize(symbol)
    rows=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for i,row in enumerate(pool.map(inspect,sorted(set(symbols)))):
            rows.append(row)
            if (i+1)%100==0:print('Read',i+1,'/',len(symbols),flush=True)
    result=dict(parser=provenance(),pool_path=str(args.members),
        pool_sha256=hashlib.sha256(args.members.read_bytes()).hexdigest(),
        historical_membership_qualified=False,adjustment_qualified=False,
        status='raw_file_inventory_only',total=len(rows),readable=sum(r['status']=='readable' for r in rows),
        has_training_and_validation=sum(r.get('train_records',0)>=255 and r.get('validation_records',0)>=255 for r in rows),
        rows=rows)
    path=ROOT/'var/kronos/offline-inspection/full-pool.json';path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:result[k] for k in ['total','readable','has_training_and_validation','historical_membership_qualified']}))


if __name__=='__main__':main()
