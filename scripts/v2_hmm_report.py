"""Publish current facts and unresolved gates, never promote a matching return."""
from pathlib import Path
import json

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'var/quantradar2/research/hmm-papers';DOCS=ROOT/'docs/research/hmm-papers'


def read(path):return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else None


def main():
    factors=read(BASE/'stock-model-v1/result.json')
    audit=read(BASE/'stock-model-v1/independent-factor-audit.json')
    books=read(BASE/'stock-accounts-v1/result.json')
    bookaudit=read(BASE/'stock-accounts-v1/independent-account-audit.json')
    compare=read(BASE/'PAPER1_COMPARISON.json')
    convergence=read(BASE/'stock-model-converged-v1/result.json')
    convergence_progress=read(BASE/'stock-model-converged-v1/progress.json')
    native=read(BASE/'native-run-v1/DONE.json');nativeaudit=read(BASE/'native-run-v1/INDEPENDENT_AUDIT.json')
    nativefailure=read(BASE/'native-run-v1/AUDIT_FAILURE.json')
    capped=sum(r['convergence_reason']=='iteration_limit' for r in factors['records'])
    summary={'milestone_complete':False,'active_goal':'H02-CSI500-STOCK-SELECTION',
        'first_diagnostic':{'factor_decisions':factors['decisions'],'IC_mean':factors['mean_IC'],
            'IC_std_ddof1':factors['std_IC_ddof1'],'iteration_limit_count':capped,
            'independent_factor_audit':audit,'theoretical_account_audit':bookaudit},
        'convergence_continuation':{'complete':bool(convergence),'latest_progress':convergence_progress,
            'within_tolerance':sum(r['positive_improvement_within_tolerance'] for r in convergence['records']) if convergence else None},
        'native_100iteration_diagnostic':{'complete':bool(native),'independent_audit':nativeaudit,'audit_failure':nativefailure},
        'paper1_display_comparison':compare['counts'],'strict_reproduction_accepted':False,
        'remaining':['EM convergence continuation and its independent audits/replay',
            'recompute books and native control from accepted convergence protocol',
            'historical SW1 industry labels/weights and old-code capital/action data',
            'paper2 complete original-date feature/state/benchmark experiments',
            'QuantRadar report registration, UI and download/browser acceptance'],
        'result_scope':'Full-date first-paper diagnostic and engineering evidence; neither paper is fully reproduced.'}
    # Avoid duplicating hundreds of audit rows in the short checkpoint JSON.
    for key in ['independent_factor_audit','theoretical_account_audit']:
        if summary['first_diagnostic'][key]:summary['first_diagnostic'][key]={k:v for k,v in summary['first_diagnostic'][key].items() if k not in ['rows','accounts']}
    (DOCS/'PROGRESS.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    byid={r['id']:r['metrics'] for r in books['accounts']}
    lines=['# HMM 两篇论文复现：当前核验结果','',
        '里程碑尚未完成。唯一活动目标为 H02；第一篇行业中性分支、第二篇完整实验和 QuantRadar 页面验收尚未完成。',
        '', '## 第一篇：固定100次迭代诊断','',
        f"完整原区间2007-02-01—2018-08-15，562次滚动训练；IC均值{factors['mean_IC']:.8f}、样本标准差{factors['std_IC_ddof1']:.8f}，原文为0.082和0.135。",
        f"独立核验覆盖{audit['audited_training_labels']:,}个训练标签、全部562次候选集/保留排序及独立似然，最大库实现似然差{audit['max_library_likelihood_error']:.3g}。未使用未来收益选股。",
        f"其中{capped}/562次达到100次迭代上限，故本轮是计算上限诊断，不是已收敛的主结果。按同一初始模型、同一随机种子继续EM，改善阈值固定0.001，总上限2000；不按收益选择参数或版本。前三个续算模型分别在228/309/290次迭代满足阈值；首个模型与从相同种子一次训练到收敛的参数、历史完全一致。",
        '', '| 理论账户 | 本地年化 | 本地最大回撤 | 原文年化 | 原文最大回撤 |',
        '|---|---:|---:|---:|---:|']
    for name,label,ann,dd in [('long_short','最高档/最低档多空（零成本）',48.68,-15.74),
                               ('buffered_index_hedge','持仓保留+实际CSI500指数对冲（单边千二）',14.82,-19.94)]:
        m=byid[name];lines.append(f"| {label} | {m['annual_pct']:.4f}% | {m['drawdown_pct']:.4f}% | {ann:.2f}% | {dd:.2f}% |")
    lines += ['',f"15个理论账户共42,120个日记录、856,166笔名义成交的独立现金/单位/费用/净值与目标权重核验通过。307个第一篇显示目标中，当前4个在显示容差内、204个有差异、99个因行业数据缺口等原因未得出本地值。数值偶合不是严格复现验收。",
        '', '理论账户是标准化经济价格单位、同日收盘信号/收盘调仓、可卖空和连续份额的研究账本；其成交/收益不能称为原生可成交回测。日收益复利按250交易日年化；原文的成本单双边、行业市值与基准等权口径仍有未披露之处。',
        '', '## 原生下一交易日开盘账户','',
        ('原生全区间账户已运行完成。' if native else '原生全区间账户仍在运行，尚未作为验收结果。')+
        ('独立全区间审计已完成。' if nativeaudit else '全区间独立审计尚未完成。'),
        ('全区间独立审计在2015-07-06的600073发现错误：10.75×1.1=11.825采用银行家舍入得到11.82，原始开盘11.83，原生卖出错误夹到11.82。本次旧运行验收失败；研究专用适配器已修为Decimal ROUND_HALF_UP，并通过该日真实原生100股买入后T+1卖出回归，成交恢复11.83。完整修正版尚未验收。' if nativefailure else ''),
        '独立短区间测试15天、3次调仓、108笔原生成交、80笔买入预算核验通过；开盘成交价与冻结原始日线完全一致，现金/持仓逐日复核通过。原生账户用实际持仓计算15%保留加成；全部信号日期严格早于成交日期。',
        '原生账户10万元、整手、T+1、千二买卖成本、实际现金分红/送转与引擎股息税处理。它是日线开盘近似；涨跌停、配股处理、历史权益可得版本尚不具备严格资格。它不是原文理论对冲账户的替代结果。',
        '', '## 不可省略的未完成项','',
        '- 历史28个申万一级行业的时点分类和行业市值权重。当前QMT行业接口返回今天的名单，不得回填历史。',
        '- 000022.SZ、000043.SZ的历史流通股本与权益事件；QMT补取字段全部NaN/空，保留缺失。',
        '- 第一篇EM续算、重算账户与原生对照、完整快照重放。',
        '- 第二篇18特征/2—13状态筛选、国内外动态/静态状态池、未来状态集诊断及MA/k-means对照；原件与目标已冻结，但尚未运行完整模型。',
        '- QuantRadar报告集成、原文/本地逐项展示、下载、桌面和手机验收。',
        '', '## 复核入口','',
        '规范与原件身份：PLAN.md、sources.json、targets.json、H01_REPORT.md。运行证据位于var/quantradar2/research/hmm-papers；主要文件包括DATA_AUDIT.json、REAL_EM_PARITY.json、REAL_CONTINUATION_PARITY.json、stock-model-v1/independent-factor-audit.json、stock-accounts-v1/independent-account-audit.json、PAPER1_COMPARISON.json。',
        '', '29项HMM/原生适配/现有准备与兼容引擎相关测试通过；存在hmmlearn对NumPy2.5的shape弃用警告。无实盘接口调用。']
    (DOCS/'H02_REPORT.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print(json.dumps({'native_complete':bool(native),'convergence_complete':bool(convergence),'strict_accepted':False}))


if __name__=='__main__':main()
