"""Render all HJ02 evidence and failed hypotheses into a single local report."""
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'docs/research/hj-etf-02'


def build():
    import pandas as pd
    table=pd.read_csv(OUT/'summary.csv').set_index('case')
    trips=pd.read_csv(OUT/'round_trips.csv')
    dist=pd.read_csv(OUT/'state_and_profit_distributions.csv')
    periods=pd.read_csv(OUT/'annual_stages.csv')
    gate=json.loads((OUT/'GATE.json').read_text(encoding='utf-8'))
    pct=lambda v:f'{v*100:.2f}%'
    labels={'A':'固定20日','B':'-8%保护/20日','C':'+10%止盈/-8%保护/60日','D':'+10%激活/8%移动保护/60日','E':'同D/120日'}
    main=['| 版本 | 年化 | 最大收盘回撤 | Calmar | 期末资产 | 买/卖次数 | 持仓交易日 | 最差单笔净收益 |',
          '|---|---:|---:|---:|---:|---:|---:|---:|']
    for v in 'ABCDE':
        r=table.loc[v];main.append(f'| {v} {labels[v]} | {pct(r.annual_return)} | {pct(r.max_drawdown)} | {r.calmar:.3f} | {r.end_value:,.2f} | {int(r.buy_fills)}/{int(r.sell_fills)} | {pct(r.holding_fraction)} | {pct(r.worst_trade_return)} |')
    sensitivity=['| 固定实验 | 年化 | 最大收盘回撤 | Calmar |', '|---|---:|---:|---:|']
    for key,r in table.iterrows():
        if key in list('ABCDE'):continue
        sensitivity.append(f'| {key} | {pct(r.annual_return)} | {pct(r.max_drawdown)} | {r.calmar:.3f} |')
    retention=['| 版本 | 平均利润回吐（百分点） | 加权盈利保护率 |','|---|---:|---:|']
    for v in 'ABCDE':
        r=table.loc[v];retention.append(f'| {v} | {r.mean_giveback_pp*100:.2f} | {pct(r.weighted_profit_retention)} |')
    threshold_table=['| 曾有收盘浮盈 | A 样本/平均最终净收益 | D 样本/平均最终净收益 |', '|---|---:|---:|']
    for threshold in [.05,.10,.20]:
        cells=[]
        for key in ['A','D']:
            r=dist[(dist['case']==key)&(dist['group']=='peak_close_wealth_return>='+str(threshold))].iloc[0]
            cells.append(f'{int(r.n)} / {pct(r.mean_exit)}')
        threshold_table.append(f'| ≥{pct(threshold)} | {cells[0]} | {cells[1]} |')
    state_names={'acute_drop':'急跌','slow_decline':'阴跌','uptrend':'上涨','other':'其他/中性'}
    state_table=['| 状态 | A样本/平均净收益 | D样本/平均净收益 |','|---|---:|---:|']
    for name,label in state_names.items():
        cells=[]
        for key in ['A','D']:
            r=dist[(dist['case']==key)&(dist['group']=='state:'+name)].iloc[0]
            cells.append(f'{int(r.n)} / {pct(r.mean_exit)}')
        state_table.append(f'| {label} | {cells[0]} | {cells[1]} |')
    stages=['| 年份 | A阶段收益 | D阶段收益 |','|---|---:|---:|']
    for year in sorted(periods.year.unique()):
        a=periods[(periods['case']=='A')&(periods.year==year)].iloc[0]
        d=periods[(periods['case']=='D')&(periods.year==year)].iloc[0]
        stages.append(f'| {year} | {pct(a.period_return)} | {pct(d.period_return)} |')
    pair=trips[trips['case']=='A'].merge(trips[trips['case']=='D'],on='entry_date',suffixes=('_A','_D'))
    pair['D_minus_A']=pair.net_return_D-pair.net_return_A
    pair.to_csv(OUT/'A_D_paired_trades.csv',index=False)
    examples=['| 入场日 | A退出日/净收益 | D退出日/净收益 | D相对A |','|---|---|---|---:|']
    for _,r in pd.concat([pair.nsmallest(3,'D_minus_A'),pair.nlargest(3,'D_minus_A')]).drop_duplicates('entry_date').iterrows():
        examples.append(f'| {r.entry_date} | {r.exit_date_A} / {pct(r.net_return_A)} | {r.exit_date_D} / {pct(r.net_return_D)} | {r.D_minus_A*100:+.2f}个百分点 |')
    a=table.loc['A'];d=table.loc['D'];e=table.loc['E']
    text=f'''# QuantRadar2 · HJ-ETF-02：动态盈利保护是否胜过固定20日

研究日期：2026-10-16（Asia/Shanghai）。研究对象510500；历史区间2019-01-02至2026-10-14、1885交易日，初始资金50万元。HJ-ETF-01全部冻结研究包保留。

**本轮结论：不替换原来的固定20日退出。D移动止盈提高了历史年化，但回撤明显恶化、Calmar下降，没有通过预先固定的收益—风险条件。没有因此扩展为多ETF择优或实盘策略。**

## 1. 这次到底验证了什么

同一组510500放量信号，只改变退出。入场仍为成交额达到此前20日均额2倍、分母不含当日，60根记录冷却，次日开盘买入。冻结19个候选入场日，最多一只ETF、最多使用可用现金99%，不得重复满仓。

A固定持有20日；B买入财富下跌8%保护、最长20日；C盈利10%止盈、亏损8%保护、最长60日；D收盘盈利10%后激活移动保护，采用此前已确认最高收盘财富回撤8%、最长60日；E与D相同但最长120日。

为统一可执行时序，**所有价格保护/止盈均收盘确认、下一交易日开盘下单；不是盘中触线即保证成交**。固定期限在事前已知，按第20/60/120日收盘集合竞价模型退出。入场日为第1日。D/E今天形成的新高和新激活，只在下一交易日可用，不能抬高今天已经执行过的保护线。没有使用170事件的未来高点参与决策。

每笔订单沿用现有原价撮合、报价单位、T+1、现金约束和成交量上限1%。费用仍为双边各0.03%、每笔最低5元、基金印花税0，现有FixedSlippage(0.001)元接口；这些是固定模型假设，不是经纪商实测报价。价格保护不能保证将净亏损限制在8%，跳空、次日成交和费用均可令亏损超过8%。

## 2. 主组合结果

{chr(10).join(main)}

D年化比A增加{(d.annual_return-a.annual_return)*100:.2f}个百分点，但最大收盘回撤增加{(abs(d.max_drawdown)-abs(a.max_drawdown))*100:.2f}个百分点，Calmar由{a.calmar:.3f}降至{d.calmar:.3f}，持仓交易日由{pct(a.holding_fraction)}增加至{pct(d.holding_fraction)}。收益增加伴随更多市场暴露，不能单独称为退出技巧的独立alpha。

设计在成功结果前写入：D年化高于A，且最大收盘回撤恶化不超过2个百分点。D未通过。这一2个百分点是本次事先选定的研究判据，不是统计显著性标准。即便不用这条具体容忍值，5.84个百分点的回撤增加与Calmar下降也必须同时披露。

E实际15轮交易，19个候选日中4次因已有持仓或未能新开仓而未进入。A—D均19轮，D与A可逐次配对。不能声称E也完整买入19次，更不能给50万元重复分配资金。`skipped_signals.csv`逐条列出遗漏；所有主版本截至样本末均已平仓，没有假设期末强制清仓来美化结果。

![组合收益曲线](equity.png)

![每日收盘回撤](drawdown.png)

年化按250交易日复利，最大回撤含初始50万元及每日收盘净资产。持仓占比为入场至离场日含首尾的日期并集；非盘中逐分钟资金暴露。完整资金、成交、持仓与权益事件在各运行目录，统计不是事件最高价串联。

## 3. 盈利有没有保留下来

{chr(10).join(retention)}

“最高浮盈”仅用于交易结束后的诊断。统一用原价持仓市值加本轮已赚取现金分红，并按精确拆分份额处理；按实际买入总额归一化，不把除息跌价直接当亏损。最高收盘浮盈统计持有期间收盘及实际退出价，退出发生在开盘时绝不读取其后全天高低收盘。另保存盘中最高浮盈诊断列，入场日浮盈并不表示T+1当天可以兑现。

利润回吐=该轮最高收盘浮盈−最终净收益（百分点）；盈利保护率=最终净收益/最高浮盈，亏损时允许为负，不强行截为0。汇总保护率以入场资金加权：正浮盈交易净盈亏之和/对应最大浮盈金额之和。零浮盈分母不算比例。D持有窗口更长，最高浮盈分母也会改变，因此这些保护率不是固定相同未来窗口的因果比较。

{chr(10).join(threshold_table)}

以上“曾浮盈达到门槛”的交易是事后条件分组，A、D的样本成员和持有期可能不同；不能用这张表反推新的最佳门槛。`state_and_profit_distributions.csv`另含每组中位数、最差值、胜率，以及盘中浮盈5%/10%/20%的同类诊断。

下面同时展示D相对A最差与最好的三个已配对事件，不能只展示成功案例：

{chr(10).join(examples)}

完整逐轮入口、出口、净盈亏、最高浮盈和保留程度见`round_trips.csv`及`A_D_paired_trades.csv`。

## 4. 参数、成本与延迟敏感性

{chr(10).join(sensitivity)}

参数敏感性事先固定为D激活8%/12%、回撤6%/10%，每次只改一个参数；最长60/120日已由D/E覆盖。不从较好结果中重选阈值。A/D成本同时2倍、3倍；B/D的保护退出另测试比基础版本再晚一个交易日开盘执行。延迟有时因后续反弹而提高收益，不能假称它必然更差或是严格数学下界。

延迟敏感性初始生成器把B_delay1期限误设成60日，与B的20日不符。已保留原错误设计和运行于`failed/B_delay1-incorrect-cap60`，在`EXECUTION_CORRECTIONS.json`明确修正为20日并重跑；主A—E没有因此改变。新增测试锁定“延迟只改时间、不改持有期限”。该错误版本不进入上表。

主模型统一采用收盘确认后的开盘成交，避开日线无法判定盘中先高后低的问题。它没有证明盘中止损限价一定成交；需要分钟/盘口数据才能研究盘中触线成交，本轮不补造该证据。

## 5. 市场状态：只分组，不拟合另一套参数

`STATE_SPEC.json`在状态统计前固定：按信号日已知的权益统一口径价格指数，先将过去5日≤-5%归急跌；其余过去20日≤-5%归阴跌；其余过去20日为正且高于20日均线归上涨；剩余保留“其他”，不硬塞进三类。波动率采用过去20日日收益样本标准差×sqrt(250)，只诊断不优化。没有根据后续收益改标签。

{chr(10).join(state_table)}

D在急跌组的平均收益高于A，在阴跌和上涨组低于A；阴跌组只有2次。不能据此直接为每个状态选择不同退出。该划分尚未经过区块重采样、市场状态回归或多重检验，不宣称差异稳定或显著。

按全部历年报告阶段表现，跨年持仓继续承接，没有每年重置账户或另挑有利起点：

{chr(10).join(stages)}

2026年仅到10月14日。逐版本年度收益、年内回撤及天数见`annual_stages.csv`；这些都是已查看的开发样本，不标成独立样本外。

## 6. P0数据修正、快照与仍未通过的资格

数据release：`{gate['data_release_id']}`，完整SHA256为`{gate['data_sha256']}`。价格仍取HJ-ETF-01阶段二保存的官方接口快照；原输入不改，只在新prepared副本中加入已核实权益事实。所有回测无网络回退、不调用QMT历史接口，不触发其隐式缓存刷新。

510500拆分按基金管理人公告的1.14539与每个账户向上取整。研究专用SettlementEngine子类把该账户实际比例交给原生账本处理，不改BulletTrade核心文件、应用prepared.py或QMT安装。[基金拆分结果公告](https://pdf.dfcfw.com/pdf/H2_AN202208291577764682_1.pdf)

四次分红事实逐项固定：

| 除息日 | 每份现金红利 | 公告发放日 | 来源 |
|---|---:|---|---|
| 2024-05-17 | 0.087元 | 2024-05-22 | [基金公告](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2024-05-10/510500_20240510_LM77.pdf) |
| 2025-01-16 | 0.091元 | 2025-01-21 | [基金公告](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2025-01-09/510500_20250109_GIJW.pdf) |
| 2026-01-16 | 0.062元 | 2026-01-21 | [基金公告](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-01-09/510500_20260109_5K7U.pdf) |
| 2026-07-15 | 0.149元 | 2026-07-20 | [基金管理人公告转载全文](https://vip.stock.finance.sina.com.cn/fund/go.php/vAkFundInfo_JJGKXX/q/5355354.phtml) |

除息日新增应收红利，计入NAV但不进入可用现金；即使卖出ETF，应收仍保留，到公告发放日转成现金，不得重复计收益。当前研究专用Portfolio子类提供应收项，原生现金/成交/费用逻辑继续使用。已有四条QMT现金事件均经公告核对，不推断尚未发现的事件绝对不存在。

需要保留的限制：公开公告只给发放日期，未给用户经纪商实际到账分钟；模型按该日开盘前可用处理，不能把09:00认定为已核实到账时刻。日线撮合、历史估计涨跌停、静态基金身份、集合竞价和真实冲击仍有资格限制。精确事件修正提高了模型可靠性，不代表全部严格可交易门禁通过。见`GATE.json`。

## 7. 资产池与资金流：没有跳过前置条件

十ETF归七方向，沪深300四只归一个方向。`POOL_GATE.json`保留单仓、同方向去重、放量强度择优与20日趋势择优的候选规则。由于D未通过本轮核心条件，且六只新增ETF完整权益资格仍缺，按用户“先退出、再扩池”的顺序，本轮未运行跨ETF可交易组合。已有四ETF的基础附件也不自动等于全部严格资格。不能用170次事后最高收益挑ETF。

170次事件的粘贴统计已复核：117个不同信号日、117次原价止损、53次未结束；止损前曾浮盈5%/10%的事件为60/36次。它们是路径诊断，不是170次独立组合交易。本轮主比较A/D只有19轮，跨ETF相关性不因这些统计自动消失。

历史每日ETF总份额和真实发布时间仍未取得，净申购因子保持BLOCKED，不用成交额替代。未实施两仓、风险平价、轮动融合或实盘自动下单。

## 8. 前向与复算

2026-10-16及以前所有已查看数据都是开发样本。已在本轮保存截止日观察，之后的新信号数为0。A保留为研究基线，D仅作可冻结规则的影子比较，不自动晋升。`scripts/v2_hj_etf02_forward.py`只读QMT离线文件，追加信号观察和小范围原始输入，不调用行情服务、不假设未来成交。未创建自动计划任务。

```powershell
# 后续真实交易日收盘后，替换成已发生、已落盘的日期
.venv-v2/Scripts/python.exe scripts/v2_hj_etf02_forward.py --asof YYYY-MM-DD
# 已保存快照复算，已完成运行自动跳过；不会查询QMT
.venv-v2/Scripts/python.exe scripts/v2_hj_etf02.py all
.venv-v2/Scripts/python.exe scripts/v2_hj_etf02_results.py
.venv-v2/Scripts/python.exe scripts/v2_hj_etf02_report.py
```

运行ID为`HJ02-A`至`HJ02-E`及对应敏感性键；各自请求、源码、每日权益/持仓、成交、原生指标和权益事件保存于`runs/<键>/`。实际快照身份、校验及修正记录共同决定复算，不把键名当数据版本。

15组成功运行逐日核对：现金=初始资金−全部成交净支出−精确费用+已实际到发放日的红利；应收=已除息权益−已发放款；份额按成交和精确拆分变化；NAV=现金+持仓市值+应收。未使用展示四舍五入费用代替精确字段。平仓组合逐笔净盈亏与最终资产勾稽；`verification.json`保存逐组证据。

A、D分别再次纯离线重放，8份原生CSV各自逐字节一致（16项比较），见`replay_verification.json`。132项测试通过，已有FastAPI/TestClient依赖弃用警告1条。独立用例覆盖前日保护线、不可提前激活、应收不可花费、发放不重复、精确拆分、拒单意图保留和期限不被延迟参数改动。原引擎及应用适配代码身份复核，HJ-ETF-01三个冻结研究包未修改。本轮不提交Git。

**本轮选择：保留简单A作研究基线，不用D替换它。若继续研究，应先观察已冻结规则的新样本并补数据资格；本轮不再围绕19次历史交易寻找更好看的激活或回撤参数。**
'''
    (OUT/'REPORT.md').write_text(text,encoding='utf-8')


if __name__=='__main__':build()
