"""Two independent conclusions: observed opportunity space and causal exit models."""
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from v2_hj_exit_discovery import OUT,rules


def build():
    import pandas as pd
    from v2_hj_exit_paths import enrich_master
    enrich_master()
    paths=json.loads((OUT/'path_verification.json').read_text(encoding='utf-8'))
    design=json.loads((OUT/'DESIGN.json').read_text(encoding='utf-8'))
    detail=pd.read_csv(OUT/'event_details.csv');event=pd.read_csv(OUT/'event_rule_summary.csv').set_index('rule')
    portfolio=pd.read_csv(OUT/'portfolio_summary_510500.csv').set_index('case')
    pct=lambda v:'—' if pd.isna(v) else f'{v*100:.2f}%'
    def name(rule):
        if rule=='hold20_no_stop':return '固定20日，不加8%止损'
        family,v=rule.split('_');value=float(v)
        return {'hold':f'固定{value:g}日','profit':f'固定止盈{value*100:g}%',
            'trail':f'前日最高收盘回撤{value*100:g}%', 'ma':f'收盘低于{value:g}日均线',
            'nohigh':f'{value:g}日不创新高','stall':'放量滞涨/走弱'}[family]
    raw_table=['| 退出规则（统一初始8%收盘保护） | 已退出/待退出 | 170事件平均持有交易日* | 已退出亏损比例 | 已退出捕获率中位数 | 同160事件捕获率中位数 |',
        '|---|---:|---:|---:|---:|---:|']
    money_table=['| 510500条件组合 | 年化 | 最大收盘回撤 | Calmar | 平均持有交易日 | 买入/卖出 | 50万元期末变为 |',
        '|---|---:|---:|---:|---:|---:|---:|']
    for rule in rules()+['hold20_no_stop']:
        r=event.loc[rule];p=portfolio.loc[rule]
        raw_table.append(f'| {name(rule)} | {int(r.closed)}/{int(r.pending_or_open)} | {r.mean_holding_sessions:.1f} | {pct(r.closed_loss_fraction)} | {pct(r.median_capture_unlimited_closed)} | {pct(r.common_completed_median_capture)} |')
        money_table.append(f'| {name(rule)} | {pct(p.annual_return)} | {pct(p.max_drawdown)} | {p.calmar:.3f} | {p.mean_holding_sessions:.1f} | {int(p.buy_fills)}/{int(p.sell_fills)} | {p.end_value/10000:.2f}万元 |')
    sensitivity=['| 情景 | 年化 | 最大收盘回撤 | Calmar |','|---|---:|---:|---:|']
    for key,p in portfolio.iterrows():
        if key in rules()+['hold20_no_stop']:continue
        sensitivity.append(f'| {key} | {pct(p.annual_return)} | {pct(p.max_drawdown)} | {p.calmar:.3f} |')
    horizons=pd.read_csv(OUT/'horizon_observations.csv')
    horizon_table=['| 持有区间 | 有对应收盘记录事件 | 期间可卖最高涨幅中位数 | 区间末收益中位数 |','|---|---:|---:|---:|']
    for h,g in horizons.groupby('horizon'):
        complete=g[g.complete]
        horizon_table.append(f'| {h}交易日 | {len(complete)} | {pct(complete.highest_return.median())} | {pct(complete.end_close_return.median())} |')
    peakfeatures=pd.read_csv(OUT/'peak_feature_selected_offsets.csv').set_index('offset')
    features=['| 相对事后高点的交易日 | 不重复ETF/高点样本 | 成交额/前20日均额中位数 | 相对MA20 | 前5日价格收益 |', '|---|---:|---:|---:|---:|']
    for offset in [-10,-5,-1,0,1,5,10,20]:
        r=peakfeatures.loc[offset]
        features.append(f'| {offset:+d} | {int(r.unique_symbol_peak_rows)} | {r.amount_ratio20:.3f} | {pct(r.close_over_ma20)} | {pct(r.past5_return)} |')
    annual=pd.read_csv(OUT/'portfolio_annual.csv')
    yearly=['| 年份 | 固定20日不止损 | 10日不创新高 | 5%移动止盈 |','|---|---:|---:|---:|']
    for year in sorted(annual.year.unique()):
        values=[pct(annual[(annual['case']==r)&(annual.year==year)].iloc[0]['return']) for r in ['hold20_no_stop','nohigh_10','trail_0.05']]
        yearly.append(f'| {year} | '+ ' | '.join(values)+' |')
    # One export preserves explicit cohort labels rather than silently merging scopes.
    joined=event.reset_index().merge(portfolio.reset_index(),left_on='rule',right_on='case',how='left',suffixes=('_raw170','_portfolio510500'))
    joined['raw_scope']='170 unadjusted exploratory events; overlapping, not qualified money'
    joined['money_scope']='510500 only, <=19 candidate signals; conditional settlement-aware single-position model'
    joined.to_csv(OUT/'comparison_scope_table.csv',index=False)
    best=portfolio.loc['nohigh_10'];trail=portfolio.loc['trail_0.05'];base=portfolio.loc['hold20_no_stop']
    text=f'''# HJ-ETF-02独立研究：ETF放量买入后的最佳退出机制

日期：2026-10-16（Asia/Shanghai）。观察截至2026-10-14；此日以前及10月16日以前已查看数据均为开发样本。原HJ-ETF-01及上一轮HJ-ETF-02 A—E报告全部保留，不覆盖。

**两项结论必须分开：170次事件描述的是历史曾给过多少价格空间；退出策略描述的是不知道未来高点时，实际规则能拿到多少。当前不能宣布发现了“最佳卖点”。**

原价170事件的止损前最高涨幅中位数9.52%，到峰中位数69个自然日；不止损看到观察末日的潜在涨幅中位数{pct(detail.unlimited_peak_return.median())}，到峰中位数{detail.unlimited_elapsed_official_sessions.median():g}个交易日间隔。这些等待很久的高点并非已实现收益。510500条件组合中，10日不创新高退出与5%移动退出出现了值得冻结后跟踪的历史结果，但不能用这19次机会就认定优于其他市场或未来。

## 1. 研究材料与170行主表

- [event_details.csv](event_details.csv)：170行完整主表，保留原信号、两套高点及所有新增字段。
- [paths.csv.gz](paths.csv.gz)：160092行逐事件完整日线价格/成交额/均线/回撤路径，覆盖买入至观察末日；文件为gzip压缩CSV。
- [event_exit_comparison.csv](event_exit_comparison.csv)：20种规则×170事件=3400行因果退出诊断。
- [comparison_scope_table.csv](comparison_scope_table.csv)：并列导出事件诊断与资金结果，列名明确区分170原价事件和510500条件组合，不混成一组回测。

入场仍为2倍成交额、此前20日均值不含当日、60根记录冷却，次日开盘。相同170个原始事件固定，不随结果增加或删除信号。本轮没有为移动或趋势退出设置统一最长持仓期限；只有“固定持有时间”对照自身具有5/10/20/40/60/120日到期。未到退出条件的仓位保持未结束，不假定末日卖出。

主表重点字段：

| 字段/字段组 | 含义 |
|---|---|
| signal_date / entry_date / entry_open | 原始信号、次日实际观测开盘；全十ETF不把这个原价当已核实实际成交成本 |
| reference_model_entry_fill_510500 | 仅510500固定20日不止损参考组合的实际模型买价，另列费用；其他退出版本仓位/费用可变 |
| unlimited_peak_* | 不设止损，排除T+1入场当天不可卖高价后，至样本末的已观察最高价及日期 |
| peak_before_stop_lower/upper_* | 遵守原“原价盘中跌8%”风险模型的高点上下界；同日高低顺序未知时不猜先后 |
| *_elapsed_official_sessions | 官方QMT归档交易日历中的日期差，入场当天=0，不等于逐证券有记录行数 |
| *_holding_session_number | 交易日间隔+1，入场当天=第1日；解释持仓日数时必须与上项区分 |
| *_calendar_days / *_observed_records_to_peak | 自然日及实际可见记录数，用于揭示停牌/缺口差异 |
| *_pre_peak_close_mdd | 从入场开盘及峰日前完整交易日收盘计算的峰值回撤；不把峰日可能发生在高点之后的收盘算进“峰前” |
| *_pre_peak_mae_complete_days | 峰日前最低价相对买入价的最差亏损，与从途中最高点算回撤不同 |
| *_peak_day_low_relative_entry | 峰日低点另列；不保证低点发生在最高价之前 |
| *_worst_following_day_low_drawdown | 最高点之后、从下一交易日起的最低价相对高点回落，不猜峰日先后 |
| *_post_peak_5/10/20/60session_close_return | 高点后精确交易日的收盘相对高点表现，缺数据留空 |
| 原8% stop_date / stop_model_price | 原参考止损是否先排除了机会；与本轮收盘确认策略的执行时钟不同 |
| action_coverage / known_actions_* / *_calendar_gap | 权益资格、跨分红拆分、真实缺口、样本截止等标记 |

“最高点”始终是**当前已观察区间内最高点**；未触止损或观察期结束事件可能在未来出现新高，不称为完整生命周期最高点。

## 2. 历史究竟提供了多少空间，需要等多久

170事件只有117个信号日期，原8%参考模型117次止损、53次尚未止损。69次在买入后30自然日内出现止损前最高价，47次超过365自然日。117个止损事件中89个在忽略止损继续等待后曾出现更高价；这不证明放弃止损更好，因为中途风险和等待时间不同。

止损前最高价日期的中位数为69自然日、46.5个官方交易日间隔，即47.5个“入场为第1日”的交易日序号。中位数出现半日是两条中间样本取平均，不代表半个交易日。旧records字段不能直接当精确交易日计数，本轮用固定官方日历重算；完整路径存在缺口时只报告已观测高点，不填造行情。

不止损高点的涨幅中位数{pct(detail.unlimited_peak_return.median())}，对应峰前完整日收盘最大回撤中位数{pct(detail.unlimited_pre_peak_close_mdd.median())}、峰前最低价相对入场的最差亏损中位数{pct(detail.unlimited_pre_peak_mae_complete_days.median())}。这些仍为原价描述，分红拆分可能污染解释。不能只看最高空间，不看过程中需要忍受的下跌。

![到峰时间分布](time_to_peak.png)

按20/60/120/250交易日观察，以下均为“不设止损持续观察”的原价统计；期间最高价排除入场当天，区间末无对应官方日价格不补齐：

{chr(10).join(horizon_table)}

这些数字不是策略收益，也不意味着可在区间最高价成交。阶段统计保留完整/不完整标记，不能用短窗口冒充长窗口。

## 3. 高点前后有没有共同特征

170条不止损高点，只对应27个不同“ETF＋最高价日期”，这些高点日期还进一步集中到{paths['unique_unlimited_peak_dates']}个日期。不让同一个ETF同一个高点因多个早期入场被反复计权；下表以去重后的ETF/峰日观察，窗口只取入场后已经覆盖的部分，因此各偏移样本数不同。

{chr(10).join(features)}

在这组原价描述中，峰前1日收盘相对MA20中位数约+3.91%，峰后5日约-0.89%；量额比峰日前后并非统一达到2倍，不能直接导出“见2倍量就卖”的规律。均线由上转下有可研究的方向，但按未来高点对齐本身就是后见筛选，且最高价定义机械地使后续价格更低。这不是可提前识别顶部的证明。

![事后对齐的特征](peak_features.png)

这里没有用峰日标签拟合参数、挑某条恰好卖在顶部的阈值，也不报告未经日期聚类、区块重采样和多重检验修正的p值。额外ETF缺权益资格，特征分析只能作为描述性假设来源。

## 4. 统一逐日退出规则与170事件诊断

事前指定五类：固定5/10/20/40/60/120日；固定止盈5/10/15/20%；移动回撤5/8/10%；MA10/20/30；连续10/20日不创新高、放量滞涨。除额外不止损20日基准外，共用初始8%保护。

**执行口径：所有价格、移动、均线、衰竭信号均收盘确认，次日开盘退出；到期日是预知条件，按当日收盘模型退出。** 入场日只能确认信号、最早次日卖，遵守T+1。不假定同日盘中最高价先于最低价，不模拟理想触线价成交。原170事件的8%盘中止损仅保留为风险参考，两种时钟不可直接比较收益。

移动保护使用**截至前一日的最高收盘**，不设10%激活门槛，也不使用今天盘中高点；它与上一轮A—E中“+10%后激活、最长60/120日”的规则不同。股息和拆分后的510500财富口径统一为持仓市值加该轮已赚分红。

MA退出本轮明确测试“收盘低于均线即退出”，包括入场后尚未站上均线的情况；**未测试必须先站上、再从上向下穿越的另一种规则**。不能从本轮较弱的MA结果推断所有趋势方法无效。

10/20日不创新高：以入场后已知最高收盘财富为基准，每次严格新高重置计数，连续N个交易日未创新高且当前仍未创新高时收盘确认退出；它不是固定持有N日。放量滞涨固定为当日成交额≥此前20日均额1.5倍且收盘不高于已统一权益口径的前收盘，未再用历史高点调参数。

{chr(10).join(raw_table)}

*平均持有包括未退出事件截至样本末的已观察天数，不把它们当已完成交易。170事件的表为**未复权、未扣费、可能重叠的原价诊断**，不是经济总回报或组合。完整质量标记留在逐行文件。

捕获率=实际规则退出收益/相同事件全观察期最高潜在收益。最高潜在收益零或负的3条事件单列、不算比例；亏损后比例可以为负，不强行归零或截为100%。本表使用中位数，均值也保留在CSV，但小正分母会制造极端比例，不能只按平均捕获率排名。

不同规则有不同未完成样本，额外给出全部规则都已完成的160事件共同子集；其中捕获率仍只对正潜力事件计算。这个共同子集也因“已完成”筛选而可能偏倚，不是独立验证。未退出事件的盯市捕获率另列`observed_end_capture_unlimited`，不冒充退出收益。

这里固定20日的中位捕获率比一些移动规则更高；移动止盈并没有在170原价事件中普遍胜出。两套高点参考都保留，但“原盘中8%以前高点”的分母和本轮收盘执行时钟不同，相关比率仅作风险损失诊断，不视为可实现上限。

## 5. 真正50万元资金如何变化：只对已具备相应附件的510500建模

**不能给170个重叠机会各配50万元再相加。完整十ETF严格组合仍被权益、单位、历史可成交数据资格阻断。下表的资金、回撤、年化只来自510500，最多19个候选入场日，不是170事件组合。**

复用现有BulletTrade原价撮合、资金、T+1、手续费、成交量上限和研究专用精确权益/应收分红账本。最多一仓，最多99%可用现金；已有持仓错过的新信号逐条记录；样本末未退出只按市值计价、不强制清仓。其他ETF缺少完整权益资格，不以推断值替代，也不输出虚构“170机会最终资金”。

{chr(10).join(money_table)}

`10日不创新高`在本开发样本中，年化{pct(best.annual_return)}、最大收盘回撤{pct(best.max_drawdown)}、Calmar{best.calmar:.3f}，50万元变为{best.end_value/10000:.2f}万元，平均持有{best.mean_holding_sessions:.1f}交易日。与原固定20日不止损比较，年化增加{(best.annual_return-base.annual_return)*100:.2f}个百分点、回撤增加{(abs(best.max_drawdown)-abs(base.max_drawdown))*100:.2f}个百分点；两者均19次实际买入。

5%移动保护年化{pct(trail.annual_return)}、回撤{pct(trail.max_drawdown)}、平均持有{trail.mean_holding_sessions:.1f}日，实际18轮，漏过1个候选。8%/10%移动保护并不随宽松幅度提高而更好。延长固定持有或固定止盈门槛，也可能占用资金并跳过后续信号，不能仅用事件收益大小解释组合增长。

这是29个条件组合（20主/基准、3预设成本/延迟、6事后补充情景）的全量结果，不自动把收益最高者选为新生产策略。`portfolio_round_trips.csv`给出每笔净收益、持有天数、持有期浮盈回吐及反事实全未来经济高点捕获率；后一个分母仅为事后诊断，未参与下单。

![实际单仓资金模型](portfolio_equity.png)

![组合收盘回撤](portfolio_drawdown.png)

年化按250交易日复利；最大回撤包含初始50万元及每日收盘净资产，不是盘中最大回撤。原来的“持有期间浮盈保留率”和本轮“对未来多年最高点的捕获率”分母不同，不能混用。捕获更多多年后的潜力，也不一定得到更高年化：资金占用、错过机会和途中亏损都会起作用。

## 6. 成本、延迟及历史阶段

{chr(10).join(sensitivity)}

最初预设8%移动保护的2/3倍成本与额外一交易日退出延迟。看到初轮结果后，才对10日不创新高和5%移动保护增加同样情景，已在`FOLLOWUP_DESIGN.json`标为**事后选中候选的补充检查**，不是独立验证，也没有重新优化退出阈值。延迟可能因反弹让收益提高，不是保证更差的数学下界。

三种代表规则的年度阶段表现如下，跨年持仓继续，不重置账户、不挑有利区间：

{chr(10).join(yearly)}

2026年只到10月14日。所有29组的逐年收益和年内回撤见`portfolio_annual.csv`。未进行真正后续样本验证，不把2019—2026的任何切片重新命名为独立样本外。

## 7. 数据门禁、复算与失败记录

全十ETF路径使用已保存`ten_etf_raw.csv`，不查询QMT、不触发缓存刷新；官方交易日历取第一阶段已校验归档。完整事件路径160092行、170主表、3400条规则路径已用独立stdlib csv/math逐行核验入场、日历、峰前回撤和最早退出原因，不调用研究函数。

资金数据release为`{design['data_release_id']}`，父快照SHA256为`{design['parent_dataset_sha256']}`；170原价输入SHA256为`{paths['source_sha256']}`。退出运行ID及独立重放目录见`run_index.json`，文件身份见`PACKAGE_SHA256.json`。

510500使用上一轮独立prepared快照及已核实的1.14539拆分/账户向上取整和四次分红金额、发放日。NAV含应收红利，可用现金只在发放日入账；经纪商实际到账分钟未取得，按发放日盘前可用仍是日模型假设。历史涨跌停估计、盘口和集合竞价实测资格仍有限制。原价170表尤其不能自动解决其他ETF权益缺失或分红造成的假止损。

初始实现把provider层参数传给公共get_price，触发回调错误，已保存失败日志及初始DESIGN，修正为公共原价接口加当时已生效的历史因子，仅统一技术指标比较口径；未更改规则参数或覆盖旧研究。失败模拟不计入结果，新增用例防止拆分产生错误MA退出。

全部29个成功资金运行独立核对现金、应收、实际份额、分红、精确费用、持仓市值和净资产；平仓逐笔盈亏与期末资金勾稽。所有主组合本次期末已经平仓，但原价事件层仍有待退出记录。固定20日基线、10日不创新高与5%移动分别重放8份原生CSV。原研究包与核心引擎代码身份校验，不修改QMT安装或BulletTrade核心，不提交Git、不实盘。

```powershell
.venv-v2/Scripts/python.exe scripts/v2_hj_exit_verify.py
.venv-v2/Scripts/python.exe scripts/v2_hj_exit_discovery.py all
.venv-v2/Scripts/python.exe scripts/v2_hj_exit_results.py
.venv-v2/Scripts/python.exe scripts/v2_hj_exit_report.py
```

完整路径脚本`v2_hj_exit_paths.py`不会覆盖已有研究；从新目录复建时先固定相同输入与设计。manifest记录数据release、源码及所有输出身份。已有目录的all命令跳过成功运行，不重新抓数据。140项测试通过，已有FastAPI/TestClient依赖警告1条。

## 8. 本轮保留的两个独立结论

**价格空间结论：**170个机会的历史空间、到峰时间和代价现在可以逐条追踪，但很多高点需要多年等待、多个事件共享同一个高点，还存在权益缺口和样本截止。它们是“历史曾提供空间”的描述，不是最高点卖出回测。

**退出机制结论：**当前规则中，510500的10日不创新高和5%移动保护值得作为固定候选继续观察；MA下方即退出过早、较宽移动保护及较高固定止盈没有稳定占优。不能宣布最优参数或对全十ETF推广。完整十ETF50万元严格组合仍阻断，须补齐权益和交易资格后才能回答其最终资金。

后续如比较候选，应先冻结本轮原规则和真实未来起点，不用这170事件再调到“更像最高点”。2026-10-16以后当前新样本为0，本轮未创建自动计划任务或交易。上一轮HJ-ETF-02报告结论保持原样：它研究的是另一组有激活门槛和持有上限的退出，不因本轮结果而回写。
'''
    (OUT/'REPORT.md').write_text(text,encoding='utf-8')


if __name__=='__main__':build()
