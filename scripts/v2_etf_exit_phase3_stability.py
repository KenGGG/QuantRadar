"""Exit-candidate cross-fund and temporal robustness; no external model calls."""
import json
import pandas as pd
from v2_etf_exit_phase3_validate import OUT as OLD_OUT
from v2_multi_etf_exit_research import load,ROOT,POOL
from quantradar2.etf_exit_research import simulate,audit
OUT=ROOT/'docs/research/etf-exit-phase3-close'

def run():
    a=pd.read_csv(OUT/'VALIDATION.csv');rows=[]
    for period in a.period.unique():
        b=a[(a.period==period)&(a.cost_multiplier==1)&(a.label=='hold_60-stop0.08')].set_index('symbol')
        for label,x in a[(a.period==period)&(a.cost_multiplier==1)].groupby('label'):
            x=x.set_index('symbol');rows.append(dict(period=period,label=label,return_improved_funds=int((x.annual_return>b.annual_return).sum()),drawdown_improved_funds=int((x.max_drawdown>b.max_drawdown).sum()),worst_fund_drawdown=float(x.max_drawdown.min()),annual_return_difference=(x.annual_return-b.annual_return).to_dict()))
    (OUT/'CROSS_FUND.json').write_text(json.dumps(rows,indent=2),encoding='utf-8')
    entries,calendar,frames,actions=load();candidates=json.loads((OUT/'CONTRACT.json').read_text())['candidates'];folds=[]
    for cutoff,test_start,test_end in [('2020-12-31','2021-01-01','2021-12-31'),('2021-12-31','2022-01-01','2022-12-30')]:
        ranked=[]
        for c in candidates:
            funds=[]
            for symbol in POOL:
                s,d,f,t,e=simulate(frames[symbol],actions[symbol],entries.loc[entries.symbol==symbol,'entry_date'].tolist(),calendar,'2019-01-01',cutoff,c['rule'],stop=c['stop'],valuation_gaps=['2021-02-08'] if symbol=='159915.XSHE' else [])
                audit(d,f,e);funds.append(s)
            ranked.append(dict(config=c,annual=sum(x['annual_return'] for x in funds)/7,exposure=sum(x['holding_fraction'] for x in funds)/7,closed=sum(x['closed_trades'] for x in funds),covered=sum(x['closed_trades']>=2 for x in funds)))
        base=next(r for r in ranked if r['config']['rule']=='hold_60' and r['config']['stop']==.08)
        valid=[r for r in ranked if r['closed']>=20 and r['covered']>=4 and r['exposure']>=base['exposure']*.8]
        selected=max(valid,key=lambda x:x['annual']) if valid else base
        outcomes=[]
        for item in [selected,base]:
            c=item['config'];funds=[]
            for symbol in POOL:
                s,d,f,t,e=simulate(frames[symbol],actions[symbol],entries.loc[entries.symbol==symbol,'entry_date'].tolist(),calendar,test_start,test_end,c['rule'],stop=c['stop'],valuation_gaps=['2021-02-08'] if symbol=='159915.XSHE' else [])
                audit(d,f,e);funds.append(s)
            outcomes.append(dict(config=c,annual_return=sum(x['annual_return'] for x in funds)/7))
        folds.append(dict(train_end=cutoff,test_start=test_start,test_end=test_end,outcomes=outcomes,limitation='Retrospective temporal sensitivity; histories previously viewed; train inventory marked at cutoff, validation restarted cash. No unseen claim.'))
    (OUT/'ROLLING_DEVELOPMENT.json').write_text(json.dumps(folds,indent=2),encoding='utf-8');print(json.dumps(rows));print(json.dumps(folds))

if __name__=='__main__':run()
