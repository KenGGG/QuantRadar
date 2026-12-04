"""One audited cache migration: unchanged preparation, corrected runtime only.

Preserves the original cache and its producing-source hash. Refuses migration
unless the actual old source matches its recorded hash and preparation ASTs are
identical except the cache fingerprint expression. All payloads are verified.
"""
import ast,copy,hashlib,json,shutil,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.dynamic_prepared import dump,sha,verify,preparation_fingerprint
OUT=ROOT/'var/quantradar2/research/small-three-positive'

def normalized(source):
    tree=ast.parse(source.split('\nclass DynamicProvider',1)[0])
    tree.body=[n for n in tree.body if not isinstance(n,ast.FunctionDef) or n.name!='preparation_fingerprint']
    for node in ast.walk(tree):
        if isinstance(node,ast.Dict):
            for i,key in enumerate(node.keys):
                if isinstance(key,ast.Constant) and key.value=='code':node.values[i]=ast.Constant('CACHE_IDENTITY_ONLY')
    return ast.dump(tree,include_attributes=False)

def main():
    old_source=OUT/'provider-before-exday-fix.py';new_source=ROOT/'backend/quantradar2/dynamic_prepared.py'
    assert normalized(old_source.read_text(encoding='utf-8'))==normalized(new_source.read_text(encoding='utf-8'))
    info=json.loads((OUT/'preparation-result.json').read_text(encoding='utf-8'))
    old=ROOT/'var/quantradar2/data-cache'/('dynamic-'+info['dataset_key']);manifest=verify(old)
    data=json.loads((old/'dataset.json').read_text(encoding='utf-8'));spec=copy.deepcopy(data['source_spec'])
    assert spec['code']==sha(old_source),'Prior producing source does not match frozen identity'
    for name,expected in spec['files'].items():
        p=Path(name);actual=[p.stat().st_size,p.stat().st_mtime_ns] if p.exists() else None
        assert actual==expected,('QMT source changed',name)
    original_code=spec['code'];spec['code']=preparation_fingerprint()
    key=hashlib.sha256(json.dumps(spec,sort_keys=True).encode()).hexdigest()
    destination=old.parent/('dynamic-'+key)
    assert not destination.exists(),'Migration destination already exists'
    shutil.copytree(old,destination)
    data['source_spec']=spec
    evidence={'previous_dataset_key':info['dataset_key'],'producing_module_sha256':original_code,
        'preparation_ast_unchanged':True,'old_manifest_verified':True,'qmt_source_identities_unchanged':True,
        'runtime_only_fix':'ex-day price-limit reference and empty reporting metadata',
        'new_dataset_key':key,'preparation_fingerprint':spec['code']}
    data['cache_reuse']=evidence;dump(destination/'dataset.json',data)
    manifest['dataset_key']=key;manifest['files']['dataset.json']=sha(destination/'dataset.json')
    dump(destination/'dynamic-manifest.json',manifest);verify(destination)
    dump(OUT/'CACHE_REUSE_AUDIT.json',evidence);print(json.dumps(evidence),flush=True)

if __name__=='__main__':main()
