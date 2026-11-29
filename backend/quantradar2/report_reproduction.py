"""Report registry and evidence-backed method comparisons, without model execution."""
from .runtime import kronos_root
from .core.errors import NotFoundError
import json
import re
import hashlib
from pathlib import Path
from .kronos_research import research_view
from .kronos_training_view import extend_result


def read(path,default=None):
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else default


def registry(root,runtime_root=None):
    # Future reports use the same schema, through this optional local registry.
    paths=[root/'backend/quantradar2/report_catalog.json',(runtime_root or root/'var/quantradar2')/'report-reproduction/catalog.json']
    records={}
    for path in paths:
        rows=read(path,[])
        if not isinstance(rows,list):raise ValueError('Report catalog must be a list')
        for row in rows:
            if not isinstance(row,dict):raise ValueError('Report catalog records must be objects')
            if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,99}',row.get('id','')):raise ValueError('Invalid report ID')
            if not row.get('title'):raise ValueError('Report title required')
            steps=row.get('steps',[])
            if not isinstance(steps,list):raise ValueError('Report steps must be a list')
            seen=set()
            for step in steps:
                if not isinstance(step,dict) or not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,99}',step.get('id','')) or not step.get('title'):raise ValueError('Invalid report step')
                if step['id'] in seen:raise ValueError('Duplicate report step ID')
                seen.add(step['id'])
                if not isinstance(step.get('original'),list) or not all(isinstance(s,str) for s in step['original']):raise ValueError('Original report step must contain text items')
            records[row['id']]=row
    from .hmm_study import reports
    for row in reports(root,runtime_root):records[row['id']]=row
    return list(records.values())


PAPER_EVIDENCE = {
    'momentum-turning-points': {
        '研究过程报告': 'mtp/REPORT.md',
        '期刊数值差异 CSV': 'mtp/results/paper_differences.csv',
    },
    'breaking-bad-trends': {
        '研究过程报告': 'bbt/REPORT.md',
        '匹配月份的代理指标 CSV': 'bbt/results/matched-metrics.csv',
        '固定基准复算': 'baselines/README.md',
    },
}

CHINA_REPORT_IDS = frozenset({'boc-national-team', 'funding-timing',
    'ubs-national-team', 'technical-timing', 'etf-sector-flow'})
CHINA_EVIDENCE = {'复现进度与数据缺口': 'REPORT.md', '目标及退出条件': 'PLAN.md',
                  '原口径与数值目标': 'specs.json', '原件校验清单': 'sources.json'}
KRONOS_COMPARISON_ID = 'kronos-same-data-comparison'
KRONOS_COMPARISON_EVIDENCE = {'同数据收益与回撤对照': 'REPORT.md',
    '全部金额账户与审计': 'RESULT.json', '固定实验协议': 'protocol.json',
    '账户对照CSV': 'accounts.csv'}


def source_path(root, identity):
    from .hmm_study import PAPERS,source
    if identity in PAPERS:return source(root,identity)
    if identity not in CHINA_REPORT_IDS:
        raise NotFoundError(identity)
    rows = read(root / 'docs/research/china-etf-policy/sources.json', [])
    entry = next((r for r in rows if r['id'] == identity), None)
    if entry is None:
        raise NotFoundError(identity)
    path = Path(entry['source_path'])
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != entry['sha256']:
        raise ValueError('Original PDF is missing or changed')
    return path


def evidence_path(root, identity, key):
    if identity == KRONOS_COMPARISON_ID:
        files = list(KRONOS_COMPARISON_EVIDENCE.values())
        if not 0 <= key < len(files):
            raise NotFoundError(identity)
        return root / 'docs/research/china-etf-policy/kronos-same-data' / files[key]
    if identity in CHINA_REPORT_IDS:
        files = list(CHINA_EVIDENCE.values())
        if not 0 <= key < len(files):
            raise NotFoundError(identity)
        return root / 'docs/research/china-etf-policy' / files[key]
    files = [*PAPER_EVIDENCE.get(identity, {}).values(), 'AUDIT.md'] if identity in PAPER_EVIDENCE else []
    if not 0 <= key < len(files):
        raise NotFoundError(identity)
    return root / 'docs/research/qdii-timing/paper-reproduction' / files[key]


def result_for(root,report,runtime_root=None):
    if report.get('adapter') == 'paper':
        return {}
    base=(root/'var').resolve()
    kronos=kronos_root(runtime_root or base/'quantradar2')
    directory=(base/report.get('evidence_directory','report-reproduction/reports/'+report['id'])).resolve()
    if not directory.is_relative_to(base):raise ValueError('Report evidence must stay in workspace var')
    if report.get('adapter')=='kronos':
        relative = directory.relative_to(base/'kronos')
        directory = kronos/relative
    result=research_view(directory)
    if report.get('adapter')=='kronos':
        for filename,key in [('independent-audit.json','audit'),('hardware-benchmark.json','hardware_benchmark'),('002605-parser-repair.json','parser_repair')]:
            value=read(directory/filename)
            if value is not None:result[key]=value
        return extend_result(result,kronos)
    return result


def summary(report,result):
    study = report.get("study") if report.get("adapter") == "paper" else None
    variants=result.get('variants',[])
    primary=next((v for v in variants if v['id']==report.get('primary_variant')),None)
    account=next((a for a in (primary or {}).get('accounts',[]) if a['summary']['cost_bps_each_side']==0),None)
    actual=account['summary']['total_return'] if account else None
    reported=report.get('reported_return')
    complete=bool(result.get('full_pipeline_executed'))
    status='repair_in_progress' if result.get('status')=='repair_in_progress' else 'result_differs' if complete and reported is not None and actual is not None and abs(actual-reported)>1e-8 else 'executed' if complete else 'in_progress' if variants or (result.get('training') or {}).get('config') else 'not_run'
    return {k:report.get(k) for k in ['id','title','institution','published_date','scope','adapter','source_url','source_api','result_api','export_api','hmm_paper']}|dict(
        study=study, status='paper_review' if study else status,status_label=study['status_label'] if study else {'repair_in_progress':'已确认随机身份问题 · 修正重跑中','result_differs':'流程已完成 · 结果不一致','executed':'已执行 · 待核对原文结果','in_progress':'复现进行中','not_run':'待复现'}[status],
        reported_return=reported,actual_return=actual,difference_pp=(actual-reported)*100 if actual is not None and reported is not None else None,
        variant_count=len(variants),primary_label=(primary or {}).get('label'),audit_passed=bool((result.get('trained_audit') or {}).get('passed')))


def catalog(root,runtime_root=None):
    return dict(items=[summary(report,result_for(root,report,runtime_root)) for report in registry(root,runtime_root)])


def kronos_steps(root,report,result,runtime_root=None):
    kronos=kronos_root(runtime_root or root/'var/quantradar2')
    training=result.get('training',{});config=training.get('config') or {};evidence=training.get('evidence') or {};panel=training.get('panel') or {};coverage=panel.get('coverage',{})
    panel_audit=training.get('panel_audit') or {};audit=result.get('trained_audit') or {};selection=result.get('trained_rolling_selection',[])
    variants={v['id']:v for v in result.get('variants',[])}
    def account(key):return next((a['summary'] for a in variants.get(key,{}).get('accounts',[]) if a['summary']['cost_bps_each_side']==0),{})
    def pct(value):return f'{value*100:.2f}%' if value is not None else '暂无结果'
    def selected(name):
        choice=training.get(name+'-selection') or {}
        return f"验证选择第{choice['epoch']}轮，验证损失{choice['validation_loss']:.8f}" if choice else '尚无验证选模证据'
    epochs=evidence.get('epochs',[]);counts={name:len([e for e in epochs if e['component']==name]) for name in ['tokenizer','predictor']}
    observations=[c['observations'] for m in selection for c in m['grid']]
    error_symbols='、'.join(e['symbol'] for e in coverage.get('errors',[])) or '无已记录排除'
    actual=account('finetuned-rolling').get('total_return');reported=report.get('reported_return')
    periods=result.get('period_diagnostics') or read(kronos/'reproduction/finetuned/period-diagnostics.json',[])
    summer=next((p for p in periods if p['variant']=='finetuned-rolling' and p['cost_bps']==0 and p['start']=='2025-07-01'),None)
    summer_note=f"7—9月本地滚动版收益{pct(summer['strategy_return'])}，持仓日占比{pct(summer['exposure'])}；原文趋势适应改善结论需与这份分段结果核对。" if summer else '暂无7—9月分段账户证据。'
    states={
        'scope':('different',['已完成中证1000核心择时；未扩展六指数全部预测图表。','测试区间2025-01-01至2025-09-30。'],'范围比原报告完整实验更窄。','影响复现覆盖范围，不能据此解释收益差距。',{'period':(result.get('protocol') or {}).get('period')},True),
        'data':('different',[f"使用大QMT本地历史成员与原始行情：请求{coverage.get('requested_stocks','—')}只历史证券，构建{coverage.get('readable_stocks','—')}只。",'训练采用截至2022年曾入选成员历史并集；验证采用2023—2024成员并集，不是每个窗口末日都必须在指数内。',f'使用各分割期末固定前复权；停牌不补齐；明确排除：{error_symbols}。'],'来源为QMT而非Wind；成员并集、复权锚点、停牌及样本清理属于本地约定。','可能影响训练分布；尚未单独控制这些因素，不能断言它们造成收益差距。',{'coverage':coverage,'window_audit':panel_audit,'membership_checkpoints':panel.get('membership_checkpoints'),'adjustment':training.get('adjustment_parity')},bool(panel_audit.get('passed'))),
        'preprocessing':('assumption',['只用过去250条计算均值/标准差，随后裁剪到±5；256点用于移位训练。','OHLCV之外，amount明确合成为成交量×OHLC均价；没有对高级预测接口重复标准化。',f"实际训练精度{config.get('precision','—')}，推理FP32；异常OHLC/零量记录切断样本窗口。"],'成交额、训练精度及原始实现未披露；不能证明与作者数据预处理完全相同。','本地已验证过去输入不依赖未来目标；作者旧版归一化是否影响其结果仍未知。',{'configuration':config,'past_only_check':read(kronos/'finetune-v2/sampling-check.json')},bool(config)),
        'baseline':('assumption',['原始Base与Tokenizer已冻结精确权重和代码；400→5、T0.6、p0.9、10条采样。',f"原始固定版零成本收益{pct(account('base').get('total_return'))}，每版184个时点、920条预测。"],'报告未公布精确权重与种子；只能对齐公开方法，不能证明逐点预测相同。','已核对本地预测与账户；随机性和版本差异的收益影响未隔离。',{'environment':result.get('environment'),'metrics':variants.get('base',{}).get('metrics')},bool(result.get('audit',{}).get('passed'))),
        'tokenizer':('aligned',[f"实际完成{counts['tokenizer']}/10轮；每轮60000个样本、完整batch30、学习率0.0002。",selected('tokenizer')],'训练计划与报告主要参数一致；原文最佳轮次和微调权重未知。','验证通过证明本地训练/选模按计划执行，不证明收益结论相同。',{'epochs':[e for e in epochs if e['component']=='tokenizer'],'selected':training.get('tokenizer-selection'),'weights':training.get('tokenizer-complete')},counts['tokenizer']==10),
        'predictor':('assumption',[f"实际完成{counts['predictor']}/10轮；每轮60000个样本、完整batch30、学习率0.00001。",selected('predictor'),'使用固定6000个2023—2024验证样本；后期验证损失变差，未按2025回测收益更换检查点。'],'验证抽样数、种子、精度及最佳权重为本地冻结约定。','已观察到后期验证损失上升；这不能直接证明是哪项差异造成滚动策略的收益变化。',{'epochs':[e for e in epochs if e['component']=='predictor'],'selected':training.get('predictor-selection'),'weights':training.get('predictor-complete')},counts['predictor']==10),
        'fixed':('assumption',['微调固定版实际采用250→5、T0.6、p0.9、10条采样。',f"零成本收益{pct(account('finetuned-fixed').get('total_return'))}；原始固定版是400日输入。"],'原始/微调固定版本同时改变了权重与推理窗口；不能把收益差全部归因于微调。','需要同窗口的原始/微调对照才能隔离权重贡献；当前没有完成该归因。',{'configuration':{'lookback':250,'T':.6,'top_p':.9,'sample_count':10},'account':account('finetuned-fixed'),'metrics':variants.get('finetuned-fixed',{}).get('metrics')},bool(account('finetuned-fixed'))),
        'rolling':('assumption',[f'实际完成{len(selection)}个月×48组评分，选择第5日价格Spearman最高组合。',f"只用截止日已成熟的第5日目标；每组月度样本数{min(observations) if observations else '—'}—{max(observations) if observations else '—'}。",'固定历史微调权重，每月重选推理参数，不在2025年另行训练权重。'],'Spearman口径、月末切换及月度权重重训未完全披露；当前均为明确约定。','少量重叠样本选48组可能不稳定，但尚未以控制实验确认其因果贡献。',{'months':[dict(month=m['month'],cutoff=m['cutoff'],validation_max_target=m['validation_max_target'],winner=m['winner']) for m in selection],'audit':audit},audit.get('checked_monthly_candidates',0)>=432),
        'account':('assumption',['严格>0.5%信号，次日开盘入场，资金从实际开盘买价计收益，持仓中忽略新信号。','第五个持仓日收盘退出，展示零成本/每边5bp；期末持仓按收盘估值。','使用分数指数份额理论账户，尚非ETF或BulletTrade实际订单资金回测。'],'退出时点、成本、月末参数边界为本地约定；指数不可直接成交。','费用和成交时点会改变结果；已独立核对现金、份额、费用、五日持仓与净值，未做其他成交口径归因。',{'account':account('finetuned-rolling'),'audit':audit},bool(audit.get('exact_cost_and_cash_reconstruction'))),
        'outcome':('result_differs',[f"本地完整微调滚动版零成本收益{pct(actual)}，原文{pct(reported)}，相差{(actual-reported)*100:.2f}个百分点。" if actual is not None else '尚无完整微调滚动结果。',f"微调固定版{pct(account('finetuned-fixed').get('total_return'))}不替代报告滚动结果。",summer_note],'最终收益不一致是已确认事实；尚未找到可以单独证明的根因。','价格相关性高不代表收益方向有效；原文年化超额公式不详，不能混用区间超额。',{'reported_return':reported,'actual_return':actual,'metrics':variants.get('finetuned-rolling',{}).get('metrics'),'period_diagnostics':periods,'repeatability':read(kronos/'reproduction/finetuned/repeatability-check.json')},bool(audit.get('passed')))
    }
    repair=result.get('inference_repair') or {};old_pair=((repair.get('legacy') or {}).get('trained') or {})
    repaired=repair.get('status')=='audited';confirmed=old_pair.get('signal_flips',0)>0
    states['randomness']=('corrected' if repaired else 'issue_confirmed' if confirmed else 'pending',
        [f"旧协议同日期同参数配对{old_pair.get('pairs','—')}组，seed相同{old_pair.get('same_seed','—')}组，买入信号翻转{old_pair.get('signal_flips','—')}组。",
         '旧代码把任务名和批次首日计入seed；修正为模型/Tokenizer SHA、过去输入哈希、标的、日期、参数、采样数与实验seed决定单日期预测。',
         '修正后验证和应用共用内容寻址缓存；分段、重排和恢复不改变随机流；未来真实价格不进入预测身份。',
         '修正重跑与独立核验已完成。' if repaired else '正在使用原微调权重重跑；当前其他步骤的账户数值仍是旧协议归档结果。'],
        '已确认工程缺陷：相同实验身份的预测受到任务名/分批影响。该问题应修正；随机采样本身不是错误。',
        '已证实任务名/分批能改变预测和买入信号；不能承诺仅修正它就恢复33.9%，也不能把全部收益差距归给它。',repair,repaired)
    if repaired:
        control=account('finetuned-w400').get('total_return')
        states['fixed']=('aligned',states['fixed'][1]+[f"新增同400日对照：原始{pct(account('base').get('total_return'))}，微调{pct(control)}；30/60/90/250/400日诊断均单独保留。"],
            '已补同窗口对照；原固定版400/250的窗口混杂不能继续当作纯微调收益贡献。','同窗口排除窗口长度这一混杂；各seed、短窗口和固定250日月度T/p实验只作诊断，不替代原48组主协议。',{'primary_fixed':account('finetuned-fixed'),'same_window_400':account('finetuned-w400'),'seed_stability':result.get('seed_stability')},True)
    steps=[]
    for original in report.get('steps',[]):
        state,local,difference,impact,proof,verified=states[original['id']]
        if not verified and original['id'] in {'tokenizer','predictor','fixed','rolling','account','outcome'}:state='pending'
        if not result.get('variants') and not config:state='pending';local=['尚未执行，暂无本地证据。'];verified=False
        steps.append(original|dict(status=state,local=local,difference=difference,impact=impact,evidence=proof,verified=verified,cause_confirmed=original['id']=='randomness' and confirmed,return_cause_confirmed=False))
    return steps


def detail(root,identity,runtime_root=None):
    report=next((r for r in registry(root,runtime_root) if r['id']==identity),None)
    if report is None:raise NotFoundError(identity)
    result=result_for(root,report,runtime_root)
    steps=kronos_steps(root,report,result,runtime_root) if report.get('adapter')=='kronos' else [s|dict(status=s.get('status','pending'),local=s.get('local',['尚未执行，暂无本地证据。']),verified=s.get('verified',False),cause_confirmed=False) for s in report.get('steps',[])]
    links = (KRONOS_COMPARISON_EVIDENCE if identity == KRONOS_COMPARISON_ID else
             CHINA_EVIDENCE if identity in CHINA_REPORT_IDS else PAPER_EVIDENCE.get(identity))
    evidence_files = [
        dict(label=label, url=f'/api/v2/report-reproduction/reports/{identity}/evidence/{i}')
        for i, label in enumerate([*links] if identity in CHINA_REPORT_IDS or identity == KRONOS_COMPARISON_ID else [*links, '独立审查'])
        if evidence_path(root, identity, i).is_file()
    ] if links else []
    return summary(report,result)|dict(steps=steps,evidence_files=evidence_files,monthly_selection=result.get('trained_rolling_selection',[]),seed_stability=result.get('seed_stability'),naive_baseline=result.get('naive_baseline'),inference_repair=result.get('inference_repair'),repair_progress=result.get('repair_progress'),
        causality_note='已确认的方法差异和结果不一致，不等于已经证明误差来源。核算通过表示本地计算可核对，不表示复现了作者结论。',
        result_variants=[dict(id=v['id'],label=v['label'],accounts=[a['summary'] for a in v['accounts']],metrics=v.get('metrics',[])) for v in result.get('variants',[])])
