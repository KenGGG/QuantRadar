from pathlib import Path
import subprocess,os,time,sys
root=Path.cwd();base=root/'var/quantradar2/research/hmm-papers'
message,*paths=sys.argv[1:]
assert paths and all((root/p).resolve().is_relative_to(root) and (root/p).is_file() for p in paths)
assert 'docs/CURRENT_STATE.md' not in paths and 'docs/ACTIVE_PHASE.md' not in paths
def git(*args,env=None,input=None):
    r=subprocess.run(['git',*args],input=input,capture_output=True,env=env)
    if r.returncode:raise RuntimeError(r.stderr.decode(errors='replace'))
    return r.stdout
head=git('rev-parse','HEAD').decode().strip();index=base/('checkpoint-'+str(time.time_ns())+'.index');assert not index.exists()
env=os.environ.copy();env['GIT_INDEX_FILE']=str(index);git('read-tree',head,env=env)
git('add','-f','--',*paths,env=env)
marker='Previous milestone below is superseded for scheduling and remains incomplete; its external-access blocker and evidence are preserved.'
working=(root/'docs/ACTIVE_PHASE.md').read_text(encoding='utf-8');prior=git('show',head+':docs/ACTIVE_PHASE.md').decode('utf-8')
assert working.count(marker)==1 and prior.count(marker)==1
blob=git('hash-object','-w','--stdin',input=(working.split(marker)[0]+marker+prior.split(marker)[1]).encode()).decode().strip()
git('update-index','--add','--cacheinfo','100644,'+blob+',docs/ACTIVE_PHASE.md',env=env)
assert git('rev-parse','HEAD').decode().strip()==head
assert set(git('diff','--cached','--name-only',env=env).decode().splitlines())<=set(paths)|{'docs/ACTIVE_PHASE.md'}
print(git('-c','user.name=Codex','-c','user.email=codex@openai.com','commit','-m',message,env=env).decode(errors='replace'))
git('reset','HEAD','--',*paths,'docs/ACTIVE_PHASE.md')
