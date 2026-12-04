"""修正版发布与旧实验归档视图；没有独立审核不得替换主结果。"""
import copy,json,os
from pathlib import Path


def read(path):return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else None


def published(base):
    value=read(base/'reproduction-v3/published-result.json')
    if value and value.get('revision')=='canonical-v3' and value.get('full_pipeline_executed') and (value.get('audit') or {}).get('passed'):return value
    return None


def apply_revision(result,base):
    progress=read(base/'reproduction-v3/progress.json');legacy=read(base/'reproduction-v3/legacy-pair-audit.json')
    if not progress and not legacy:return result
    result['repair_progress']=progress
    result['inference_repair']=dict(status='recomputing',legacy=legacy,policy='canonical-sample-v3',training_weights_unchanged=True)
    result['evaluation_progress']=None;result.pop('progress',None)
    revised=published(base)
    if not revised:
        result['status']='repair_in_progress'
        result['variants']=[dict(v,label='旧随机协议（修正重跑中） · '+v['label']) for v in result.get('variants',[])]
        return result
    archived=[]
    for variant in result.get('variants',[]):
        item=copy.deepcopy(variant);item['id']='legacy-'+item['id'];item['label']='旧随机协议（已归档） · '+item['label'];item['protocol_revision']='legacy-v2';archived.append(item)
    result['legacy_trained_rolling_selection']=result.get('trained_rolling_selection')
    result['legacy_base_rolling_selection']=result.get('rolling_selection')
    result['legacy_trained_protocol']=result.get('trained_protocol')
    result['legacy_base_protocol']=read(base/'reproduction/protocol.json') or result.get('protocol')
    result['legacy_trained_environment']=result.get('trained_environment');result['legacy_base_environment']=result.get('environment')
    result['variants']=revised['variants']+archived
    for key in ['status','revision','protocol','data','full_pipeline_executed','full_reproduction','seed_stability','naive_baseline','diagnostic_rolling250','period_diagnostics','inference_repair']:
        if key in revised:result[key]=revised[key]
    result['environment']={**(result.get('environment') or {}),**revised['environment']}
    result['trained_environment']=revised['environment'];result['trained_protocol']=revised['protocol']
    result['base_environment']=revised.get('base_environment')
    result['trained_rolling_selection']=revised['rolling_selection'];result['rolling_selection']=revised.get('base_rolling_selection',[])
    result['trained_audit']=revised['audit'];result['inference_repair']['status']='audited'
    return result


def evidence_files(directory):
    for folder,dirs,files in os.walk(directory):
        dirs[:]=[name for name in dirs if name not in {'cache','smoke'} and not (Path(folder)/name).is_symlink()]
        for name in sorted(files):
            path=Path(folder)/name
            if path.suffix in {'.csv','.json','.md'} and not path.is_symlink():yield path


def export_groups(base):
    old=base/'reproduction';new=base/'reproduction-v3';revised=published(base)
    if not revised:return [(old,'')]
    seed=revised['inference_repair']['primary_seed']
    groups=[(new/'models/base'/('seed-'+str(seed)),''),(new/'models/trained'/('seed-'+str(seed)),'finetuned'),(old,'legacy')]
    for secondary in revised['seed_stability']['seeds']:
        if secondary!=seed:groups.append((new/'models/trained'/('seed-'+str(secondary)),'stability/seed-'+str(secondary)))
    return groups
