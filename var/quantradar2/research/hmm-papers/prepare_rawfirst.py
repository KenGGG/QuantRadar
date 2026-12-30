"""Prepare paper1's full-date diagnostic panel from frozen H01 QMT inputs.

Absent historical SW1, old-code capital/actions and original conventions remain
unqualified. The panel is explicitly diagnostic, not a strict-reproduction pass.
"""
from pathlib import Path
import hashlib
import json
import sys
import argparse
from datetime import datetime,timezone,timedelta

import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[4]
sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.qmt_files import StreamReader
from quantradar2.qmt_history import StHistory
from quantradar2.hmm_reproduction import stock_observations,cross_sectional_features

BASE=ROOT/'var/quantradar2/research/hmm-papers'
OUT=BASE/'stock-panel-v1'
CHINA=timezone(timedelta(hours=8))


def dump(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False,default=str)+'\n',encoding='utf-8')
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    global OUT
    parser=argparse.ArgumentParser();parser.add_argument('--output',default='stock-panel-v1');parser.add_argument('--aliases',action='store_true');args=parser.parse_args()
    if Path(args.output).name!=args.output:raise ValueError('Use a study subdirectory name')
    OUT=BASE/args.output
    if (OUT/'manifest.json').exists():raise SystemExit('Existing immutable stock panel retained')
    OUT.mkdir(parents=True,exist_ok=True)
    inventory=json.loads((BASE/'intake/manifest.json').read_text(encoding='utf-8'))
    actions=json.loads((BASE/'intake/corporate-actions.json').read_text(encoding='utf-8'))
    event_map={r['symbol']:r['events'] for r in actions['rows']}
    aliases={}
    if args.aliases:
        aliasdir=BASE/'alias-intake-v1'
        alias_manifest=json.loads((aliasdir/'manifest.json').read_text(encoding='utf-8'))
        for name,item in alias_manifest['files'].items():
            if digest(aliasdir/name)!=item['sha256']:raise ValueError('Altered alias source')
        aliases={r['historical']:r for r in alias_manifest['aliases']}
        extra=json.loads((aliasdir/'historical-actions.json').read_text(encoding='utf-8'))
        for r in extra['rows']:event_map[r['symbol']]=r['events']
    st=StHistory.from_file(BASE/'intake/raw/st-transitions.csv')
    calendar=json.loads((BASE/'qmt-probe/calendar-SH.json').read_text(encoding='utf-8'))['result']
    days=[d[:4]+'-'+d[4:6]+'-'+d[6:] for d in calendar if '20060101'<=d<='20180815']
    symbols=sorted(r['symbol'] for r in inventory['stock_coverage'])
    members=pd.read_csv(BASE/'intake/membership.csv')
    rows,cols=len(days),len(symbols)
    raw=np.full((rows,cols,6),np.nan)
    primitive=np.full((rows,cols,7),np.nan)
    close=np.full((rows,cols),np.nan)
    member=np.zeros((rows,cols),dtype=bool)
    eligible=np.zeros_like(member)
    gaps=[];facts=[]
    dayarr=np.asarray(days)
    with StreamReader() as reader:
        for j,symbol in enumerate(symbols):
            intervals=members[members.symbol==symbol]
            for interval in intervals.itertuples():
                member[:,j]|=(dayarr>=interval.start)&(dayarr<interval.end_exclusive)
            # Earliest known index pool as a fixed training warmup pool, available
            # by the first decision date. This is a disclosed author-data gap.
            first='2007-01-15'
            if ((intervals.start<=first)&(intervals.end_exclusive>first)).any():
                member[dayarr<first,j]=True
            path=BASE/'intake/raw/stocks'/(symbol+'.DAT')
            if symbol in aliases:path=BASE/'alias-intake-v1'/aliases[symbol]['price_file']
            if path.exists():
                data=reader.read(path)
                frame=pd.DataFrame(data)
                frame['date']=[datetime.fromtimestamp(t/1000,CHINA).date().isoformat() for t in frame.timestamp_ms]
                frame=frame.set_index('date')
                frame.volume=frame.volume*100 # Existing calibrated QMT A-share raw lots.
            else:
                frame=pd.read_csv(BASE/'gateway-recovery'/(symbol+'.csv'),index_col='date')
                frame.index=frame.index.astype(str).str[:10]
                # Provider already exposes shares, yuan and explicit paused.
            if not frame.index.is_monotonic_increasing or frame.index.has_duplicates:
                raise ValueError('Invalid price order: '+symbol)
            frame=frame.loc[frame.index<='2018-08-15'].copy()
            invalid=(frame[['open','high','low','close']]<=0).any(axis=1) | \
                    (frame.high<frame[['open','close','low']].max(axis=1)) | \
                    (frame.low>frame[['open','close','high']].min(axis=1))
            if invalid.any():gaps.append({'symbol':symbol,'kind':'invalid_ohlc','dates':frame.index[invalid].tolist()})
            frame.loc[invalid,['open','high','low','close']]=np.nan
            traded=(frame.volume>0)&frame.close.notna()
            if 'paused' in frame:traded &= ~frame.paused.fillna(True).astype(bool)
            frame=frame.loc[traded]
            # Ex-reference daily return: current close divided by the theoretical
            # ex-right prior close, with all intervening actions in date order.
            event_list=sorted(event_map[symbol],key=lambda e:e['date'])
            references=frame.close.shift(1).to_numpy(copy=True)
            for event in event_list:
                i=int(frame.index.searchsorted(event['date']))
                if i==0 or i>=len(frame):continue
                ratio=1+event['stock_bonus']+event['stock_gift']+event['allot_num']
                references[i]=(references[i]-event['interest']+event['allot_num']*event['allot_price'])/ratio
            ret=pd.Series(np.where(references>0,frame.close.to_numpy()/references-1,np.nan),index=frame.index)
            economic=(1+ret.fillna(0)).cumprod()
            cap_path=BASE/'intake/raw/capital'/(symbol+'.DAT')
            if symbol in aliases:cap_path=BASE/'alias-intake-v1'/aliases[symbol]['capital_file']
            capital=[]
            if cap_path.exists():
                # The fixed parser derives the financial table type from its
                # original code_7004.DAT filename. Keep archived bytes unchanged.
                reader_path=OUT/'capital-reader'/symbol/(cap_path.name if symbol in aliases else symbol[:6]+'_7004.DAT')
                reader_path.parent.mkdir(parents=True,exist_ok=True)
                reader_path.write_bytes(cap_path.read_bytes())
                for record in reader.read(reader_path,'finance'):
                    if record['data']['flow_share']>0:
                        # Conservative choice: known no earlier than both the
                        # represented effective/report date and announcement.
                        date=max(record['report_date'][:10],record['announce_date'][:10])
                        capital.append((date,record['data']['flow_share'],record['report_date'][:10]))
            else:gaps.append({'symbol':symbol,'kind':'missing_capital_and_actions'})
            capital.sort(key=lambda r:(r[0],r[2]))
            by_date={date:value for date,value,period in capital}
            share=pd.Series(by_date,dtype=float).sort_index()
            if len(share):share=share.reindex(sorted(set(share.index)|set(frame.index))).ffill().reindex(frame.index)
            else:share=pd.Series(np.nan,index=frame.index)
            obs=stock_observations(frame,share,ret).reindex(days)
            raw[:,j]=obs.to_numpy()
            primitive[:,j]=frame[["open","high","low","close"]].reindex(days).join(obs[["turnover","return1","float_cap"]]).to_numpy()
            close[:,j]=economic.reindex(days).ffill().to_numpy()
            tradeflags=pd.Series(True,index=frame.index,dtype='boolean').reindex(days).fillna(False).to_numpy(dtype=bool)
            stflags=np.array([st.is_st(symbol,d) for d in days])
            eligible[:,j]=tradeflags&~stflags
            facts.append({'symbol':symbol,'traded_days':int(tradeflags.sum()),'ST_days':int(stflags.sum()),
                          'missing_flow_share_active_days':int((member[:,j]&tradeflags&obs.float_cap.isna().to_numpy()).sum())})
            if (j+1)%100==0:
                dump(OUT/'progress.json',{'stage':'raw','done':j+1,'total':cols})
                print(json.dumps({'done':j+1,'total':cols}),flush=True)
    baseline=cross_sectional_features(raw,member)
    np.testing.assert_allclose(baseline,np.load(BASE/'stock-panel-v2/features.npy',mmap_mode='r'),rtol=1e-11,atol=1e-11)
    features=np.full_like(raw,np.nan)
    prev=np.full(primitive.shape[1:],np.nan)
    for day in range(len(days)):
        prev=np.where(np.isfinite(primitive[day]),primitive[day],prev)
        use=member[day]
        values=prev[use]
        mean,std=np.nanmean(values,axis=0),np.nanstd(values,axis=0)
        o,h,l,c,t,r,cap=np.clip(values,mean-3*std,mean+3*std).T
        derived=np.column_stack(((c-o)/o,(h-o)/o,(o-l)/o,t,r,cap))
        mean,std=np.nanmean(derived,axis=0),np.nanstd(derived,axis=0)
        features[day,use]=np.divide(derived-mean,std,out=np.zeros_like(derived),where=std>0)
        features[day,use]=np.where(np.isfinite(derived),features[day,use],np.nan)
    for name,array in [('features',features),('economic_close',close),('member',member),('eligible',eligible)]:
        np.save(OUT/(name+'.npy'),array,allow_pickle=False)
    dump(OUT/'dates.json',days);dump(OUT/'symbols.json',symbols);dump(OUT/'coverage.json',facts);dump(OUT/'gaps.json',gaps)
    manifest={'status':'DIAGNOSTIC_NOT_STRICT_REPRODUCTION','shape':list(features.shape),
        'input_identity':{p.name:digest(p) for p in [BASE/'intake/manifest.json',BASE/'intake/corporate-actions.json',
            BASE/'DATA_AUDIT.json',BASE/'gateway-recovery/index.json']},
        'code_identity':{str(p.relative_to(ROOT)):digest(p) for p in [Path(__file__),ROOT/'backend/quantradar2/hmm_reproduction.py']},
        'output_identity':{p.name:digest(p) for p in OUT.iterdir() if p.suffix in ['.npy','.json'] and p.name not in ['manifest.json','progress.json']},
        'fixed_conventions':{'features':'paper1 equation3-2; raw lots x100; turnover as fraction, capitalization CNY',
            'standardization':'per-security causal forward-fill, member-only daily3sigma then zscore, population std ddof0',
            'capital_availability':'max(report/effective date, announcement date); no backfill',
            'return':'QMT local-event theoretical ex-reference ratio; full-precision, no tick rounding',
            'suspension':'trade-day records with positive volume; explicit paused excluded when provider supplies it',
            'pre_index_warmup':'earliest2007-01-15 members frozen for earlier training observations; original author convention unknown'},
        'aliases':aliases,
        'alias_manifest_sha256':digest(BASE/'alias-intake-v1/manifest.json') if args.aliases else None,
        'unresolved':['historical SW1 labels/weights',*([] if args.aliases else ['two old-code capital/actions']),'original author conventions and data vintage',
                      'independent historical suspension completeness'],
        'models_trained':False}
    dump(OUT/'manifest.json',manifest)
    print(json.dumps({'shape':list(features.shape),'gaps':len(gaps),'stage':'complete'}),flush=True)


if __name__=='__main__':main()

