"""Isolated offline ETF event study. No services, orders or engine mutation."""
import numpy as np
import pandas as pd


def valid_bars(df):
    fields=['open','high','low','close','amount','volume']
    return (np.isfinite(df[fields]).all(axis=1) & (df[['open','high','low','close']]>0).all(axis=1)
            & (df[['amount','volume']]>0).all(axis=1)
            & (df.low<=df[['open','close']].min(axis=1))
            & (df.high>=df[['open','close']].max(axis=1)))


def signals(df,threshold=2.,cooldown=60):
    df=df.copy()
    good=valid_bars(df)
    # Invalid bars do not enter a valid-session warmup.
    avg=df.loc[good,'amount'].shift(1).rolling(20,min_periods=20).mean().reindex(df.index)
    df['ratio']=df.amount/avg
    selected=[];last=-10**9
    for i in df.index[good & (df.ratio>=threshold)]:
        if i-last>cooldown:
            selected.append(i);last=i
    return df.loc[selected]


def calendar_complete(df,i,h):
    return ('official_session' not in df or
            bool((df.iloc[i:i+h+1].official_session.diff().dropna()==1).all()))


def forward(df,i,h):
    if i+h>=len(df):return {'status':'tail_incomplete'}
    if not calendar_complete(df,i,h):return {'status':'calendar_gap'}
    w=df.iloc[i+1:i+h+1]
    if not valid_bars(w).all():return {'status':'invalid_window'}
    entry=float(w.iloc[0].open);exit=float(w.iloc[-1].close)
    path=np.r_[entry,w.close.to_numpy(dtype=float)]
    gross=exit/entry-1
    return {'status':'ok','entry_date':w.iloc[0].date,'exit_date':w.iloc[-1].date,
            'entry_open':entry,'exit_close':exit,'gross_return':gross,'net_return':gross-.001,
            'mae':min(0.,float(w.low.min()/entry-1)),
            'close_mdd':float(np.min(path/np.maximum.accumulate(path)-1)),
            'hit_5pct':int(w.high.max()/entry>=1.05),'hit_10pct':int(w.high.max()/entry>=1.1)}


def analyze(frames,start='2019-01-01',thresholds=(1.5,2.,3.),cooldowns=(0,20,60)):
    rows=[]
    for symbol,frame in frames.items():
        df=frame.copy().reset_index(drop=True)
        df['past20_return']=df.close/df.close.shift(20)-1
        df['day_return']=df.close/df.close.shift(1)-1
        good=valid_bars(df)
        df['ratio']=df.amount/df.loc[good,'amount'].shift(1).rolling(20,min_periods=20).mean().reindex(df.index)
        eligible=df.index[good & df.ratio.notna() & (df.date>=start)]
        if 'official_session' in df:
            eligible=eligible[(df.loc[eligible,'official_session']-df.official_session.shift(20).loc[eligible])==20]
        # Cooldown starts only at eligible study dates, not at warmup dates.
        picked={}
        for threshold in thresholds:
            for cooldown in cooldowns:
                last=-10**9; indices=set()
                for i in eligible[df.loc[eligible,'ratio']>=threshold]:
                    if i-last>cooldown:indices.add(i);last=i
                picked[threshold,cooldown]=indices
        for i in eligible:
            base={'symbol':symbol,'signal_index':i,'signal_date':df.loc[i,'date'],
                  'signal_amount':df.loc[i,'amount'],'ratio':df.loc[i,'ratio'],
                  'signal_close':df.loc[i,'close'],'past20_return':df.loc[i,'past20_return'],
                  'day_return':df.loc[i,'day_return'],
                  'after_decline':bool(df.loc[i,'past20_return']<=-.05),
                  'signal_up':bool(df.loc[i,'day_return']>0)}
            for h in (5,10,20,60):
                event=dict(base,horizon=h,**forward(df,i,h))
                rows.append(dict(event,kind='baseline',threshold=0.,cooldown=0))
                for (threshold,cooldown),indices in picked.items():
                    if i in indices:
                        rows.append(dict(event,kind='signal',threshold=threshold,cooldown=cooldown))
    return pd.DataFrame(rows)


def summarize(panel):
    output=[]
    baseline=panel[panel.kind=='baseline']
    signal=panel[panel.kind=='signal']
    periods={'full':('0000','9999'),'2019-2023':('2019-01-01','2023-12-31'),
             '2024+':('2024-01-01','9999')}
    for year in sorted(set(panel.signal_date.str[:4])):periods[year]=(year+'-01-01',year+'-12-31')
    for keys,events in signal.groupby(['symbol','threshold','cooldown','horizon'],sort=True):
        symbol,threshold,cooldown,h=keys
        b=baseline[(baseline.symbol==symbol)&(baseline.horizon==h)]
        for period,(lo,hi) in periods.items():
            for group in ('all','after_decline','signal_up','signal_down'):
                # Exclude completed cross-boundary holdings; missing tails remain counted.
                pools=[]
                for source in (events,b):
                    x=source[(source.signal_date>=lo)&(source.signal_date<=hi)]
                    x=x[(x.status!='ok')|((x.entry_date>=lo)&(x.exit_date<=hi))]
                    if group=='after_decline':x=x[x.after_decline]
                    elif group=='signal_up':x=x[x.signal_up]
                    elif group=='signal_down':x=x[~x.signal_up]
                    pools.append(x)
                e,bb=pools; ok=e[e.status=='ok']; base=bb[bb.status=='ok']
                n=len(ok)
                out=dict(symbol=symbol,threshold=threshold,cooldown=cooldown,horizon=h,period=period,group=group,
                         selected=len(e),n=n,missing=len(e)-n,tail_missing=int((e.status=='tail_incomplete').sum()),
                         invalid_missing=int((e.status=='invalid_window').sum()),
                         calendar_gap_missing=int((e.status=='calendar_gap').sum()),baseline_n=len(base))
                for label,source in [('event',ok),('baseline',base),('non_signal',base[base.ratio<threshold])]:
                    out[label+'_mean']=source.gross_return.mean()
                    out[label+'_median']=source.gross_return.median()
                    out[label+'_winrate']=float((source.gross_return>0).mean()) if len(source) else np.nan
                out['excess_mean']=out['event_mean']-out['baseline_mean']
                out['net_mean']=ok.net_return.mean()
                out['net_winrate']=float((ok.net_return>0).mean()) if n else np.nan
                out['q10']=ok.gross_return.quantile(.1);out['worst']=ok.gross_return.min()
                for field in ('mae','close_mdd'):
                    out[field+'_mean']=ok[field].mean();out[field+'_worst']=ok[field].min()
                    out['baseline_'+field+'_mean']=base[field].mean()
                out['hit_5pct_rate']=ok.hit_5pct.mean();out['hit_10pct_rate']=ok.hit_10pct.mean()
                output.append(out)
    return pd.DataFrame(output)


def export(source,output):
    from pathlib import Path
    import hashlib,json
    source=Path(source);output=Path(output);output.mkdir(parents=True,exist_ok=True)
    prices=pd.read_csv(source,dtype={'symbol':str,'date':str})
    frames={s:f.reset_index(drop=True) for s,f in prices.groupby('symbol')}
    for symbol,frame in frames.items():
        if frame.date.tolist()!=sorted(set(frame.date)):raise ValueError('duplicate/unordered dates: '+symbol)
        if not valid_bars(frame).all():raise ValueError('invalid bars require explicit investigation: '+symbol)
    panel=analyze(frames)
    panel[panel.kind=='signal'].to_csv(output/'events.csv',index=False,float_format='%.12g')
    panel[(panel.kind=='signal')&(panel.threshold==2)&(panel.cooldown==60)].to_csv(output/'events_primary.csv',index=False,float_format='%.12g')
    panel[panel.kind=='baseline'].to_csv(output/'baseline.csv',index=False,float_format='%.12g')
    summary=summarize(panel)
    summary.to_csv(output/'summary.csv',index=False,float_format='%.12g')
    counts=panel.groupby(['kind','symbol','threshold','cooldown','horizon','status']).size().rename('rows').reset_index()
    counts.to_csv(output/'counts.csv',index=False)
    manifest={'input_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),
              'script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              'input_rows':len(prices),'signal_rows':int((panel.kind=='signal').sum()),
              'baseline_rows':int((panel.kind=='baseline').sum()),'summary_rows':len(summary),
              'artifacts':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in output.glob('*.csv')}}
    (output/'result_manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    return manifest


if __name__=='__main__':
    import argparse,json
    parser=argparse.ArgumentParser()
    parser.add_argument('--input',required=True)
    parser.add_argument('--output',required=True)
    args=parser.parse_args()
    print(json.dumps(export(args.input,args.output),indent=2))
