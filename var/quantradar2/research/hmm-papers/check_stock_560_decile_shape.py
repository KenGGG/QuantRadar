"""Reconcile paper 1 Figure 12 decile returns on the benchmark-matched grid."""
from pathlib import Path
import json
import numpy as np
import pandas as pd
from scipy.stats import spearmanr
base=Path(__file__).resolve().parent
repo=base.parents[3]
idx=pd.read_csv(base/'intake/000905.SH.csv').set_index('date')
grid=idx.loc[:'2018-08-06'].index[::5]
assert len(grid)==561
paper=[2290,927,937,629,312,232,128,37,-33,-81]
navs={}
rows=[]
for i,shown in enumerate(paper,1):
    nav=pd.read_csv(base/f'stock-accounts-v2/decile{i}/daily.csv').set_index('date').nav
    navs[i]=nav.loc[grid]
    asof=100*(navs[i].iloc[-1]/navs[i].iloc[0]-1)
    rows.append({'decile':i,'paper_pct':shown,'aug06_pct':asof,'aug15_pct':100*(nav.iloc[-1]-1),'aug06_gap_pp':asof-shown})
top_p=1+2289.53/100
bottom_p_low,bottom_p_high=1-81.5/100,1-80.5/100
min_max_ratio=[100*(top_p/bottom_p_high-1),100*(top_p/bottom_p_low-1)]
assert not min_max_ratio[0]<=9202.96<=min_max_ratio[1]
ls=pd.read_csv(base/'stock-accounts-v2/long_short/daily.csv').set_index('date').nav.loc[grid]
top,bottom=navs[1].pct_change().dropna(),navs[10].pct_change().dropna()
synthetic=(1+top-bottom).cumprod()
np.testing.assert_allclose(synthetic,ls.iloc[1:],rtol=1e-11)
def signs(data):
    return int(sum(data[i]>data[i+1] for i in range(len(data)-1)))
actual=[r['aug06_pct'] for r in rows]
receipt={'rows':rows,'decile_cumulative_spearman':float(spearmanr(paper,actual).statistic),
         'adjacent_decreases_paper':signs(paper),'adjacent_decreases_frozen':signs(actual),
         'paper_top_over_bottom_relative_return_bounds_pct':min_max_ratio,'paper_long_short_reported_pct':9202.96,
         'frozen_top_minus_bottom_period_compound_pct':100*(synthetic.iloc[-1]-1)}
(base/'STOCK_560_DECILE_SHAPE.json').write_text(json.dumps(receipt,indent=2)+'\n')
print(json.dumps(receipt,indent=2))

