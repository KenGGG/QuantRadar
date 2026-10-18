"""Independent fold, model and native fill timing checks; no trading calls."""
import json,sys,hashlib
from pathlib import Path
import numpy as np
import pandas as pd
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
from v2_hj_ml01 import OUT,config,check_sources,write
from v2_hj_ml01_backtest import CASES

def main():
    c=check_sources();a=pd.read_csv(OUT/'training_entries.csv');original=pd.read_csv(ROOT/'docs/research/hj-seven-holding-study/current_signals.csv')
    assert len(a)==112 and set(a.event_id)==set(original.event_id)
    members=pd.read_csv(OUT/'training_membership.csv.gz');tests=pd.read_csv(OUT/'predictions_A.csv')
    assert (members.label_end<members.cutoff).all() and (members.feature_date<members.label_end).all()
    for (year,model),g in members.groupby(['fold','model']):assert not set(g.event_id)&set(tests[tests.fold==year].event_id)
    # Verify B serialized test probabilities by a separate scalar dot product.
    b=pd.read_csv(OUT/'predictions_B.csv.gz',low_memory=False);checked=0
    for year in c['test_entry_years']:
        models=json.loads((OUT/'models'/f'{year}.json').read_text())
        for target,m in models['B'].items():
            group=b[b.fold==year]
            sampled=group.iloc[np.linspace(0,len(group)-1,min(len(group),25),dtype=int)]
            for row in sampled.to_dict('records'):
                if m['kind']=='constant':prob=m['constant']
                else:
                    linear=m['intercept']+sum((float(row[k])-mu)/sd*beta for k,mu,sd,beta in zip(m['features'],m['mean'],m['scale'],m['coef']))
                    prob=1/(1+np.exp(-max(-40,min(40,linear))))
                assert abs(prob-row['p_'+target])<1e-10;checked+=1
    timing=[]
    sessions=json.loads((ROOT/'docs/research/hj-seven-holding-study/data-check/calendar.json').read_text());pos={d:i for i,d in enumerate(sessions)}
    for case in CASES:
        path=OUT/'runs'/case;trades=pd.read_csv(path/'trades.csv');exits=[]
        for line in (path/'backtest.log').read_text(encoding='utf-8').splitlines():
            if 'ML_EXIT {' in line:exits.append(json.loads(line.split('ML_EXIT ',1)[1]))
        sells=trades[trades.iloc[:,2]<0]
        for _,t in sells.iterrows():
            day=str(t.iloc[0])[:10];signal=next(e for e in reversed(exits) if e['date']<=day)
            if signal['expiry_close']:assert day==signal['date'] and '15:00' in str(t.iloc[0])
            else:assert pos[day]==pos[signal['date']]+1 and '09:30' in str(t.iloc[0])
        timing.append({'case':case,'sell_fills':len(sells),'known_expiry_or_next_open_verified':True})
    from quantradar2.runtime import engine_identity
    identity=engine_identity();assert identity['source_fingerprint']==c['engine']['source_fingerprint']
    # Core adapter identity includes only app files and must remain unchanged too.
    assert identity['adapter_fingerprint']==c['engine']['adapter_fingerprint']
    write(OUT/'independent_verification.json',{'signals':112,'OOT_entry_events':len(tests),'membership_rows':len(members),'probability_checks':checked,'timing_checks':timing,'engine_and_app_adapters_unchanged':True,'input_hashes_valid':True})
    print('VERIFIED',len(members),'membership rows;',checked,'probabilities')

if __name__=='__main__':main()
