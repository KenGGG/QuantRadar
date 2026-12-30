"""Check whether the paper annualizes already-complete calendar-year returns."""
from pathlib import Path
import json
import pandas as pd
base=Path(__file__).resolve().parent
data=json.loads((base/'PAPER1_COMPARISON_LABEL_STABLE_JUNE2007_PROXY_BENCHMARK_WINS.json').read_bytes())['targets']
table_map={'table2':base/'stock-accounts-label-stable-v1/long_short/daily.csv',
           'table4':base/'stock-accounts-label-stable-v1/buffered_index_hedge/daily.csv',
           'table6':base/'industry-accounts-label-stable-v1/industry_float_june2007_proxy_hedge/daily.csv'}
rows=[]
for table,path in table_map.items():
    source={ (r['row'],r['metric']):r for r in data if r['table']==table}
    nav=pd.read_csv(path).set_index('date').nav
    for year in map(str,range(2007,2019)):
        annual,ret=(source[year,m] for m in ('annual_pct','return_pct'))
        key='diagnostic_local_value' if table=='table6' else 'local_value'
        part=nav.loc[year+'-01-01':year+'-12-31']
        before=nav.loc[:str(int(year)-1)+'-12-31']
        factor=part.iloc[-1]/(before.iloc[-1] if len(before) else 1.)
        local=100*(factor**(250/len(part))-1)
        assert abs(local-annual[key])<1e-10
        assert abs(100*(factor-1)-ret[key])<1e-10
        full='2008'<=year<='2017'
        if full:
            assert annual['displayed_value']==ret['displayed_value']
        rows.append({'table':table,'year':year,'full_year':full,'sessions':len(part),'published_annual_pct':annual['displayed_value'],
           'published_year_return_pct':ret['displayed_value'],'local_annual_250_pct':local,
           'local_realized_year_pct':100*(factor-1),'year_identity_minus_current_pp':100*(factor-1)-local})
full=[r for r in rows if r['full_year']]
summary={'complete_year_rows':len(full),'published_equal_raw':sum(r['published_annual_pct']==r['published_year_return_pct'] for r in full),
    'largest_abs_local_correction':max(full,key=lambda r:abs(r['year_identity_minus_current_pp'])),
    'half_pp_count_current':sum(abs(r['local_annual_250_pct']-r['published_annual_pct'])<=.5 for r in full if r['table']!='table6'),
    'half_pp_count_year_identity':sum(abs(r['local_realized_year_pct']-r['published_annual_pct'])<=.5 for r in full if r['table']!='table6')}
(base/'STOCK_FULL_YEAR_ANNUALIZATION_AUDIT.json').write_text(json.dumps({'summary':summary,'rows':rows},indent=2,default=lambda v:v.item())+'\n')
print(json.dumps(summary,indent=2,default=lambda v:v.item()))

