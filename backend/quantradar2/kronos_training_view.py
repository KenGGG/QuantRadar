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
    result['evaluation_progress']=document(base/'reproduction/finetuned/progress.json')
    result['full_pipeline_executed']=False
    if training['config']:
        result['status']='finetuning'
    trained=document(base/'reproduction/finetuned/result.json')
    if trained:
        result['status']=trained['status']
        result['variants']=sorted(trained['variants'],key=lambda row:row['id']!='finetuned-rolling')+result.get('variants',[])
        result['trained_rolling_selection']=trained.get('rolling_selection',[])
        result['trained_environment']=trained.get('environment')
        result['trained_protocol']=trained.get('protocol')
        result['full_pipeline_executed']=trained.get('full_pipeline_executed',False)
        result['trained_audit']=document(base/'reproduction/finetuned/independent-audit.json')
        result['finetune']=trained.get('finetune')
        result['protocol']=trained.get('protocol',result.get('protocol'))
    from .kronos_revision import apply_revision
    result=apply_revision(result,base)
    if training['config']:
        result['baseline_replication_status']=result.get('replication_status')
        result['replication_status']=dict(full_pipeline_executed=result['full_pipeline_executed'],
            reported_return=.339,reported_annual_excess=.09,
            reason='随机身份缺陷已确认，旧结果保留；修正重跑中。' if result.get('status')=='repair_in_progress' else '完整流程已执行；请按主协议结果核对原文，不以其他配置替代。' if result.get('revision')=='canonical-v3' else '完整微调、验证选模和滚动回测已执行；原文收益数值未复现。' if result['full_pipeline_executed'] else '历史面板已准备，正式微调与评估进行中。',
            comparison_caution='固定参数微调版与月度选参版分开报告；保留数据口径和未披露参数假设，不按测试收益重选模型。')
    return result
