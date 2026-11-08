"""Prepare raw share-price/volume data for a separate next-open native account."""
from pathlib import Path
import hashlib
import json
import sys
import argparse
from datetime import datetime,timezone,timedelta

import pandas as pd
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.qmt_files import StreamReader

BASE=ROOT/'var/quantradar2/research/hmm-papers';OUT=BASE/'native-prepared-v1'
CHINA=timezone(timedelta(hours=8))


def main():
    global OUT
    parser=argparse.ArgumentParser();parser.add_argument('--output',default='native-prepared-v1');parser.add_argument('--aliases',action='store_true');args=parser.parse_args()
    if Path(args.output).name!=args.output:raise ValueError('Use a study subdirectory name')
    OUT=BASE/args.output
    if (OUT/'manifest.json').exists():raise SystemExit('Existing immutable native snapshot retained')
    OUT.mkdir(parents=True,exist_ok=True);(OUT/'market').mkdir(exist_ok=True)
    inventory=json.loads((BASE/'intake/manifest.json').read_text(encoding='utf-8'))
    calendar=json.loads((BASE/'native-calendar/calendar.json').read_text(encoding='utf-8'))['result']
    days=[s[:4]+'-'+s[4:6]+'-'+s[6:] for s in calendar]
    metadata={};symbols=sorted(r['symbol'] for r in inventory['stock_coverage'])+['000905.SH']
    aliases={}
    actions=json.loads((BASE/'intake/corporate-actions.json').read_text(encoding='utf-8'))
    if args.aliases:
        aliasdir=BASE/'alias-intake-v1';am=json.loads((aliasdir/'manifest.json').read_text(encoding='utf-8'))
        for name,item in am['files'].items():
            if hashlib.sha256((aliasdir/name).read_bytes()).hexdigest()!=item['sha256']:raise ValueError('Altered alias source')
        aliases={r['historical']:r for r in am['aliases']}
        extra={r['symbol']:r['events'] for r in json.loads((aliasdir/'historical-actions.json').read_text(encoding='utf-8'))['rows']}
        for r in actions['rows']:
            if r['symbol'] in extra:r['events']=extra[r['symbol']]
    with StreamReader() as reader:
        for i,symbol in enumerate(symbols):
            code,market=symbol.split('.')
            source=BASE/'intake/raw'/('prices' if symbol=='000905.SH' else 'stocks')/(symbol+'.DAT')
            if symbol in aliases:source=BASE/'alias-intake-v1'/aliases[symbol]['price_file']
            if source.exists():
                frame=pd.DataFrame(reader.read(source))
                frame['date']=[datetime.fromtimestamp(t/1000,CHINA).date().isoformat() for t in frame.timestamp_ms]
                frame=frame.set_index('date')
                frame['money']=frame.amount*100
                if symbol!='000905.SH':frame.volume*=100
                frame['paused']=(frame.volume<=0)|(frame.close<=0)
            else:
                frame=pd.read_csv(BASE/'gateway-recovery'/(symbol+'.csv'),index_col='date')
                frame.index=frame.index.astype(str).str[:10]
                if 'paused' not in frame:frame['paused']=frame.volume<=0
            first=str(frame.index[0])
            frame=frame.loc[(frame.index>=days[0])&(frame.index<=days[-1])].copy()
            invalid=(frame[['open','high','low','close']]<=0).any(axis=1)| \
                (frame.high<frame[['open','close','low']].max(axis=1))| \
                (frame.low>frame[['open','close','high']].min(axis=1))
            if (invalid&~frame.paused.astype(bool)).any():raise ValueError('Invalid traded OHLC in native source '+symbol)
            f=frame.reindex(days)
            f['paused']=f.paused.astype('boolean').fillna(True)
            f['close']=f.close.where(f.close>0).ffill()
            for field in ['open','high','low']:f[field]=f[field].where(f[field]>0).fillna(f.close)
            f['volume']=f.volume.fillna(0.);f['money']=f.money.fillna(0.)
            f['pre_close']=f.close.shift(1)
            security=symbol.replace('.SH','.XSHG').replace('.SZ','.XSHE')
            values=f[['open','high','low','close','volume','money','paused','pre_close']].to_numpy(dtype=float)
            np.savez_compressed(OUT/'market'/(security+'.npz'),values=values)
            metadata[security]={'first':first,'kind':'index' if symbol=='000905.SH' else 'stock',
                'metadata_qualification':'first local quote is not an independently verified IPO date'}
            if (i+1)%100==0:print(json.dumps({'done':i+1,'total':len(symbols)}),flush=True)
    for name,source in [('st-transitions.csv',BASE/'intake/raw/st-transitions.csv')]:
        (OUT/name).write_bytes(source.read_bytes())
    (OUT/'corporate-actions.json').write_text(json.dumps(actions,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    data={'kind':'hmm-native-study','symbols':list(metadata),'metadata':metadata,'calendar':days,
        'limitations':['Next-session daily-open simulation, not actual auction/minute quotes.',
            'Historical limit prices estimated from ST/board rules; raw daily volume is a daily-bar cap.',
            'Cash/bonus/transfer events follow current native engine; rights subscription and historical event vintage unqualified.',
            'Industry-neutral branch unavailable; storage aliases retain historical execution codes.'],
        'aliases':aliases}
    (OUT/'dataset.json').write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    manifest={'files':{str(p.relative_to(OUT)).replace('\\','/'):hashlib.sha256(p.read_bytes()).hexdigest()
        for p in OUT.rglob('*') if p.is_file()},'source':'H01 frozen QMT inputs','network_fallback':False,
        'code_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'securities':len(symbols)}
    (OUT/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'stage':'complete','securities':len(symbols),'calendar':len(days)}),flush=True)


if __name__=='__main__':main()
