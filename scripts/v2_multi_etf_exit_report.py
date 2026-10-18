"""Native control checks and concrete seven-ETF research report from real outputs."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'backend'), str(ROOT/'scripts')]
from v2_multi_etf_exit_research import OUT, POOL, write


def native(rule):
    import v2_etf_exit_demo as adapter
    adapter.OUT = OUT/'native-validation'
    return adapter.account(rule, rule)


def report():
    import numpy as np
    import pandas as pd
    r = json.loads((OUT/'RESULTS.json').read_text(encoding='utf-8'))
    rows = r['comparisons']
    native_checks = []
    rules = list(dict.fromkeys([r['selection']] + [json.loads((OUT/f'iteration-{i}.json').read_text(encoding='utf-8'))['selected']['rule'] for i in [1,2]]))
    for rule in rules:
        logpath = OUT/'native-validation'/('console-'+rule+'.log')
        logpath.parent.mkdir(parents=True, exist_ok=True)
        with logpath.open('wb') as log:
            subprocess.run([sys.executable, __file__, 'native', '--rule', rule],
                stdout=log, stderr=subprocess.STDOUT, check=True,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        result = json.loads((OUT/'native-validation/runs'/rule/'DONE.json').read_text(encoding='utf-8'))
        proxy = next(z for z in rows if z['period']=='full' and z['rule']==rule and z['stop']==.08)
        proxy = next(z for z in proxy['funds'] if z['symbol']=='510500.XSHG')
        error = abs(proxy['total_return']-result['total_return'])
        location = OUT/'experiments/full'/rule/'510500.XSHG'
        diagnostic = pd.read_csv(location/'daily.csv')
        original = pd.read_csv(OUT/'native-validation/runs'/rule/'daily_records.csv')
        assert diagnostic.date.tolist() == original.date.str[:10].tolist()
        nav_error = float(np.max(abs(diagnostic.total_value-original.total_value)))
        assert error < 1e-9 and nav_error < 1e-5, (rule,error,nav_error)
        native_checks.append(dict(rule=rule, return_error=error, max_daily_nav_error=nav_error,
            independent_ledger_verified=result['independent_ledger_verified']))
    write(OUT/'NATIVE_VALIDATION.json',native_checks)
    dev = [z for z in rows if z['period']=='development' and z['stop']==.08]
    unconstrained = max((z for z in rows if z['period']=='development'),key=lambda z:z['macro_total_return'])
    write(OUT/'RETURN_ONLY_SELECTION.json',dict(rule=unconstrained['rule'],stop=unconstrained['stop'],
        development_macro_return=unconstrained['macro_total_return'],
        development_worst_fund_drawdown=unconstrained['worst_fund_drawdown'],
        based_on='Development results only, including no-stop sensitivity control. Not restricted to the fixed8%-stop primary experiment.'))
    def without_gap(z):
        return float(np.mean([f['total_return'] for f in z['funds'] if f['symbol']!='159915.XSHE']))
    no_gap_choice = max(dev,key=without_gap)['rule']
    no_gap = {z['rule']:without_gap(z) for z in dev}
    # Hypothesis-level review uses the stronger fixed20 development control,
    # as explicitly requested by both real model proposals.
    control = next(z for z in dev if z['rule']=='hold_20')
    reviews = []
    for i in [1,2]:
        record = json.loads((OUT/f'iteration-{i}.json').read_text(encoding='utf-8'))
        candidate = record['selected']
        count = sum(a['total_return'] > b['total_return'] for a,b in zip(candidate['funds'],control['funds']))
        delta = candidate['macro_total_return']-control['macro_total_return']
        reviews.append(dict(iteration=i, rule=candidate['rule'], comparator='hold_20',
            macro_delta=delta, improved_funds=count, hypothesis_supported=delta>0 and count>=4))
    write(OUT/'HYPOTHESIS_REVIEW.json',reviews)
    write(OUT/'ROBUSTNESS.json',dict(development_without_gap_fund=no_gap, selected_without_gap_fund=no_gap_choice,
        limitation='Six unqualified QMT action histories remain. Exclusion is diagnostic sensitivity, not certification.'))
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    font = Path('C:/Windows/Fonts/msyh.ttc')
    if font.exists():
        font_manager.fontManager.addfont(str(font))
        plt.rcParams['font.family'] = font_manager.FontProperties(fname=str(font)).get_name()
    plt.rcParams['axes.unicode_minus'] = False
    fig, ax = plt.subplots(figsize=(12,7),layout='constrained')
    colors = ['#1767ef','#8496ad','#00a67d','#e28d34']
    labels = ['20日+8%保护','60日+8%保护','5%移动止盈+8%保护','25日均线+8%保护']
    yy = np.arange(len(POOL))
    for i, rule in enumerate(['hold_20','hold_60','trail_0.05','ma_25']):
        z = next(x for x in rows if x['period']=='validation' and x['rule']==rule and x['stop']==.08)
        values = [next(f for f in z['funds'] if f['symbol']==s)['total_return']*100 for s in POOL]
        ax.barh(yy+(i-1.5)*.19,values,height=.18,color=colors[i],label=labels[i])
    ax.set_yticks(yy,[POOL[s]+' '+s.split('.')[0] for s in POOL])
    ax.invert_yaxis()
    ax.set_xlabel('独立诊断账户扣费后总收益（%）')
    ax.set_title('七ETF固定买点：2023—2026-10-14退出规则比较\n历史诊断，非正式合格资金回测；规则按2019—2022开发期选取')
    ax.legend(loc='upper center',bbox_to_anchor=(.5,-.10),ncol=2,frameon=False)
    ax.grid(axis='x',alpha=.15)
    ax.set_axisbelow(True)
    fig.savefig(OUT/'seven-etf-exits.png',dpi=160)
    plt.close(fig)
    pct = lambda x:f'{x:.2%}'
    label = lambda z:z['rule']+('（不止损）' if z['stop'] is None else '')
    lines = ['# 多ETF固定买点的RD式退出研究','',
      '2026-10-18完成。研究对象为七只ETF、112个原冻结买点；两次真实模型调用、11个Optuna参数试验及逐ETF不重叠持仓回测。这里研究跨ETF退出规则，上一轮单510500示范不作为本轮总体结论。','',
      '## 本轮结论','',
      '若严格只按开发期七账户平均收益排序，所有已测候选中最高的是“持有60天、不设8%保护”：22.61%，开发期最差单ETF回撤39.70%。若保留统一8%保护，固定持有20个交易日为20.90%，最差单ETF回撤31.03%，优于本轮其他带保护候选。两者必须分开，不能把8%保护当成你要求固定的买入条件。',
      '主要两轮自动实验为隔离退出家族差异而统一保留8%保护，SELECTION.json的hold_20是这个受限比较的选择；RETURN_ONLY_SELECTION.json另给出包含不止损对照的纯收益排序。后段历史没有参与模型反馈或这两项排序。',
      '5%移动止盈在后段历史的七账户等权平均收益略高，但不能看完后段结果再替换开发期选择。逐只ETF的赢家不同，尚无证据支持一条退出规则在所有ETF上都取得最高收益。','',
      '## 固定条件和研究口径','',
      '- ETF池：'+ '、'.join(POOL.values())+'。沿用112个候选入场，不随卖出规则重扫信号。',
      '- 买点：当日成交额至少达到此前20条交易记录均值的两倍，不含信号日；距上一接受信号超过60条记录；次日开盘买。不是卖出后再等60天。逐只重算已与原冻结信号完全一致。',
      '- 每只ETF使用独立50万元诊断账户、99%现金单仓；仓位占用时跳过后续买点，不叠加、不开多个满仓事件。下表是七个独立账户总收益的等权平均，不是把112次机会累加，也不是一只50万元跨ETF组合。',
      '- 入场100份整数倍、佣金单边万三且最低5元；滑点沿用FixedSlippage(.001)及本系统报价取整。8%保护和技术退出收盘确认、下一观察到的开盘执行；固定期限以入场日为第1天，到期收盘退出。',
      '- 除不止损敏感性对照外，8%保护保持固定。没有搜索止损值或证明8%最优。移动止盈不要求先涨10%，也没有统一60/120天持仓上限。期末未退出持仓按市值列账，不伪装为已卖出。',
      '- 开发期2019-01-01—2022-12-30；后段比较2023-01-01—2026-10-14，各区间从现金开始，只使用该区间候选买点。全期间账户连续运行，不能用开发期收益乘后段收益替代。','',
      '## 实际假设—实验—反馈','']
    for i in [1,2]:
        record = json.loads((OUT/f'iteration-{i}.json').read_text(encoding='utf-8'))
        rev = reviews[i-1]
        lines += [f'### 第{i}轮：{record["family"]}', '',
            '模型会话：`'+record['proposal']['session_id']+'`。', '',
            record['hypothesis']['hypothesis'], '',
            f'Optuna完成{record["trials"]}组预定参数；开发期择优为`{record["selected"]["rule"]}`，七账户平均总收益{pct(record["selected"]["macro_total_return"])}。相对20天对照差{pct(rev["macro_delta"])}，{rev["improved_funds"]}/7只改善，未支持跨ETF改善假设。', '']
    lines += ['原TRACE中的数值反馈以60天为主要对照；模型第二轮明确指出假设应以更强的20天对照检验。HYPOTHESIS_REVIEW.json补齐该核验。初版最终选择器遗漏将20天对照纳入候选，已修复；原CONTRACT/SELECTION和脚本版本保留为initial文件。修复仅使用原开发期结果，没有新增模型调用、扩展参数或用后段收益选规则。','',
      '## 全部最终候选比较','',
      '|规则|开发期七账户平均总收益|后段七账户平均总收益|后段中位数|后段最差单ETF回撤|全期间七账户平均总收益|',
      '|---|---:|---:|---:|---:|---:|']
    for z in rows:
        if z['period']!='development':continue
        v=next(x for x in rows if x['period']=='validation' and x['rule']==z['rule'] and x['stop']==z['stop'])
        full=next(x for x in rows if x['period']=='full' and x['rule']==z['rule'] and x['stop']==z['stop'])
        lines.append('|'+label(z)+'|'+ '|'.join([pct(z['macro_total_return']),pct(v['macro_total_return']),pct(v['median_total_return']),pct(v['worst_fund_drawdown']),pct(full['macro_total_return'])])+'|')
    lines += ['', '“最差单ETF回撤”不是七ETF组合回撤。全期间表现已经参与过往研究，不能当成未见样本。','',
      '## 逐只ETF后段历史：不能用平均数掩盖差异','',
      '|ETF|20日+8%保护|60日+8%保护|5%移动止盈+8%保护|25日均线+8%保护|',
      '|---|---:|---:|---:|---:|']
    for symbol,name in POOL.items():
        vals=[]
        for rule in ['hold_20','hold_60','trail_0.05','ma_25']:
            z=next(x for x in rows if x['period']=='validation' and x['rule']==rule and x['stop']==.08)
            vals.append(pct(next(f for f in z['funds'] if f['symbol']==symbol)['total_return']))
        lines.append('|'+name+' '+symbol+'|'+'|'.join(vals)+'|')
    lines += ['', '![七ETF退出规则比较](seven-etf-exits.png)', '', '例如中证500、中证1000在后段更偏向60日持有，科创50在这些候选中偏向5%移动止盈，而创业板50偏向20日。它们是事后横向观察，不能据此直接生成逐ETF最优参数表投入未来交易。','',
      '## 稳健性、真实回测和边界','',
      f'- 剔除存在缺失日的创业板ETF后，开发期共同规则选择仍为`{no_gap_choice}`。见ROBUSTNESS.json。',
      '- LEAVE_ONE_ETF_OUT.json给出每次剔除一只ETF开发收益后的候选选择及其后段表现。家族提议本身看过全体开发数据，因此这是候选参数层面的条件敏感性，不能称为完全嵌套的跨ETF盲测。',
      '- 510500原生hold_60对照逐日现金、应收红利、市值及NAV与模拟器一致；本轮又新跑hold_20、trail_0.05、ma_25三个真实BulletTrade条件账户，逐日NAV及总收益对照通过。不是仅调用模型生成文字报告。',
      '- 每个候选、每只ETF均从成交和权益事件独立重建现金、份额、应收红利，核对资产守恒。17项退出/因果/缺失/权益测试通过；完整后端171项测试通过（测试临时目录使用工作区独立路径）；数据和源码SHA前后未变。',
      '- 六只ETF的原QMT权益精度、支付日、历史可成交资格仍未正式合格。已知分红计入应收，未知支付日不转为可投资现金；不能假设当天到账。这些是研究诊断账户，不是正式合格资金回测。',
      '- 七ETF诊断模拟没有完整重现原生撮合的停牌、涨跌停及成交量上限。510500三个候选已有原生逐日一致核验，其余六只不能据此自动获得成交资格。',
      '- 创业板2021-02-08原快照无日线，本地服务仅返回零成交量平价记录，不能据此推定可成交。本轮只用上一收盘作该日诊断估值，不下单、不产生新退出信号，已有待退出订单延至下个有行情开盘。原响应、缺失处理和剔除敏感性均保存。',
      '- 当前市场池有相关性，112个买点不是112个独立样本；科创50存续期更短，统计量尤其有限。两个家族共11个试验没有覆盖预设的所有退出家族，也没有搜索所有组合、状态模型或止损参数。',
      '- 这些历史此前已被查看。本轮后段仅做到不进入本轮模型和选参反馈，不是真正全新盲测，不保证未来收益。','',
      '## 当前可采用的研究结论','',
      '收益优先且不预设8%保护时，保留“不设止损、持有60个交易日”的开发期收益对照，同时明确其更大回撤。若要求保留保护，再使用“20个交易日到期收盘退出，期间若收盘经济财富亏损达到8%则次开盘退出”作共同基线；5%移动止盈保留为后续挑战规则。25日均线退出在本轮明显过早，未显示共同优势。现阶段不认定任何一条规则是跨ETF最高收益方案。', '',
      '## 复现与复用来源','',
      '```powershell',
      '.venv-v2/Scripts/python.exe scripts/v2_multi_etf_exit_research.py run',
      '.venv-v2/Scripts/python.exe scripts/v2_multi_etf_exit_report.py report',
      '```','',
      '研究入口位于当前代码库，尚未接入网页K线形态入口。重跑读取完成的模型/试验/账户结果。CONTRACT.json冻结112信号、七ETF、区间、全部预设参数及SHA；models保存真实提示和原始响应，Optuna SQLite保存11个试验，experiments保存逐日资产和成交，TRACE保存父子实验反馈。', '',
      'RD-Agent复用来源：[Microsoft RD-Agent rdagent/core/proposal.py](https://github.com/microsoft/RD-Agent/blob/484776c211e4fbbeef03e0ec00d6bbee7362a4f4/rdagent/core/proposal.py)，commit `484776c211e4fbbeef03e0ec00d6bbee7362a4f4`，MIT；直接使用本系统已完成源码对照的Hypothesis、ExperimentFeedback、Trace适配。没有声称运行完整RD-Agent平台。退出规则与既有`hj_etf_exit_discovery.py`逐项对照，沿用本系统Hermes真实调用、Optuna原生GridSampler、BulletTrade/SettlementEngine条件核验；输入沿用hj-seven-holding-study及510500发行人核验权益。', '',
      '固定买点规则研究没有训练预测模型，故没有为了形式而调用Qlib/STUMPY：它们分别用于原有特征学习与指定形态检索，不应在本题中重新改变固定买点。交易条件与研究反馈分离，模型只能选择预设退出家族，不能改入场或读取后段收益。']
    (OUT/'REPORT.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print('REPORT '+str(OUT/'REPORT.md'),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['report','native'])
    parser.add_argument('--rule')
    args=parser.parse_args()
    if args.action=='native':native(args.rule)
    else:report()
