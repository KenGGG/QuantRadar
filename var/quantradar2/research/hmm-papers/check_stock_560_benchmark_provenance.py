"""Verify the 560-grid sources and demonstrate unbound API metadata."""
from pathlib import Path
import hashlib,json
import numpy as np
import pandas as pd
from quantradar2.hmm_study import add_benchmark_grid
base=Path(__file__).resolve().parent
qmt_path=base/'intake/000905.SH.csv'
official_path=base/'csi-000905-official-20070201-20180815.json'
grid_path=base/'STOCK_INDEX_560_GRID_RECONCILIATION.json'
account_path=base/'STOCK_INDEX_560_GRID_ACCOUNT_CONTROLS.json'
def read(p):
    return json.loads(p.read_bytes())
qmt=pd.read_csv(qmt_path).set_index('date').close
official=pd.DataFrame(read(official_path)['data'])
official.index=pd.to_datetime(official.tradeDate,format='%Y%m%d').dt.strftime('%Y-%m-%d')
reconciliation=read(grid_path)
sample,=reconciliation['display_matches']
dates=qmt.loc[sample['start']:sample['end']].index[::5]
assert len(dates)==561 and dates[-1]==sample['end']
official_values=official.close.loc[dates]
assert len(official_values)==561 and official_values.notna().all()
controls=read(account_path)
archive=controls['official_benchmark']
assert archive==read(base/'STOCK_INDEX_560_GRID_ACCOUNT_CONTROLS_LABEL_STABLE.json')['official_benchmark']
np.testing.assert_allclose(100*(official_values.iloc[-1]/official_values.iloc[0]-1),archive['compound_pct'],atol=1e-12)
target={'row':'中证500','table':'table1','metric':'return_pct','displayed_value':122.83,'tolerance_display_units':.005}
add_benchmark_grid(base,[target])
assert target["benchmark_grid"]["end"]=="2018-08-06"
assert target["benchmark_grid"]["matches_display"]
result={'official_grid_observations':len(dates),'official_grid_return_pct':archive['compound_pct'],
        'official_aug15_return_pct':float(100*(official.loc['2018-08-15','close']/official_values.iloc[0]-1)),
        'input_sha256':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (qmt_path,official_path,grid_path,account_path)},
        'grid_date_sha256':hashlib.sha256(('\n'.join(dates)+'\n').encode()).hexdigest(),
        'verified_api_publishes_audit_matched_grid':True}
(base/'STOCK_560_BENCHMARK_PROVENANCE_AUDIT.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(result,indent=2))

