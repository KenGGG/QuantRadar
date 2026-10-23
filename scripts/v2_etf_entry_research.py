"""Sequential one-factor entry diagnostics; selection consumes development only."""
import argparse,hashlib,json
import pandas as pd
from v2_multi_etf_exit_research import load,ROOT,POOL
from quantradar2.etf_entry_research import turnover_signals
from quantradar2.etf_exit_research import simulate,audit
OUT=ROOT/'docs/research/etf-entry-phase2'
BASE=dict(window=20,multiple=2,cooldown=60,direction='any',above_ma20=False)

def key(config):return hashlib.sha256(json.dumps(config,sort_keys=True).encode()).hexdigest()[:12]

def evaluate(config,inputs):
    _,calendar,frames,actions=inputs;target=OUT/'experiments'/key(config)
    if (target/'development.json').exists():
        saved=json.loads((target/'development.json').read_text());assert saved['config']==config;return saved
    target.mkdir(parents=True,exist_ok=True);funds=[]
    for symbol in POOL:
        signals=turnover_signals(frames[symbol].loc['2018-11-01':],**config)
        entries=[r['entry_date'] for r in signals if r['accepted'] and r['entry_date']]
        path=target/symbol;path.mkdir(parents=True,exist_ok=True)
        pd.DataFrame(signals).to_csv(path/'signals.csv',index=False)
        s,d,f,t,e=simulate(frames[symbol],actions[symbol],entries,calendar,'2019-01-01','2022-12-30','hold_60',valuation_gaps=['2021-02-08'] if symbol=='159915.XSHE' else [])
        audit(d,f,e);s['symbol']=symbol;funds.append(s)
        d.to_csv(path/'daily.csv',index=False);f.to_csv(path/'fills.csv',index=False)
        (path/'trades.json').write_text(json.dumps(t,indent=2),encoding='utf-8')
    result=dict(config=config,key=key(config),funds=funds,mean_annual_return=sum(x['annual_return'] for x in funds)/7,mean_drawdown=sum(x['max_drawdown'] for x in funds)/7,mean_exposure=sum(x['holding_fraction'] for x in funds)/7,closed_trades=sum(x['closed_trades'] for x in funds),covered_funds=sum(x['closed_trades']>=2 for x in funds),formal_qualified=False)
    (target/'development.json').write_text(json.dumps(result,indent=2),encoding='utf-8');return result

def run(family):
    contract=json.loads((OUT/'CONTRACT.json').read_text());inputs=load()
    history=OUT/'SEQUENTIAL_TRACE.json';trace=json.loads(history.read_text()) if history.exists() else []
    position=[x['family'] for x in contract['sequence']].index(family)
    assert len(trace)>=position,'Run preceding families first'
    if len(trace)>position:print('Already saved',trace[position]);return
    current=trace[-1]['selected_config'] if trace else BASE.copy()
    field='cooldown' if family=='cooldown_local' else family
    values=contract['sequence'][position]['values'];candidates=[]
    for value in values:
        candidate=dict(current);candidate[field]=value
        candidates.append(evaluate(candidate,inputs))
    control=evaluate(BASE,inputs)
    # Always retain original and parent controls; avoid greedy forced replacement.
    parent=evaluate(current,inputs)
    candidates+=[control,parent]
    eligible=[r for r in candidates if r['closed_trades']>=20 and r['covered_funds']>=4 and r['mean_exposure']>=.8*control['mean_exposure']]
    selected=max(eligible,key=lambda r:(r['mean_annual_return'],r['key'])) if eligible else control
    record=dict(family=family,parent_config=current,candidates=[dict(key=r['key'],config=r['config'],annual_return=r['mean_annual_return'],drawdown=r['mean_drawdown'],exposure=r['mean_exposure'],closed_trades=r['closed_trades'],covered_funds=r['covered_funds']) for r in candidates],selected_config=selected['config'],selection='provisional development-only numerical ranking, requires stability/model/native review; no success claim',hypothesis=contract['hypotheses'][family])
    trace.append(record);history.write_text(json.dumps(trace,indent=2),encoding='utf-8');print(json.dumps(record))

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--family',required=True);run(parser.parse_args().family)
