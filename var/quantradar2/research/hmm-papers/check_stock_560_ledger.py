"""Frozen 560-grid ledger construction and costs on the paper 1 strategy books."""
from pathlib import Path
import json
import numpy as np
import pandas as pd
from quantradar2.hmm_accounts import fractional_book
base=Path(__file__).resolve().parent
panel=base/'stock-panel-v2'
idx=pd.read_csv(base/'intake/000905.SH.csv').set_index('date')
grid=idx.loc[:'2018-08-06'].index[::5]
assert len(grid)==561
dates=json.loads((panel/'dates.json').read_bytes())
symbols=json.loads((panel/'symbols.json').read_bytes())
prices=pd.DataFrame(np.load(panel/'economic_close.npy'),index=dates,columns=symbols).loc[grid].copy()
prices['CSI500_INDEX']=idx.close.loc[grid]/idx.close.iloc[0]
cases={'long_short':('stock-accounts-v2/long_short',9202.96,48.68,49),
       'non_industry':('stock-accounts-v2/buffered_index_hedge',401.46,14.82,48),
       'industry':('industry-accounts-june2007-v1/industry_float_june2007_proxy_hedge',455.40,16.19,49)}
results={}
for label,(path,printed,annual,yearly) in cases.items():
    account=base/path
    target=pd.read_csv(account/'targets.csv').query("date <= '2018-08-06'")
    schedule={d:g.set_index('symbol').weight for d,g in target.groupby('date')}
    assert list(schedule)==list(grid)
    expected=pd.read_csv(account/'daily.csv').set_index('date').nav.loc[grid]
    is_short=label=='long_short'
    rows={}
    def add(name,nav,first=None):
        initial=nav.iloc[0] if first is None else first
        final=float(nav.iloc[-1]/initial)
        peak=nav.cummax().clip(lower=initial)
        daily=nav.pct_change().dropna()
        rows[name]={'cumulative_pct':100*(final-1),'annual_pct':100*(final**(yearly/560)-1),
                    'year_2009_pct':100*(nav.loc[:'2009-12-31'].iloc[-1]/nav.loc[:'2008-12-31'].iloc[-1]-1),'drawdown_pct':100*(nav/peak-1).min(),'wins':int((daily>0).sum())}
    for fee in ((0.,) if is_short else (0.,.001,.002)):
        ledger,_=fractional_book(prices,schedule,cost=fee)
        nav=ledger.set_index('date').nav
        add('signed_book_fee_'+str(fee),nav)
        if fee==(0 if is_short else .002):
            np.testing.assert_allclose(nav,expected,rtol=1e-11)
            add('signed_book_from_capital',nav,1.)
    stock_r=[]
    short_r=[]

    for start,end in zip(grid[:-1],grid[1:]):
        w=schedule[start]
        q=prices.loc[end,w.index]/prices.loc[start,w.index]-1
        stock_r.append(float((w[w>0]*q[w>0]).sum()))
        short_r.append(float((-w[w<0]*q[w<0]).sum()))

    long=np.asarray(stock_r)
    short=np.asarray(short_r)
    # Constant-dollar target reset each interval, no fees.
    reset=1+long-short
    np.testing.assert_allclose(np.r_[1.,np.cumprod(reset)], fractional_book(prices,schedule,cost=0.)[0].nav,rtol=1e-11)
    def compound(returns):
        return pd.Series(np.r_[1.,np.cumprod(1+returns)],index=grid)
    add('compound_difference_no_fee',compound(long-short))
    add('relative_wealth_no_fee',compound((1+long)/(1+short)-1))
    if not is_short:
        long_schedule={d:w[w>0] for d,w in schedule.items()}
        for fee in (.001,.002):
            long_nav=fractional_book(prices,long_schedule,cost=fee)[0].set_index('date').nav
            long_net=long_nav.pct_change().dropna().to_numpy()
            add('compound_difference_long_only_fee_'+str(fee),compound(long_net-short))
            add('relative_wealth_long_only_fee_'+str(fee),compound((1+long_net)/(1+short)-1))
    results[label]={'paper_cumulative_pct':printed,'paper_annual_pct':annual,'annual_periods':yearly,'controls':rows}
(base/'STOCK_560_LEDGER_CONSTRUCTION.json').write_text(json.dumps(results,indent=2)+'\n')
for k,r in results.items():
    print(k,{s:round(v['cumulative_pct'],4) for s,v in r['controls'].items()})

