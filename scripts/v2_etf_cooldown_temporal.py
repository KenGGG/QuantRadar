"""Temporal controls and corporate-action-aware event diagnostics."""
import json, math
import numpy as np
import pandas as pd
from v2_multi_etf_exit_research import load
from v2_etf_cooldown_research import OUT,POOL
from quantradar2.etf_exit_research import simulate,audit

def run():
    _,calendar,frames,actions=load();signals=pd.read_csv(OUT/'signals.csv');results=[];events=[]
    periods={'development':('2019-01-01','2022-12-30'),'historical_review':('2023-01-01','2026-10-14'),'fold2021':('2021-01-01','2021-12-31'),'fold2022':('2022-01-01','2022-12-30'),
             'train2020':('2019-01-01','2020-12-31'),
             'train2021':('2019-01-01','2021-12-31')}
    for symbol in POOL:
        for c in [0,20,40,60,80,100]:
            entries=signals[(signals.symbol==symbol)&(signals.cooldown==c)&signals.accepted].entry_date.dropna().tolist()
            for period,(start,end) in periods.items():
                summary,d,fills,trades,ev=simulate(frames[symbol],actions[symbol],entries,calendar,start,end,'hold_60',valuation_gaps=['2021-02-08'] if symbol=='159915.XSHE' else [])
                audit(d,fills,ev)
                summary.update(symbol=symbol,cooldown=c,period=period)
                results.append(summary)
                path=OUT/'temporal'/period/f'c{c}'/symbol;path.mkdir(parents=True,exist_ok=True)
                d.to_csv(path/'daily.csv',index=False);fills.to_csv(path/'fills.csv',index=False)
        f=frames[symbol];raw=signals[(signals.symbol==symbol)&(signals.cooldown==60)&signals.entry_date.notna()]
        for row in raw.itertuples():
            i=f.index.get_loc(row.entry_date);j=i+59
            if j>=len(f):continue
            end=f.index[j];shares=1.;income=0.
            for a in sorted(actions[symbol],key=lambda a:a['date']):
                if row.entry_date<a['date']<=end:
                    income+=shares*float(a.get('cash_per_share',0));shares*=float(a.get('scale_factor',1))
            events.append(dict(symbol=symbol,signal_date=row.signal_date,entry_date=row.entry_date,exit_date=end,accepted60=row.accepted,price_return=float(f.close.iloc[j]/f.open.iloc[i]-1),action_adjusted_gross_return=float((shares*f.close.iloc[j]+income)/f.open.iloc[i]-1),period='development' if end<='2022-12-30' else ('historical_review' if row.entry_date>='2023-01-01' else 'boundary_excluded')))
    pd.DataFrame(results).to_csv(OUT/'temporal-accounts.csv',index=False)
    table=pd.DataFrame(results);rolling=[]
    for train,test in [('train2020','fold2021'),('train2021','fold2022')]:
        training=table[table.period==train]
        base=training[training.cooldown==60]
        eligible=[]
        for c,part in training.groupby('cooldown'):
            if part.closed_trades.sum()>=20 and (part.closed_trades>=2).sum()>=4 and part.holding_fraction.mean()>=base.holding_fraction.mean()*.8:
                eligible.append((float(part.annual_return.mean()),int(c)))
        # No unsupported winner: retain the inherited control if the gate fails.
        selected=max(eligible)[1] if eligible else 60
        validation=table[(table.period==test)&(table.cooldown==selected)]
        control=table[(table.period==test)&(table.cooldown==60)]
        rolling.append(dict(train=train,validation=test,selected_cooldown=selected,
            eligible_cooldowns=[c for _,c in eligible],
            validation_mean_annual_return=float(validation.annual_return.mean()),
            control_mean_annual_return=float(control.annual_return.mean()),
            boundary='Training inventory marked at cutoff; no post-cutoff outcome used. Validation restarts cash and uses causal accepted-signal history; not independent unseen data.',
            selection='Highest mean training net annual return after frozen trade/exposure gates; ties choose larger cooldown'))
    (OUT/'ROLLING_DEVELOPMENT.json').write_text(json.dumps(rolling,indent=2),encoding='utf-8')
    e=pd.DataFrame(events);e.to_csv(OUT/'events-action-adjusted.csv',index=False)
    e.groupby(['period','accepted60']).action_adjusted_gross_return.agg(['count','mean','median']).to_csv(OUT/'event-summary.csv')
    print(pd.DataFrame(results).groupby(['period','cooldown']).annual_return.mean().to_string())

if __name__=='__main__':run()
