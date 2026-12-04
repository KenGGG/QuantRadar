"""Compare annual win-date mapping with source-reconstructed denominators."""
from pathlib import Path
import json
import pandas as pd
base=Path(__file__).resolve().parent
source=json.loads((base/'STOCK_WIN_COUNT_RECONCILIATION.json').read_bytes())['annual']
paths={'long_short':'stock-accounts-label-stable-v1/long_short','non_industry':'stock-accounts-label-stable-v1/buffered_index_hedge','industry':'industry-accounts-label-stable-v1/industry_float_june2007_proxy_hedge'}
paper=json.loads((base/'PAPER1_COMPARISON_LABEL_STABLE_JUNE2007_PROXY_BENCHMARK_WINS.json').read_bytes())['targets']
tables={'long_short':'table2','non_industry':'table4','industry':'table6'}
data={}
for name,path in paths.items():
    daily=pd.read_csv(base/path/'daily.csv').set_index('date').nav
    targets=pd.read_csv(base/path/'targets.csv').date.unique().tolist()
    grid=targets+[daily.index[-1]]
    intervals=[(a,b,daily.loc[b]>daily.loc[a]) for a,b in zip(grid[:-1],grid[1:])]
    source_rows={r['row']:r for r in paper if r['table']==tables[name] and r['metric']=='win_pct'}
    rows=[]
    for year,rec in source.items():
        r=source_rows[year]
        modes={}
        for mode in ('start','end'):
            k=0 if mode=='start' else 1
            wins=[bool(row[2]) for row in intervals if row[k].startswith(year)]
            modes[mode]={'periods':len(wins),'wins':sum(wins),'win_pct':100*sum(wins)/len(wins)}
        actual=r.get('diagnostic_local_value') if name=='industry' else r['local_value']
        assert abs(modes['start']['win_pct']-actual)<1e-12
        rows.append({'year':year,'paper_periods':rec['paper_inferred_periods'],'paper_wins':rec['paper_inferred_wins'][name],
          'paper_pct':r['displayed_value'],**modes})
    summary={mode:{'matching_denominators':sum(r[mode]['periods']==r['paper_periods'] for r in rows),
      'mae_pp':sum(abs(r[mode]['win_pct']-r['paper_pct']) for r in rows)/len(rows)} for mode in ('start','end')}
    data[name]={'summary':summary,'rows':rows}
(base/'STOCK_YEAR_WIN_MAPPING_AUDIT.json').write_text(json.dumps(data,indent=2)+'\n')
print(json.dumps({k:v['summary'] for k,v in data.items()},indent=2))
print([(r['year'],r['paper_periods'],r['start']['periods'],r['end']['periods']) for r in data['long_short']['rows']])
