"""Paper 1 Tables 1/3/5 CSI500 volatility arithmetic and frozen-series controls."""
from pathlib import Path
import json,math
import numpy as np
import pandas as pd
base=Path(__file__).resolve().parent
prices=pd.read_csv(base/'intake/000905.SH.csv').set_index('date').loc['2007-02-01':'2018-08-15']
assert len(prices)==2808
high,low=33.64,23.79
rounding_half_width=.005
scaled_low_interval=[(low+s*rounding_half_width)*math.sqrt(2) for s in (-1,1)]
overlap=[max(high-rounding_half_width,scaled_low_interval[0]),min(high+rounding_half_width,scaled_low_interval[1])]
assert overlap[0]<overlap[1]
records=[]
for field in ('close','open'):
    series=prices[field]
    for step in (1,2,5,10):
        for phase in range(step):
            for append_terminal in (False,True):
                sampled=series.iloc[phase::step]
                if append_terminal and sampled.index[-1]!=series.index[-1]:
                    sampled=pd.concat([sampled,series.iloc[-1:]])
                if append_terminal and series.iloc[phase::step].index[-1]==series.index[-1]:
                    continue
                for mode in ('simple','log'):
                    daily=sampled.pct_change().dropna() if mode=='simple' else np.log(sampled).diff().dropna()
                    for ddof in (0,1):
                        sd=float(daily.std(ddof=ddof))*100
                        for session_basis in (240,244,245,250,252):
                            vol=sd*math.sqrt(session_basis/step)
                            records.append({'field':field,'step':step,'phase':phase,'append_terminal':append_terminal,
                              'returns':mode,'ddof':ddof,'annual_sessions':session_basis,'periods':len(daily),
                              'annual_vol_pct':vol,'effective_sessions_to_printed_high':step*(high/sd)**2,
                              'effective_sessions_to_printed_low':step*(low/sd)**2})
closest={str(target):min(records,key=lambda row:abs(row['annual_vol_pct']-target)) for target in (high,low)}
paired=[r for r in records if overlap[0]<=r['annual_vol_pct']<overlap[1]]
direct=[r for r in records if r['field']=='close' and r['annual_sessions']==250 and r['returns']=='simple' and r['phase']==0 and r['ddof']==1 and not r['append_terminal']]
result={'paper':{'table_1_pct':high,'tables_3_and_5_pct':low,'ratio':high/low,'squared_ratio':(high/low)**2,
                 'sqrt_two_consistent_with_display':True,'sqrt_two_high_pct_overlap':overlap},
        'controls':{'count':len(records),'closest':closest,'paired_sqrt_two_rounding_matches':paired,'close_simple_250_phase0':direct,
                    'minimum_annual_vol_pct':min(r['annual_vol_pct'] for r in records),
                    'maximum_annual_vol_pct':max(r['annual_vol_pct'] for r in records)}}
(base/'STOCK_INDEX_VOLATILITY_RECONCILIATION.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(result,indent=2))

