"""Development-only candidate freeze and same-engine validation; no model claims."""
import json
import pandas as pd
from v2_etf_entry_research import OUT,BASE,evaluate,key
from v2_multi_etf_exit_research import load,POOL
from quantradar2.etf_exit_research import simulate,audit

def run():
    import optuna
    inputs=load();_,calendar,frames,actions=inputs
    records=[json.loads(p.read_text()) for p in sorted((OUT/'experiments').glob('*/development.json'))]
    base=evaluate(BASE,inputs)
    eligible=[r for r in records if r['closed_trades']>=20 and r['covered_funds']>=4 and r['mean_exposure']>=.8*base['mean_exposure']]
    returns=max(eligible,key=lambda x:x['mean_annual_return'])
    risk=min([r for r in eligible if r['mean_annual_return']>0 and r['mean_annual_return']>=base['mean_annual_return']-.02],key=lambda x:abs(x['mean_drawdown']))
    freeze=dict(status='provisional_development_freeze_requires_model_native_review',return_candidate=returns['config'],risk_candidate=risk['config'],baseline=BASE,used_historical_review=False,formal_qualified=False)
    path=OUT/'CANDIDATE_FREEZE.json'
    if path.exists():assert json.loads(path.read_text())==freeze
    else:path.write_text(json.dumps(freeze,indent=2),encoding='utf-8')
    # Optuna is the explicit ledger for the already enumerated one-factor sweep,
    # not a claim that TPE proposed these trials.
    study=optuna.create_study(study_name='entry-one-factor-ledger',direction='maximize',storage='sqlite:///'+(OUT/'optuna.sqlite3').as_posix(),load_if_exists=True)
    seen={t.user_attrs.get('config_key') for t in study.trials}
    for r in records:
        if r['key'] not in seen:
            study.add_trial(optuna.trial.create_trial(value=r['mean_annual_return'],user_attrs=dict(config_key=r['key'],config=r['config'],origin='pre-registered sequential enumeration',formal_qualified=False)))
    results=[]
    for config in [BASE,returns['config'],risk['config']]:
        for period,(start,end) in {'development':('2019-01-01','2022-12-30'),'historical_review':('2023-01-01','2026-10-14'),'full':('2019-01-01','2026-10-14')}.items():
            for cost in [1,2]:
                for symbol in POOL:
                    source=OUT/'experiments'/key(config)/symbol/'signals.csv'
                    signals=pd.read_csv(source);entries=signals[signals.accepted].entry_date.dropna().tolist()
                    s,d,f,t,e=simulate(frames[symbol],actions[symbol],entries,calendar,start,end,'hold_60',costs=cost,valuation_gaps=['2021-02-08'] if symbol=='159915.XSHE' else [])
                    audit(d,f,e);s.update(symbol=symbol,config_key=key(config),period=period,cost_multiplier=cost);results.append(s)
                    target=OUT/'validation'/key(config)/period/f'cost{cost}'/symbol;target.mkdir(parents=True,exist_ok=True)
                    d.to_csv(target/'daily.csv',index=False);f.to_csv(target/'fills.csv',index=False)
                    (target/'trades.json').write_text(json.dumps(t,indent=2),encoding='utf-8')
    pd.DataFrame(results).to_csv(OUT/'VALIDATION.csv',index=False)
    print(json.dumps(freeze));print(pd.DataFrame(results).groupby(['config_key','period','cost_multiplier']).annual_return.mean().to_string())

if __name__=='__main__':run()
