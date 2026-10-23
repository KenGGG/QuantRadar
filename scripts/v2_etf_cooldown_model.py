"""Development-only model review for phase-one hypothesis feedback."""
import argparse
import json
import pandas as pd
from v2_etf_cooldown_research import OUT
from quantradar2.hermes import analyze
p=OUT/'models/phase1-review';p.mkdir(parents=True,exist_ok=True)
a=pd.read_csv(OUT/'temporal-accounts.csv');a=a[a.period=='development']
a=a.groupby('cooldown')[['annual_return','max_drawdown','closed_trades','holding_fraction']].mean().reset_index()
e=pd.read_csv(OUT/'event-summary.csv');e=e[e.period=='development']
prompt=dict(task='Review cooldown mechanism using DEVELOPMENT only. Return parameters containing cooldown only, one of 0,20,40,60,80,100. Explain falsifiable mechanism, uncertainty and next entry-rule experiment. Do not claim a formal qualified account or universal optimum. Keep inherited60 unless development evidence justifies change. This is RD-Agent-adapted feedback, not native Qlib execution.',accounts=a.to_dict('records'),events=e.to_dict('records'),prior_history_seen=True)
parser=argparse.ArgumentParser()
parser.add_argument('--prepare-only',action='store_true',help='Write exact minimized evidence without any external invocation')
args=parser.parse_args()
(p/'MINIMIZED_EVIDENCE.json').write_text(json.dumps(prompt,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
if args.prepare_only:
    print('Prepared aggregate development evidence; no external invocation')
    raise SystemExit(0)
if not (p/'response.json').exists():
    answer=analyze(json.dumps(prompt),p,allowed={'cooldown':[0,20,40,60,80,100]},timeout=180)
    (p/'response.json').write_text(json.dumps(answer,ensure_ascii=False,indent=2),encoding='utf-8')
print('review saved')
