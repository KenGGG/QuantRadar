"""Select between two converged starts using same-date training likelihood only."""
from pathlib import Path
import json, shutil
base=Path(__file__).resolve().parent
out=base/'stock-seed-likelihood-2009-v1'
(out/'scores').mkdir(parents=True,exist_ok=True)
rows=[]
for alt in json.loads((base/'stock-seed-2009-v1/result.json').read_text()):
    day=alt['date']
    orig=json.loads((base/'stock-model-v2/models'/(day+'.fit.json')).read_text())
    assert orig['training_identity_sha256']==alt['training_identity_sha256']
    assert orig['positive_improvement_within_tolerance'] and alt['positive_improvement_within_tolerance']
    selected=alt if alt['last_likelihood']>orig['last_likelihood'] else orig
    source=base/('stock-seed-2009-v1' if selected is alt else 'stock-model-v2')
    shutil.copyfile(source/'scores'/(day+'.npz'),out/'scores'/(day+'.npz'))
    rows.append(dict(selected,selected_alternate=(selected is alt),alternate_minus_baseline_train_ll=alt['last_likelihood']-orig['last_likelihood']))
(out/'result.json').write_text(json.dumps(rows,indent=2)+'\n')
print(sum(r['selected_alternate'] for r in rows),len(rows))
