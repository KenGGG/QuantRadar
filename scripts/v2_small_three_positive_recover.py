"""Recover retired-security daily history from the existing data-only QMT API."""
import argparse,json,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.data_health import connect
from quantradar2.runtime import Runtime


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--sample',action='store_true');args=parser.parse_args()
    out=ROOT/'var/quantradar2/research/small-three-positive/recovered';out.mkdir(exist_ok=True)
    dataset=json.loads((ROOT/'var/quantradar2/research/small-three-positive/preparation/dataset.json').read_text(encoding='utf-8'))
    missing=[r['symbol'] for r in dataset['missing'] if r['kind']=='daily' and r['symbol'].endswith(('.SH','.SZ'))]
    if args.sample:missing=missing[:3]
    provider=connect(Runtime.from_env());results=[]
    try:
        for symbol in missing:
            dest=out/(symbol+'.csv')
            if dest.exists():continue
            start=time.monotonic();row={'symbol':symbol}
            try:
                frame=provider.get_price(symbol.replace('.SH','.XSHG').replace('.SZ','.XSHE'),start_date='2017-11-27',end_date='2026-01-09',
                     frequency='daily',fields=['open','high','low','close','volume','money','paused','pre_close'],fq='none',skip_paused=True)
                if frame.empty or not (frame['close']>0).any():raise ValueError('No valid QMT price history returned')
                frame.to_csv(dest,index_label='date');row.update(rows=len(frame),first=str(frame.index[0]),last=str(frame.index[-1]))
            except Exception as error:row['error']=str(error)
            row['seconds']=round(time.monotonic()-start,3);results.append(row)
            (out/('sample.json' if args.sample else 'recovery.json')).write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
            print(json.dumps(row,ensure_ascii=False),flush=True)
    finally:provider._connection.close()


if __name__=='__main__':main()
