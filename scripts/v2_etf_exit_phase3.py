"""Fixed original entries, pre-registered one-family exit diagnostics."""
import argparse,json
from pathlib import Path
import pandas as pd
from v2_multi_etf_exit_research import load,ROOT,POOL
from quantradar2.etf_exit_research import simulate,audit
OUT=ROOT/'docs/research/etf-exit-phase3'

def run(close_variant=False):
    global OUT
    if close_variant:
        OUT=ROOT/'docs/research/etf-exit-phase3-close'
    OUT.mkdir(parents=True,exist_ok=True)
    candidates=[dict(family='holding',rule=f'hold_{n}',stop=.08) for n in [10,20,40,60]]
    candidates += [dict(family='protection',rule='hold_60',stop=p) for p in [.06,.08,.10]]
    trailing='trailclose' if close_variant else 'trail'
    candidates += [dict(family='trailing',rule=f'{trailing}_{p}',stop=.08) for p in [.05,.08,.10]]
    contract=dict(status='registered_before_run',entries='original112;prior20/2x/accepted-signal gap>60',candidates=candidates,reasoner='current conversation, no Hermes',hypotheses={'holding':'Shorter holding may avoid late reversals but lose trend profit.','protection':'Tighter protection may reduce drawdown but incur gap/whipsaw costs.','trailing':'Causal trailing may preserve trend and limit giveback; compare against unchanged original baseline.'},execution='Fixed expiry original close; close-confirmed stop/trailing next executable open; never guarantee threshold price.',selection='development only, at least20 closed trades and4 funds with2 each, exposure>=80% original; tolerate at most2pp annual return loss for risk ranking',formal_qualified=False)
    path=OUT/'CONTRACT.json'
    if path.exists():assert json.loads(path.read_text())==contract
    else:path.write_text(json.dumps(contract,indent=2),encoding='utf-8')
    entries,calendar,frames,actions=load();rows=[]
    for c in candidates:
        label=c['rule']+'-stop'+str(c['stop'])
        for symbol in POOL:
            s,d,f,t,e=simulate(frames[symbol],actions[symbol],entries.loc[entries.symbol==symbol,'entry_date'].tolist(),calendar,'2019-01-01','2022-12-30',c['rule'],stop=c['stop'],valuation_gaps=['2021-02-08'] if symbol=='159915.XSHE' else [])
            audit(d,f,e);s.update(label=label,family=c['family'],symbol=symbol);rows.append(s)
            target=OUT/'development'/label/symbol;target.mkdir(parents=True,exist_ok=True)
            d.to_csv(target/'daily.csv',index=False);f.to_csv(target/'fills.csv',index=False)
            (target/'trades.json').write_text(json.dumps(t,indent=2),encoding='utf-8')
    a=pd.DataFrame(rows);a.to_csv(OUT/'DEVELOPMENT.csv',index=False)
    print(a.groupby(['family','label'])[['annual_return','max_drawdown','holding_fraction','closed_trades']].mean().to_string())

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--close-variant',action='store_true')
    run(parser.parse_args().close_variant)
