"""Read persisted training evidence without loading CUDA or initiating jobs."""
import json


def document(path):
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else None


def extend_result(result,base):
    training={name:document(base/'finetune-v2'/(name+'.json')) for name in ['config','progress','evidence','tokenizer-selection','predictor-selection','tokenizer-complete','predictor-complete']}
    panel=document(base/'panel/qualified-v1/manifest.json')
    if panel:
        training['panel']={k:v for k,v in panel.items() if k!='series'}
    training['adjustment_parity']=document(base/'dividend-snapshots/adjustment-parity.json')
    training['panel_audit']=document(base/'panel/qualified-v1/audit.json')
    result['training']=training
    result['full_pipeline_executed']=False
    if training['config']:
        result['status']='finetuning'
    trained=document(base/'reproduction/finetuned/result.json')
    if trained:
        result['status']=trained['status']
        result['variants']=trained['variants']+result.get('variants',[])
        result['trained_rolling_selection']=trained.get('rolling_selection',[])
        result['trained_environment']=trained.get('environment')
        result['trained_protocol']=trained.get('protocol')
        result['full_pipeline_executed']=trained.get('full_pipeline_executed',False)
        result['trained_audit']=document(base/'reproduction/finetuned/independent-audit.json')
        result['finetune']=trained.get('finetune')
        result['protocol']=trained.get('protocol',result.get('protocol'))
    return result
