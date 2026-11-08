"""Run only predeclared cases using the existing frozen offline provider."""
import argparse,json,sys,traceback
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.small_three_evaluation import STUDY_ROOT,BASE_ROOT,CASES,freeze_plan,run_case
from quantradar2.dynamic_prepared import DynamicProvider,dump,sha

def main():
    p=argparse.ArgumentParser();p.add_argument('--freeze',action='store_true');p.add_argument('--cases',nargs='*');args=p.parse_args()
    if args.freeze:print(json.dumps(freeze_plan(),ensure_ascii=False));return
    plan=json.loads((STUDY_ROOT/'plan.json').read_text(encoding='utf-8'))
    assert plan['cases']==CASES and plan['identity']['snapshot_manifest_sha256']==sha(BASE_ROOT/'prepared/dynamic-manifest.json')
    from quantradar2 import small_three_evaluation as module
    implementation=Path(module.__file__);archive=STUDY_ROOT/'implementations'/(sha(implementation)+'.py')
    archive.parent.mkdir(exist_ok=True)
    if not archive.exists():archive.write_bytes(implementation.read_bytes())
    print('Verifying existing frozen provider; no QMT requests',flush=True)
    provider=DynamicProvider(BASE_ROOT/'prepared');assert not any(s.endswith('.XBJE') for s in provider.symbols)
    print('Frozen provider ready',flush=True)
    try:
        for identity in args.cases or []:
            case=next(c for c in CASES if c['id']==identity);folder=STUDY_ROOT/'cases'/identity
            if (folder/'complete.json').exists():print('Already complete '+identity,flush=True);continue
            print('Starting '+identity,flush=True)
            try:
                summary=run_case(provider,case);print('Completed '+json.dumps(summary,ensure_ascii=False),flush=True)
            except Exception as error:
                dump(folder/'failure.json',dict(error=repr(error),traceback=traceback.format_exc()));raise
    finally:provider._connection.close()

if __name__=='__main__':main()
