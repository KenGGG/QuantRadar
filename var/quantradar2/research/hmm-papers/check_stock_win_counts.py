"""Reconcile paper 1 annual and full-period rebalance win counts."""
from pathlib import Path
from decimal import Decimal
import itertools,json
import pandas as pd

base=Path(__file__).resolve().parent
targets=pd.read_csv(base/'stock-accounts-v2/buffered_index_hedge/targets.csv')
decisions=sorted(targets.date.unique())
annual={'long_short':['79.55','59.18','83.67','60.42','71.43','63.27','65.96','63.27','79.59','61.22','55.10','57.14'],
'non_industry':['77.27','65.31','75.51','50.00','61.22','51.02','53.19','51.02','67.35','67.35','42.86','39.29'],
'industry':['79.55','67.35','77.55','60.42','59.18','57.14','61.70','69.39','67.35','63.27','38.78','57.14']}
overall={'long_short':'66.96','non_industry':'59.11','industry':'63.39'}
frozen_counts=pd.Series([d[:4] for d in decisions[1:]]).value_counts().to_dict()
def display(w,n):
    return str((Decimal(w)*100/Decimal(n)).quantize(Decimal('.01')))
years={}
for pos,year in enumerate(map(str,range(2007,2019))):
    feasible={}
    for n in range(frozen_counts[year]-2,frozen_counts[year]+3):
        counts={label:[w for w in range(n+1) if display(w,n)==values[pos]] for label,values in annual.items()}
        if all(len(v)==1 for v in counts.values()):
            feasible[n]={label:v[0] for label,v in counts.items()}
    assert len(feasible)==1,(year,feasible)
    n,wins=next(iter(feasible.items()))
    years[year]={'paper_inferred_periods':n,'frozen_complete_periods':frozen_counts[year],'paper_inferred_wins':wins}
total=sum(r['paper_inferred_periods'] for r in years.values())
aggregate={label:{'inferred_wins':sum(r['paper_inferred_wins'][label] for r in years.values()),'printed_pct':pct} for label,pct in overall.items()}
for label, row in aggregate.items():
    row['reconstructed_pct']=display(row['inferred_wins'],total)
    row['overall_compatible_counts']=[[w,n] for n in range(total-2,len(decisions)+2) for w in range(n+1) if display(w,n)==row['printed_pct']]
accounts={'non_industry':base/'stock-accounts-v2/buffered_index_hedge','long_short':base/'stock-accounts-v2/long_short','industry':base/'industry-accounts-june2007-v1/industry_float_june2007_proxy_hedge'}
tail={}
for label,path in accounts.items():
    nav=pd.read_csv(path/'daily.csv').set_index('date').nav
    intervals=nav.loc[decisions].pct_change().iloc[1:]
    y=intervals.loc['2018-01-01':]
    assert len(y)==30
    target=years['2018']['paper_inferred_wins'][label]
    feasible=[]
    for removed in itertools.combinations(y.index,2):
        kept=y.drop(list(removed))
        if int((kept>0).sum())==target:
            feasible.append(list(removed))
    x=y.iloc[:-2]
    partial=float(nav.iloc[-1]/nav.loc[decisions[-1]]-1)
    tail[label]={'partial_end_period_start':decisions[-1],'partial_end_period_end':nav.index[-1],'partial_end_period_return_pct':100*partial,'frozen_2018_wins':int((y>0).sum()),'paper_2018_inferred_wins':target,
                 'all_two_period_omissions_matching_wins':len(feasible),'last_two_omission_win_pct':display(int((x>0).sum()),len(x)),
                 'last_two_omission_compounded_pct':100*((1+x).prod()-1),
                 'last_two_period_ends':list(y.index[-2:])}
receipt={'annual':years,'paper_total_periods':total,'frozen_total_complete_periods':len(decisions)-1,'aggregate':aggregate,'qmt_tail_controls':tail}
(base/'STOCK_WIN_COUNT_RECONCILIATION.json').write_text(json.dumps(receipt,indent=2)+'\n')
print(json.dumps({k:v for k,v in receipt.items() if k!='annual'},indent=2))


