"""Infer partial-year CAGR exponent constraints from paper display rounding."""
from pathlib import Path
import json,math,itertools
import pandas as pd
base=Path(__file__).resolve().parent
targets=json.loads((base/'PAPER1_COMPARISON_LABEL_STABLE_JUNE2007_PROXY_YEARLY_ANNUAL.json').read_bytes())['targets']
source={(r['table'],r['row'],r['metric']):r['displayed_value'] for r in targets}
quotes=pd.read_csv(base/'intake/000905.SH.csv').set_index('date')
period_counts=json.loads((base/'STOCK_WIN_COUNT_RECONCILIATION.json').read_bytes())['annual']
summary={}
grid=quotes.index[::5]
for year in ('2007','2018'):
    n=int(quotes.index.str.startswith(year).sum())
    rows=[]
    for table in ('table2','table4','table6'):
        ret,annual=(source[table,year,k] for k in ('return_pct','annual_pct'))
        bounds=sorted(math.log1p((annual+a)/100)/math.log1p((ret+r)/100) for a,r in itertools.product((-.005,.005),repeat=2))
        center=math.log1p(annual/100)/math.log1p(ret/100)
        rows.append({'table':table,'published_return_pct':ret,'published_annual_pct':annual,'exponent':center,'interval':[bounds[0],bounds[-1]]})
    common=[max(r['interval'][0] for r in rows),min(r['interval'][1] for r in rows)]
    fits=[]
    for numerator,denominator in itertools.product(range(40,61),range(23,50)):
        if common[0]<=numerator/denominator<=common[1]:
            fits.append([numerator,denominator])
    n_periods=period_counts[year]['paper_inferred_periods']
    year_grid=[i for i,d in enumerate(grid) if d.startswith(year)]
    first=year_grid[0] if year=='2007' else year_grid[0]-1
    end=first+n_periods
    elapsed=(pd.Timestamp(grid[end])-pd.Timestamp(grid[first])).days
    calendar_exponent=365/elapsed
    assert common[0]<=calendar_exponent<=common[1]
    summary[year]={'grid_candidate':{'start':grid[first],'end':grid[end],'periods':n_periods,
                    'elapsed_calendar_days':elapsed,'calendar_exponent':calendar_exponent,'next_grid_date':grid[end+1]},
                   'rows':rows,'intersection':common,'intersection_exists':common[0]<=common[1],
                   'frozen_sessions':n,'current_exponent_250':250/n,'paper_inferred_win_periods':period_counts[year]['paper_inferred_periods'],
                   'common_small_integer_ratios':fits}
summary['missing_final_period_implied_by_paper']={}
for year_table,full_table,label in (('table2','table1','多空'),('table4','table3','指数对冲'),('table6','table5','指数对冲')):
    full=source[full_table,label,'return_pct']
    years=[source[year_table,str(y),'return_pct'] for y in range(2007,2019)]
    positive_bound=[100*((1+(full+f)/100)/math.prod(1+(y+r)/100 for y in years)-1)
                    for f,r in ((-.005,.005),(.005,-.005))]
    assert positive_bound[0]>0
    summary['missing_final_period_implied_by_paper'][year_table]=positive_bound
(base/'STOCK_PARTIAL_YEAR_ANNUALIZATION_AUDIT.json').write_text(json.dumps(summary,indent=2)+'\n')
print(json.dumps(summary,indent=2))


