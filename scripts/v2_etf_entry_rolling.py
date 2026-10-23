"""Retrospective time-ordered sensitivity for already developed entry configs."""
import json
import pandas as pd
from v2_etf_entry_research import OUT,BASE,key
from v2_multi_etf_exit_research import load,POOL
from quantradar2.etf_exit_research import simulate,audit

def run():
    _,calendar,frames,actions=load()
    configs=[json.loads(p.read_text())['config'] for p in sorted((OUT/'experiments').glob('*/development.json'))]
    rows=[];folds=[]
    for train_end,test_start,test_end in [('2020-12-31','2021-01-01','2021-12-31'),('2021-12-31','2022-01-01','2022-12-30')]:
        train=[]
        for config in configs:
            funds=[]
            for symbol in POOL:
                signals=pd.read_csv(OUT/'experiments'/key(config)/symbol/'signals.csv')
                entries=signals[signals.accepted].entry_date.dropna().tolist()
                s,d,f,t,e=simulate(frames[symbol],actions[symbol],entries,calendar,'2019-01-01',train_end,'hold_60',valuation_gaps=['2021-02-08'] if symbol=='159915.XSHE' else [])
                audit(d,f,e);s.update(symbol=symbol,config_key=key(config),train_end=train_end);rows.append(s);funds.append(s)
            train.append(dict(config=config,annual=sum(x['annual_return'] for x in funds)/7,exposure=sum(x['holding_fraction'] for x in funds)/7,closed=sum(x['closed_trades'] for x in funds),covered=sum(x['closed_trades']>=2 for x in funds)))
        control=next(r for r in train if r['config']==BASE)
        eligible=[r for r in train if r['closed']>=20 and r['covered']>=4 and r['exposure']>=control['exposure']*.8]
        selected=max(eligible,key=lambda x:x['annual']) if eligible else control
        outcomes=[]
        for config in [selected['config'],BASE]:
            funds=[]
            for symbol in POOL:
                signals=pd.read_csv(OUT/'experiments'/key(config)/symbol/'signals.csv');entries=signals[signals.accepted].entry_date.dropna().tolist()
                s,d,f,t,e=simulate(frames[symbol],actions[symbol],entries,calendar,test_start,test_end,'hold_60',valuation_gaps=['2021-02-08'] if symbol=='159915.XSHE' else [])
                audit(d,f,e);funds.append(s)
            outcomes.append(dict(config=config,annual_return=sum(x['annual_return'] for x in funds)/7))
        folds.append(dict(train_end=train_end,test_start=test_start,test_end=test_end,selected_config=selected['config'],outcomes=outcomes,limitation='Config set was selected using entire development period; this is conditional retrospective sensitivity, not nested blind validation. No post-cutoff outcome enters numerical training rank.'))
    pd.DataFrame(rows).to_csv(OUT/'ROLLING_TRAIN_ACCOUNTS.csv',index=False)
    (OUT/'ROLLING_DEVELOPMENT.json').write_text(json.dumps(folds,indent=2),encoding='utf-8');print(json.dumps(folds))

if __name__=='__main__':run()
