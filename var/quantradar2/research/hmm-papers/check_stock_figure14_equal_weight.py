"""Compare Figure 14's equal-weight legend with its official index benchmark."""
from pathlib import Path
import json
import numpy as np
import pandas as pd
from quantradar2.hmm_accounts import fractional_book
base=Path(__file__).resolve().parent
panel=base/'stock-panel-v2'
idx=pd.read_csv(base/'intake/000905.SH.csv').set_index('date').close
grid=idx.loc[:'2018-08-06'].index[::5]
assert len(grid)==561
dates=json.loads((panel/'dates.json').read_bytes())
symbols=np.array(json.loads((panel/'symbols.json').read_bytes()))
close=pd.DataFrame(np.load(panel/'economic_close.npy'),index=dates,columns=symbols).loc[grid]
member=np.load(panel/'member.npy')
accounts=base/'stock-accounts-label-stable-v1'
def schedules(path):
    targets=pd.read_csv(path/'targets.csv').query("date <= '2018-08-06'")
    result={d:g.set_index('symbol').weight for d,g in targets.groupby('date')}
    assert list(result)==list(grid)
    return result
def nav_for(prices,targets,cost):
    ledger,_=fractional_book(prices,targets,cost=cost)
    return ledger.set_index('date').nav
def metrics(nav):
    gross=nav.iloc[-1]/nav.iloc[0]
    return {'cumulative_pct':100*(gross-1),'annual48_pct':100*(gross**(48/560)-1),
            'max_drawdown_pct':100*(nav/nav.cummax()-1).min(),
            'win_pct':100*(nav.pct_change().dropna()>0).mean(),
            'year2009_pct':100*(nav.loc[:'2009-12-31'].iloc[-1]/nav.loc[:'2008-12-31'].iloc[-1]-1)}
eligible_schedule=schedules(accounts/'equal_eligible_universe')
all_schedule={}
for d in grid:
    i=dates.index(d)
    names=symbols[member[i]]
    assert len(names)==500 and close.loc[d,names].notna().all()
    all_schedule[d]=pd.Series(1/len(names),index=names)
eligible=nav_for(close,eligible_schedule,0.)
ref=pd.read_csv(accounts/'equal_eligible_universe/daily.csv').set_index('date').nav
np.testing.assert_allclose(eligible,ref.loc[grid],rtol=1e-11)
alternatives={'official_index':idx.loc[grid]/idx.loc[grid[0]],'equal_eligible':eligible,
              'equal_all_500':nav_for(close,all_schedule,0.)}
old=schedules(accounts/'buffered_index_hedge')
results={}
for name,b in alternatives.items():
    prices=close.assign(CSI500_INDEX=b)
    hedge=nav_for(prices,old,.002)
    if name=='official_index':
        ref=pd.read_csv(accounts/'buffered_index_hedge/daily.csv').set_index('date').nav
        np.testing.assert_allclose(hedge,ref.loc[grid],rtol=1e-11)
    results[name]={'benchmark':metrics(b),'hedge':metrics(hedge)}
(base/'STOCK_FIG14_EQUAL_WEIGHT_BENCHMARK.json').write_text(json.dumps(results,indent=2)+'\n')
print(json.dumps(results,indent=2))
