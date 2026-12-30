"""Test 560-period CSI500 grids against the identical published benchmark constraints."""
from pathlib import Path
import itertools,json
import numpy as np
import pandas as pd
base=Path(__file__).resolve().parent
csv=pd.read_csv(base/'intake/000905.SH.csv').set_index('date')
frozen=pd.read_csv(base/'stock-accounts-v2/buffered_index_hedge/targets.csv')
decisions=sorted(frozen.date.unique())
assert decisions==list(csv.index[::5])
target=np.array([122.83,-71.72,56.07])
periods=560
rows=[]
for first in range(11):
    for stub in range(5):
        for start_kind,grid_kind,end_kind in itertools.product(('open','close'),repeat=3):
            n_regular=periods+1-int(bool(stub))
            points=first+np.arange(n_regular)*5
            if stub:
                points=np.append(points,points[-1]+stub)
            if points[-1]>=len(csv):
                continue
            levels=csv[grid_kind].to_numpy()[points].copy()
            levels[0]=csv[start_kind].iloc[points[0]]
            levels[-1]=csv[end_kind].iloc[points[-1]]
            ratios=levels[1:]/levels[:-1]
            metric=100*np.array([levels[-1]/levels[0]-1,(levels/np.maximum.accumulate(levels)-1).min(),(ratios>1).mean()])
            errors=abs(metric-target)
            rows.append({'start':csv.index[points[0]],'end':csv.index[points[-1]],'start_quote':start_kind,
                         'regular_quote':grid_kind,'end_quote':end_kind,'terminal_stub_sessions':stub,'wins':int((ratios>1).sum()),
                         'compound_pct':float(metric[0]),'max_drawdown_pct':float(metric[1]),'win_pct':float(metric[2]),
                         'abs_errors_pp':errors.tolist()})
assert rows
matches=[r for r in rows if max(r['abs_errors_pp'])<.005]
closest=min(rows,key=lambda r:max(r['abs_errors_pp']))
with_wins=[r for r in rows if r['abs_errors_pp'][2]<.005]
near=[r for r in rows if max(r['abs_errors_pp'])<=.5]
out={'paper':{'periods':periods,'returns_pct':target.tolist(),'wins':314},'grid_count':len(rows),
     'grid_scope':'start within first 11 frozen sessions, five-session steps, terminal stub 0–4 sessions, all open/close quote triplets',
     'exact_metric_counts':[sum(r['abs_errors_pp'][i]<.005 for r in rows) for i in range(3)],
     'closest_minimax':closest,'closest_with_printed_win_pct':min(with_wins,key=lambda r:max(r['abs_errors_pp'])) if with_wins else None,
     'display_matches':matches,'all_within_half_pp':near,'all_grid_results':rows}
(base/'STOCK_INDEX_560_GRID_RECONCILIATION.json').write_text(json.dumps(out,indent=2)+'\n')
print(json.dumps({k:v for k,v in out.items() if k!='all_grid_results'},indent=2))
