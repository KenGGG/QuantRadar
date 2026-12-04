import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'var/kronos/reproduction-v3'
r=json.loads((OUT/'published-result.json').read_text(encoding='utf-8'));assert r['audit']['passed']
v={x['id']:x for x in r['variants']}
def account(k,c=0):return next(a['summary'] for a in v[k]['accounts'] if a['summary']['cost_bps_each_side']==c)
def pct(x):return f"{x*100:.2f}%"
header="# Kronos 本地复现：随机身份修正后的当前结果\n\n2026-10-27，修正版已通过独立核算。发现旧任务名/批次派生seed改变同日期同参数预测，已改为规范单样本身份和共享缓存；没有重新训练或替换最佳权重。主seed预先固定20251011，5个seed全部报告。详细说明见 [KRONOS_CANONICAL_REPAIR.md](KRONOS_CANONICAL_REPAIR.md)。\n\n| 当前版本 | 零成本收益 | 每边5bp收益 | 零成本最大回撤 |\n|---|---:|---:|---:|\n"
for k in ['base','rolling-base','finetuned-fixed','finetuned-rolling','finetuned-w30','finetuned-w60','finetuned-w90','finetuned-w400','finetuned-rolling250']:
 header+=f"| {v[k]['label']} | {pct(account(k)['total_return'])} | {pct(account(k,5)['total_return'])} | {pct(account(k)['max_drawdown'])} |\n"
agg=next(a for a in r['seed_stability']['aggregates'] if a['variant']=='finetuned-rolling' and a['cost_bps']==0)
header+=f"\n微调滚动主结果{pct(account('finetuned-rolling')['total_return'])}，指数{pct(account('finetuned-rolling')['benchmark_return'])}；仍未精确复现原文33.9%/9%年化超额。5个seed滚动零成本收益中位数{pct(agg['median'])}，范围{pct(agg['minimum'])}—{pct(agg['maximum'])}，样本标准差{pct(agg['sample_std'])}。不挑最高收益seed，不将接近数字视为数值复现。\n\n"
header+='| 实验seed | 固定250日零成本 | 滚动48组零成本 | 固定250日5bp | 滚动48组5bp |\n|---|---:|---:|---:|---:|\n'
for s in r['seed_stability']['seeds']:
 def val(k,c):return next(x['total_return'] for x in r['seed_stability']['rows'] if x['seed']==s and x['variant']==k and x['cost_bps_each_side']==c)
 header+=f"| {s} | {pct(val('finetuned-fixed',0))} | {pct(val('finetuned-rolling',0))} | {pct(val('finetuned-fixed',5))} | {pct(val('finetuned-rolling',5))} |\n"
header+=f"\n独立重算{r['audit']['checked_monthly_candidates']}组月度候选、{r['audit']['reconciled_accounts']}个成本账户。原始与微调主seed分别184时点重新推理，分段/反序/换入口/恢复和未来价格扰动差0；全部6套运行的验证/应用配对信号翻转0。朴素第5日价格Spearman {r['naive_baseline']['metrics'][-1]['price_spearman']:.6f}，收益相关性无定义。211项后端测试、生产构建及正式7242真实浏览器检查通过。\n\n2025已经被检查，本次为缺陷修复重放及事后诊断，不是新未触碰样本。原价格Spearman选参、48组窗口网格、0.5%阈值及成交账本保持；额外窗口和250日月度T/p诊断不替代主协议。\n\n运行入口：`var/kronos/venv/Scripts/python.exe scripts/v2_kronos_reproduce_v3.py`，完成后用`.venv-v2/Scripts/python.exe scripts/v2_kronos_audit_v3.py`独立核验发布。访问 http://127.0.0.1:7242/?section=reproduction 。旧实验文件和权重未覆盖，页面及导出含旧协议归档。\n\n## 以下为旧随机协议归档材料\n\n以下原收益和“滚动亏损”分析仅对应旧输出；不是修正后的当前结论。旧4时点重复检查没有覆盖跨任务/分批，因此未发现本次缺陷。完整旧文也保存于`var/kronos/reproduction-v3/legacy-report.md`。\n\n---\n\n"
old=(OUT/'legacy-report.md').read_text(encoding='utf-8');(ROOT/'docs/KRONOS_REPRODUCTION.md').write_text(header+old,encoding='utf-8')
proof={k:r[k] for k in ['revision','audit','seed_stability','inference_repair','naive_baseline','period_diagnostics']}
proof['results']=[dict(id=x['id'],label=x['label'],accounts=[a['summary'] for a in x['accounts']],metrics=x['metrics']) for x in r['variants']]
(ROOT/'docs/KRONOS_CANONICAL_REPAIR.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')
report=ROOT/'docs/KRONOS_CANONICAL_REPAIR.md';report.write_text(report.read_text(encoding='utf-8')+'\n## 已核验结果\n\n'+header.split('## 以下为旧随机协议归档材料')[0],encoding='utf-8')
print('Current report and compact repair proof written')
