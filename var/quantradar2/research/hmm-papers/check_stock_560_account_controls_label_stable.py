from pathlib import Path
import hashlib,json,math
import numpy as np
import pandas as pd
base=Path(__file__).resolve().parent
sources={'grid_sha256':base/'STOCK_INDEX_560_GRID_RECONCILIATION.json',
         'qmt_sha256':base/'intake/000905.SH.csv',
         'official_sha256':base/'csi-000905-official-20070201-20180815.json'}
reconciliation=json.loads(sources['grid_sha256'].read_bytes())
match,=reconciliation['display_matches']
periods=reconciliation['paper']['periods']
assert periods==560 and all(match[key]=='close' for key in ('start_quote','regular_quote','end_quote'))
assert match['terminal_stub_sessions']==0
quotes=pd.read_csv(sources['qmt_sha256']).set_index('date')
grid=quotes.loc[match['start']:match['end']].index[::5]
assert len(grid)==periods+1 and grid[0]==match['start'] and grid[-1]==match['end']
provenance={'start':grid[0],'end':grid[-1],'periods':periods,
            **{key:hashlib.sha256(path.read_bytes()).hexdigest() for key,path in sources.items()}}
paths={'benchmark':None,'long_short':'stock-accounts-label-stable-v1/long_short','non_industry':'stock-accounts-label-stable-v1/buffered_index_hedge','industry':'industry-accounts-label-stable-v1/industry_float_june2007_proxy_hedge'}
paper={'benchmark':(122.83,7.26,33.64,56.07),'long_short':(9202.96,48.68,16.93,66.96),'non_industry':(401.46,14.82,8.33,59.11),'industry':(455.40,16.19,7.57,63.39)}
rows={}
for label,path in paths.items():
    nav=quotes.close/quotes.close.iloc[0] if path is None else pd.read_csv(base/path/'daily.csv').set_index('date').nav
    full_nav=nav
    original_daily_return=full_nav.div(full_nav.shift(fill_value=1))-1
    original_metrics={'sessions':len(full_nav),'end':full_nav.index[-1],'cumulative_pct':100*(full_nav.iloc[-1]-1),
        'annualized_250_pct':100*(full_nav.iloc[-1]**(250/len(full_nav))-1),
        'volatility_250_pct':100*original_daily_return.std()*math.sqrt(250)}
    nav=nav.loc[grid]
    returns=nav.pct_change().dropna()
    factor=nav.iloc[-1]/nav.iloc[0]
    r,a,v,w=paper[label]
    rows[label]={'original_daily_through_aug15':original_metrics,'aug06_from_initial_capital_pct':100*(nav.iloc[-1]-1),
                'cumulative_pct':100*(factor-1),'volatility_50_pct':100*returns.std()*math.sqrt(50),
                'volatility_25_pct':100*returns.std()*math.sqrt(25),
                'volatility_49_pct':100*returns.std()*math.sqrt(49),
                'volatility_24_5_pct':100*returns.std()*math.sqrt(24.5),
                'ann_48_pct':100*(factor**(48/560)-1),'yearly_periods_implied_by_paper_vol':(v/(100*returns.std()))**2,
                'yearly_periods_implied_by_paper_annual_pct':560*math.log1p(a/100)/math.log1p(r/100),
                'ann_50_pct':100*(factor**(50/560)-1),'ann_49_pct':100*(factor**(49/560)-1),
                'drawdown_pct':100*(nav/nav.cummax()-1).min(),'wins':int((returns>0).sum()),'win_pct':100*(returns>0).mean()}
official=pd.DataFrame(json.loads(sources['official_sha256'].read_bytes())['data'])
official.index=pd.to_datetime(official.tradeDate,format='%Y%m%d').dt.strftime('%Y-%m-%d')
official=official.close.loc[grid]
assert len(official)==561 and official.notna().all()
official_r=official.pct_change().dropna()
official_f=official.iloc[-1]/official.iloc[0]
rows['official_benchmark']={'compound_pct':100*(official_f-1),'annualized_49_pct':100*(official_f**(49/560)-1),
    'volatility_49_pct':100*official_r.std()*math.sqrt(49),'volatility_24_5_pct':100*official_r.std()*math.sqrt(24.5),
    'drawdown_pct':100*(official/official.cummax()-1).min(),'wins':int((official_r>0).sum()),'win_pct':100*(official_r>0).mean(),'provenance':provenance}
(base/'STOCK_INDEX_560_GRID_ACCOUNT_CONTROLS_LABEL_STABLE.json').write_text(json.dumps(rows,indent=2)+'\n')
print(json.dumps(rows,indent=2))




