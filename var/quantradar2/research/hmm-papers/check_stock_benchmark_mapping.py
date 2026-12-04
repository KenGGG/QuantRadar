"""Overlay source-supported benchmark metrics without altering the frozen account."""
from pathlib import Path
import json
base=Path(__file__).resolve().parent
data=json.loads((base/'PAPER1_COMPARISON_LABEL_STABLE_JUNE2007_PROXY.json').read_bytes())
benchmark=json.loads((base/'STOCK_INDEX_560_GRID_ACCOUNT_CONTROLS_LABEL_STABLE.json').read_bytes())['benchmark']
def counts():
    rows=data['targets']
    comparable=[r for r in rows if r['status'] in ('different','matched_display_precision') and r['metric'].endswith('_pct')]
    return {'status':{s:sum(r['status']==s for r in rows) for s in ('unavailable','diagnostic_not_comparable','matched_display_precision','different')},
            'comparable_percentage':len(comparable),'within_half_pp':sum(abs(r['difference_display_units'])<=.5 for r in comparable)}
old=counts()
changes=[]
for r in data['targets']:
    if r['table'] not in ('table1','table3','table5') or r['row']!='中证500':
        continue
    vol=benchmark['volatility_49_pct' if r['table']=='table1' else 'volatility_24_5_pct']
    metrics={'return_pct':benchmark['cumulative_pct'],'annual_pct':benchmark['ann_49_pct'],
             'volatility_pct':vol,'information_ratio':benchmark['ann_49_pct']/vol,
             'drawdown_pct':benchmark['drawdown_pct'],'win_pct':benchmark['win_pct']}
    if r['metric'] not in metrics:
        continue
    value=metrics[r['metric']]
    delta=value-r['displayed_value']
    matches=abs(delta)<=r['tolerance_display_units']+1e-12
    changes.append({'id':r['id'],'before':r['local_value'],'after':value,'matches':matches})
    r.update(local_value=value,difference_display_units=delta,numerical_match=matches,
             status='matched_display_precision' if matches else 'different')
assert len(changes)==18 and all(r['matches'] for r in changes)
new=counts()
receipt={'before':old,'benchmark_only_after':new,'rows':changes,
         'benchmark_scope':'561 closing points / 560 five-session intervals through 2018-08-06; annual exponent 49/560, sample SD scaled by sqrt(49) or sqrt(24.5) per published table.'}
(base/'STOCK_STABLE_BENCHMARK_MAPPING_AUDIT.json').write_text(json.dumps(receipt,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
print(json.dumps({k:v for k,v in receipt.items() if k!='rows'},indent=2))
