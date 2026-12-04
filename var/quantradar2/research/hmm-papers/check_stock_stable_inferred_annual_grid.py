from pathlib import Path
import json,math
import pandas as pd
base=Path(__file__).resolve().parent
source=json.loads((base/'PAPER1_COMPARISON_LABEL_STABLE_JUNE2007_PROXY_YEARLY_ANNUAL.json').read_bytes())['targets']
source={(r['table'],r['row'],r['metric']):r['displayed_value'] for r in source}
counts=json.loads((base/'STOCK_WIN_COUNT_RECONCILIATION.json').read_bytes())
limits=json.loads((base/'STOCK_PARTIAL_YEAR_ANNUALIZATION_AUDIT.json').read_bytes())
grid=pd.read_csv(base/'intake/000905.SH.csv').date.iloc[::5].tolist()
grid=grid[:grid.index('2018-08-06')+1]
cases={
'long_short':('stock-accounts-label-stable-v1/long_short','table2','table1','多空'),
'non_industry':('stock-accounts-label-stable-v1/buffered_index_hedge','table4','table3','指数对冲'),
'industry':('industry-accounts-label-stable-v1/industry_float_june2007_proxy_hedge','table6','table5','指数对冲')}
results={}
for key,(path,table,full_table,full_label) in cases.items():
    nav=pd.read_csv(base/path/'daily.csv').set_index('date').nav.loc[grid]
    factors=nav.pct_change().dropna()+1
    final=factors.iloc[-1]
    factors=factors.iloc[:-1]
    rows=[]
    for year,rec in counts['annual'].items():
        yr=factors[factors.index.str.startswith(year)]
        n=len(yr); wins=int((yr>1).sum())
        assert n==rec['paper_inferred_periods']
        period=math.prod(yr)
        exponent=limits[year]['grid_candidate']['calendar_exponent'] if year in ('2007','2018') else 1
        rows.append({'year':year,'periods':n,'wins':wins,'paper_wins':rec['paper_inferred_wins'][key],
                     'win_pct':100*wins/n,'paper_win_pct':source[table,year,'win_pct'],
                     'return_pct':100*(period-1),'paper_return_pct':source[table,year,'return_pct'],
                     'annual_pct':100*(period**exponent-1),'paper_annual_pct':source[table,year,'annual_pct']})
    f559=math.prod(factors); f560=f559*final
    assert abs(f560-nav.iloc[-1]/nav.iloc[0])<1e-9
    results[key]={'years':rows,'year_win_count_matches':sum(x['wins']==x['paper_wins'] for x in rows),
        'years_return_half_pp':sum(abs(x['return_pct']-x['paper_return_pct'])<=.5 for x in rows),
        'years_annual_half_pp':sum(abs(x['annual_pct']-x['paper_annual_pct'])<=.5 for x in rows),
        'cumulative_559_pct':100*(f559-1),'cumulative_560_pct':100*(f560-1),
        'paper_cumulative_560_pct':source[full_table,full_label,'return_pct'],
        'wins_559':int((factors>1).sum()),'wins_560':int((factors>1).sum())+int(final>1),
        'paper_wins_560':counts['aggregate'][key]['inferred_wins']+1,
        'final_interval_return_pct':100*(final-1),
        'paper_implied_final_return_bounds_pct':limits['missing_final_period_implied_by_paper'][table]}
receipt={'first_grid_point':grid[0],'annual_last_grid_point':grid[-2],'full_last_grid_point':grid[-1],'results':results}
(base/'STOCK_STABLE_INFERRED_ANNUAL_GRID.json').write_text(json.dumps(receipt,indent=2)+'\n')
print(json.dumps({k:{a:b for a,b in r.items() if a!='years'} for k,r in results.items()},indent=2))
