"""Paper 1 Table 7 long-short turnover definitions on frozen account."""
from pathlib import Path
import json
import pandas as pd
base=Path(__file__).resolve().parent
account=base/'stock-accounts-v2/long_short'
targets=pd.read_csv(account/'targets.csv')
trades=pd.read_csv(account/'trades.csv')
daily=pd.read_csv(account/'daily.csv').set_index('date')
prior=None
rows=[]
for day,g in targets.groupby('date'):
    h={leg:set(g.loc[g.weight*sign>0,'symbol']) for leg,sign in [('long',1),('short',-1)]}
    if prior is not None:
        trades_today=trades.loc[trades.date==day]
        equity=float(daily.loc[day,'equity_cny']+daily.loc[day,'fee_cny'])
        buy=trades_today.notional.clip(lower=0).sum()/equity
        sell=-trades_today.notional.clip(upper=0).sum()/equity
        assert abs(buy+sell-daily.loc[day,'turnover_one_way_sum'])<1e-10
        r={'date':day,'cash_gross':buy+sell,'cash_half_gross':(buy+sell)/2,'cash_min':min(buy,sell)}
        for leg in h:
            r[leg+'_names_symmetric']=len(h[leg]^prior[leg])/(len(h[leg])+len(prior[leg]))
        r['leg_average_names_symmetric']=(r['long_names_symmetric']+r['short_names_symmetric'])/2
        r['unlabeled_names_symmetric']=len((h['long']|h['short'])^(prior['long']|prior['short']))/(sum(map(len,h.values()))+sum(map(len,prior.values())))
        r['equal_weight_target_half_gross']=0.5*sum(abs((1/len(h[leg]) if s in h[leg] else 0)-(1/len(prior[leg]) if s in prior[leg] else 0)) for leg in h for s in h[leg]|prior[leg])
        rows.append(r)
    prior=h
frame=pd.DataFrame(rows)
assert len(frame)==561
summary={k:float(v*100) for k,v in frame.drop(columns='date').mean().items()}
receipt={'paper_pct':50.12,'rebalance_count':len(rows),'results_pct':summary,'decisions':rows}
(base/'STOCK_LONG_SHORT_TURNOVER_RECONCILIATION.json').write_text(json.dumps(receipt,indent=2)+'\n')
print(summary)
