"""Capture current runtime identity for offline replay; never copy account config."""
from pathlib import Path
from datetime import datetime,timezone
from importlib.metadata import version
import sys,json,hashlib
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.runtime import engine_identity
BASE=ROOT/'var/quantradar2/research/hmm-papers';OUT=BASE/'runtime-snapshot'

def main():
    if (OUT/'manifest.json').exists():raise SystemExit('Existing runtime snapshot retained')
    OUT.mkdir(exist_ok=True);identity=engine_identity()
    paths=[ROOT/'backend/quantradar2'/name for name in ['runtime.py','compat_engine.py','dynamic_prepared.py','prepared.py','qmt_history.py','qmt_files.py']]
    native=Path(identity['bullettrade_source'])
    paths.extend([native/'core/engine.py',native/'core/models.py',native/'core/settings.py',native/'data/api.py'])
    manifest={'captured_at':datetime.now(timezone.utc).isoformat(),'engine_identity':identity,
      'models':{name:version(name) for name in ['numpy','pandas','scipy','scikit-learn','hmmlearn']},
      'timing':'Captured after primary native run and during final replay; do not claim original pre-run SDK fingerprint was recorded.',
      'files':{}}
    for i,p in enumerate(paths):
        name=str(i)+'-'+p.name;data=p.read_bytes();(OUT/name).write_bytes(data)
        manifest['files'][name]={'source':str(p),'sha256':hashlib.sha256(data).hexdigest()}
    (OUT/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print(json.dumps({'engine_sha256':identity['engine_sha256'],'files':len(paths)}))

if __name__=='__main__':main()
