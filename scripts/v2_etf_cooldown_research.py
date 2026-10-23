"""Phase-one cooldown diagnostics using the existing audited account engine."""
import json
from pathlib import Path
import numpy as np
import pandas as pd
from v2_multi_etf_exit_research import load, POOL, digest, ROOT
from quantradar2.etf_exit_research import simulate, audit
from quantradar2.etf_entry_research import turnover_signals

OUT=ROOT/'docs/research/etf-cooldown-phase1'

def run():
    frozen, calendar, frames, actions=load()
    OUT.mkdir(parents=True,exist_ok=True)
    signals=[]; results=[]; events=[]; buys={}
    for symbol,f in frames.items():
        f=f.loc['2018-11-01':]
        accepted={c:[] for c in [0,20,40,60,80,100]}
        for c in accepted:
            for signal in turnover_signals(f, cooldown=c):
                day=signal['signal_date']; entry=signal['entry_date']; ok=signal['accepted']
                i=f.index.get_loc(day)
                signals.append(dict(symbol=symbol,cooldown=c,**signal))
                if ok and entry:accepted[c].append(entry)
                if c==60 and entry and i+60<len(f):
                    events.append(dict(symbol=symbol,signal_date=day,accepted60=ok,entry_date=entry,event_return=float(f.close.iloc[i+60]/f.open.iloc[i+1]-1)))
        assert set(accepted[60])==set(frozen.loc[frozen.symbol==symbol,'entry_date'])
        for c,entries in accepted.items():
            for costs in [1,2]:
                summary,d,fills,trades,ev=simulate(frames[symbol],actions[symbol],entries,calendar,'2019-01-01','2026-10-14','hold_60',costs=costs,valuation_gaps=['2021-02-08'] if symbol=='159915.XSHE' else [])
                audit(d,fills,ev)
                r=d.total_value.pct_change(); r.iloc[0]=d.total_value.iloc[0]/500000-1
                summary.update(symbol=symbol,cooldown=c,cost_multiplier=costs,sharpe=float(r.mean()/r.std(ddof=1)*np.sqrt(250)) if r.std() else None,calmar=summary['annual_return']/abs(summary['max_drawdown']) if summary['max_drawdown'] else None,capital_utilization=float((d.positions_value/d.total_value).mean()))
                target=OUT/f'c{c}-cost{costs}'/symbol; target.mkdir(parents=True,exist_ok=True)
                d.to_csv(target/'daily.csv',index=False); fills.to_csv(target/'fills.csv',index=False)
                (target/'trades.json').write_text(json.dumps(trades,indent=2),encoding='utf-8')
                # Attribute closed trade wealth including accrued dividends, even if unpaid.
                enriched=[]
                for trade in trades:
                    start,end=trade['entry_date'],trade['exit_date']
                    segment=fills[(fills.date>=start)&(fills.date<=end)]
                    net=float((-segment.quantity*segment.price-segment.fee).sum())
                    net+=sum(x['amount'] for x in ev if x['kind']=='accrual' and start<=x['date']<=end)
                    invested=float((segment.loc[segment.quantity>0,'quantity']*segment.loc[segment.quantity>0,'price']).sum()+segment.loc[segment.quantity>0,'fee'].sum())
                    enriched.append(dict(**trade,net_profit=net,net_return=net/invested))
                summary['win_rate']=float(np.mean([t['net_profit']>0 for t in enriched])) if enriched else None
                pd.DataFrame(enriched).to_csv(target/'closed_trades.csv',index=False)
                annual=[]
                previous=500000.
                for year,part in d.groupby(d.date.str[:4]):
                    values=np.r_[previous,part.total_value.to_numpy()]
                    annual.append(dict(year=year,return_net=float(values[-1]/previous-1),max_drawdown=float((values/np.maximum.accumulate(values)-1).min()),holding_fraction=float((part.shares>0).mean())))
                    previous=values[-1]
                pd.DataFrame(annual).to_csv(target/'years.csv',index=False)
                results.append(summary)
                if costs==1:buys[symbol,c]=fills.loc[fills.quantity>0,'date'].tolist()
    pd.DataFrame(signals).to_csv(OUT/'signals.csv',index=False)
    pd.DataFrame(events).to_csv(OUT/'events.csv',index=False)
    pd.DataFrame(results).to_csv(OUT/'accounts.csv',index=False)
    divergences=[]
    for s in POOL:
        a,b=buys[s,0],buys[s,60]
        different=sorted(set(a)^set(b))
        divergences.append(dict(symbol=s,first_different_entry=different[0] if different else None,only0=sorted(set(a)-set(b)),only60=sorted(set(b)-set(a))))
    (OUT/'divergences.json').write_text(json.dumps(divergences,indent=2),encoding='utf-8')
    print(pd.DataFrame(results).query('cost_multiplier==1').groupby('cooldown')[['annual_return','max_drawdown','closed_trades']].mean().to_string())

if __name__=='__main__':run()
