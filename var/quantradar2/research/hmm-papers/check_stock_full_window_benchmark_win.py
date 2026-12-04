"""Verify full-window benchmark comparison uses signal dates and final stub."""
from pathlib import Path
import json
import pandas as pd
base=Path(__file__).resolve().parent
quotes=pd.read_csv(base/'intake/000905.SH.csv').set_index('date').close
grid=list(quotes.iloc[::5].index)
assert len(grid)==562 and grid[-1]=='2018-08-13' and quotes.index[-1]=='2018-08-15'
series=quotes.loc[grid+[quotes.index[-1]]]
wins=int((series.diff().iloc[1:]>0).sum())
expected=100*wins/(len(series)-1)
pairs=[('PAPER1_COMPARISON_JUNE2007_PROXY.json','PAPER1_COMPARISON_JUNE2007_PROXY_BENCHMARK_WINS.json'),
       ('PAPER1_COMPARISON_LABEL_STABLE_JUNE2007_PROXY.json','PAPER1_COMPARISON_LABEL_STABLE_JUNE2007_PROXY_BENCHMARK_WINS.json')]
outputs=[]
for old,new in pairs:
    def read(name):
        return {r['id']:r for r in json.loads((base/name).read_bytes())['targets']}
    a,b=read(old),read(new)
    assert a.keys()==b.keys()
    changed=[k for k in a if a[k]!=b[k]]
    assert len(changed)==3
    for k in changed:
        assert a[k]['local_value']==100 and abs(b[k]['local_value']-expected)<1e-13
        assert b[k]['row']=='中证500' and b[k]['metric']=='win_pct'
    outputs.append({'before':old,'after':new,'changed':changed})
result={'periods':len(series)-1,'wins':wins,'full_window_win_pct':expected,'last_decision':grid[-1],
        'terminal_stub_end':quotes.index[-1],'outputs':outputs}
(base/'STOCK_FULL_WINDOW_BENCHMARK_WIN_AUDIT.json').write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
print(result)
