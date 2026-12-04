"""Cross-fund/year diagnostics for frozen entry candidates; no external calls."""
import json
import numpy as np
import pandas as pd
from v2_etf_entry_research import OUT,BASE,key

def run():
    a=pd.read_csv(OUT/'VALIDATION.csv');baseline=key(BASE);comparisons=[];years=[]
    for period in ['development','historical_review','full']:
        base=a[(a.config_key==baseline)&(a.period==period)&(a.cost_multiplier==1)].set_index('symbol')
        for identity,part in a[(a.period==period)&(a.cost_multiplier==1)].groupby('config_key'):
            x=part.set_index('symbol');delta=x.annual_return-base.annual_return
            comparisons.append(dict(config_key=identity,period=period,funds_return_improved=int((delta>0).sum()),funds_drawdown_improved=int((x.max_drawdown>base.max_drawdown).sum()),min_annual_return=float(x.annual_return.min()),median_annual_return=float(x.annual_return.median()),worst_fund_drawdown=float(x.max_drawdown.min()),exposure_ratio=float(x.holding_fraction.mean()/base.holding_fraction.mean()),per_fund_return_difference=delta.to_dict()))
    for path in (OUT/'validation').glob('*/full/cost1/*/daily.csv'):
        d=pd.read_csv(path);previous=500000.
        for year,part in d.groupby(d.date.str[:4]):
            values=np.r_[previous,part.total_value.to_numpy()]
            years.append(dict(config_key=path.parents[3].name,symbol=path.parent.name,year=year,return_net=float(values[-1]/previous-1),max_drawdown=float((values/np.maximum.accumulate(values)-1).min()),exposure=float((part.shares>0).mean())))
            previous=values[-1]
    pd.DataFrame(years).to_csv(OUT/'YEARLY.csv',index=False)
    (OUT/'CROSS_FUND.json').write_text(json.dumps(comparisons,indent=2),encoding='utf-8')
    # Frozen candidate leave-one-fund-out diagnostics, never reselection after review.
    leave=[]
    for omitted in sorted(a.symbol.unique()):
        train=a[(a.period=='development')&(a.cost_multiplier==1)&(a.symbol!=omitted)]
        selected=train.groupby('config_key').annual_return.mean().idxmax()
        review=a[(a.period=='historical_review')&(a.cost_multiplier==1)&(a.symbol==omitted)&(a.config_key==selected)].iloc[0]
        leave.append(dict(omitted=omitted,selected=selected,omitted_review_return=float(review.annual_return),limitation='Conditional on globally developed frozen candidates; not fully nested blind cross-ETF validation'))
    (OUT/'LEAVE_ONE_OUT.json').write_text(json.dumps(leave,indent=2),encoding='utf-8')
    print(pd.DataFrame(comparisons).drop(columns='per_fund_return_difference').to_string(index=False))

if __name__=='__main__':run()
