"""Freeze exit choices before historical review and doubled-cost tests."""
import argparse,json
import numpy as np
import pandas as pd
from v2_etf_exit_phase3 import OUT
from v2_multi_etf_exit_research import load,POOL
from quantradar2.etf_exit_research import simulate,audit

def run():
    a=pd.read_csv(OUT/'DEVELOPMENT.csv').drop_duplicates(['label','symbol'])
    baseline='hold_60-stop0.08';b=a[a.label==baseline]
    ranks=[]
    for label,part in a.groupby('label'):
        ret=float(part.annual_return.mean());dd=abs(float(part.max_drawdown.mean()))
        ranks.append(dict(label=label,annual_return=ret,drawdown=dd,calmar=ret/dd if dd else None,exposure_ratio=float(part.holding_fraction.mean()/b.holding_fraction.mean()),closed=int(part.closed_trades.sum()),covered=int((part.closed_trades>=2).sum()),rule=part.rule.iloc[0],stop=float(part.stop.iloc[0])))
    eligible=[r for r in ranks if r['closed']>=20 and r['covered']>=4 and r['exposure_ratio']>=.8]
    return_pick=max(eligible,key=lambda r:r['annual_return'])
    risk_pool=[r for r in eligible if r['annual_return']>0 and r['annual_return']>=b.annual_return.mean()-.02]
    risk_pick=min(risk_pool,key=lambda r:r['drawdown'])
    balance=max(risk_pool,key=lambda r:r['calmar'])
    freeze=dict(researcher='current conversation, no Hermes',ranking=ranks,return_candidate=return_pick,risk_candidate=risk_pick,balanced_candidate=balance,baseline=baseline,selection_uses_historical_review=False,formal_qualified=False)
    path=OUT/'CANDIDATE_FREEZE.json'
    if path.exists():assert json.loads(path.read_text())==freeze
    else:path.write_text(json.dumps(freeze,indent=2),encoding='utf-8')
    selected={r['label']:r for r in [return_pick,risk_pick,balance]}
    selected[baseline]=next(r for r in ranks if r['label']==baseline)
    entries,calendar,frames,actions=load();rows=[];years=[]
    for label,config in selected.items():
        for period,(start,end) in {'development':('2019-01-01','2022-12-30'),'historical_review':('2023-01-01','2026-10-14'),'full':('2019-01-01','2026-10-14')}.items():
            for cost in [1,2]:
                for symbol in POOL:
                    s,d,f,t,e=simulate(frames[symbol],actions[symbol],entries.loc[entries.symbol==symbol,'entry_date'].tolist(),calendar,start,end,config['rule'],stop=config['stop'],costs=cost,valuation_gaps=['2021-02-08'] if symbol=='159915.XSHE' else [])
                    audit(d,f,e)
                    r=d.total_value.pct_change();r.iloc[0]=d.total_value.iloc[0]/500000-1
                    s.update(label=label,symbol=symbol,period=period,cost_multiplier=cost,sharpe=float(r.mean()/r.std()*np.sqrt(250)) if r.std() else None,calmar=s['annual_return']/abs(s['max_drawdown']) if s['max_drawdown'] else None,capital_utilization=float((d.positions_value/d.total_value).mean()))
                    rows.append(s);target=OUT/'validation'/label/period/f'cost{cost}'/symbol;target.mkdir(parents=True,exist_ok=True)
                    d.to_csv(target/'daily.csv',index=False);f.to_csv(target/'fills.csv',index=False)
                    (target/'trades.json').write_text(json.dumps(t,indent=2),encoding='utf-8')
                    if period=='full' and cost==1:
                        previous=500000.
                        for year,part in d.groupby(d.date.str[:4]):
                            values=np.r_[previous,part.total_value.to_numpy()]
                            years.append(dict(label=label,symbol=symbol,year=year,return_net=float(values[-1]/previous-1),drawdown=float((values/np.maximum.accumulate(values)-1).min())))
                            previous=values[-1]
    pd.DataFrame(rows).to_csv(OUT/'VALIDATION.csv',index=False);pd.DataFrame(years).to_csv(OUT/'YEARLY.csv',index=False)
    print(json.dumps(freeze));print(pd.DataFrame(rows).groupby(['label','period','cost_multiplier']).annual_return.mean().to_string())

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--close-variant',action='store_true')
    if parser.parse_args().close_variant:
        OUT=OUT.parent/'etf-exit-phase3-close'
    run()
