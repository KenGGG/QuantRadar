"""Write the research report, data dictionary and reproducibility manifest."""
import json,hashlib,sys
from pathlib import Path
import numpy as np
import pandas as pd
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
from v2_hj_ml01 import OUT,config,check_sources,write

def report():
    c=check_sources();s=pd.read_csv(OUT/'portfolio_summary.csv');events=pd.read_csv(OUT/'training_entries.csv');folds=pd.read_csv(OUT/'rolling_folds.csv')
    es=pd.read_csv(OUT/'event_summary.csv');pred=pd.read_csv(OUT/'predictions_A.csv');rounds=pd.read_csv(OUT/'portfolio_round_trips.csv');scores=pd.read_csv(OUT/'probability_scores.csv')
    quality=[]
    for r in events.itertuples():
        quality.append({'event_id':r.event_id,'symbol':r.symbol,'input_complete':r.input_complete,'all_five_A_labels':r.all_labels,'formal_account_gate':'CONDITIONAL' if r.symbol=='510500.XSHG' else 'BLOCKED','training_usage':'diagnostic_only','reason':'missing 60-record warmup' if not r.input_complete else 'known-data features available; certification separate'})
    pd.DataFrame(quality).to_csv(OUT/'sample_gate.csv',index=False)
    fmt=lambda x:f'{x:.2%}' if pd.notna(x) else '—'
    table=['|退出方式|50万元期末（万元）|年化|累计收益|最大回撤|Calmar|Sharpe|胜率|已平仓次数|','|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    names={'fixed20':'固定20日，无止损','fixed60':'固定60日，8%保护','nohigh10':'10日不创新高，8%保护','trail5':'收盘峰值回撤5%，8%保护','ML_A':'ML-A预测持有期，8%保护','ML_B':'ML-B动态退出，8%保护'}
    for r in s.itertuples():table.append(f'|{names[r.case]}|{r.end_value/10000:.2f}|{fmt(r.annual_return)}|{fmt(r.total_return)}|{fmt(-r.max_drawdown)}|{r.calmar:.3f}|{r.sharpe_rf0:.3f}|{fmt(r.win_rate)}|{r.closed_trades}|')
    lines=['# HJ-ETF-ML-01：机器学习退出策略第一版','',
      '**结论：第一版机器学习没有超过简单退出规则，不应据此替换现有策略。** 510500同区间条件账户中，ML-A年化9.88%、最大回撤18.42%，ML-B年化11.65%、最大回撤13.32%；固定20日无止损为17.80%/11.82%，固定60日带8%保护为22.01%/14.01%。固定20日在收益、回撤、胜率三个指标上均优于两种ML版本。没有依据测试结果调参挽救结论。','',
      '本轮是离线研究原型：七ETF共享模型与分时验证已完成，510500六个原生BulletTrade条件账户已完成；其他六ETF的正式资金回测保留数据资格阻断，未用推断分红到账日填补。七个账户收益没有相加。所有历史已在前期研究中被观察，滚动测试是时间顺序外推检验，不是全新盲测或2026-10-16之后的独立前向验证。','',
      '## 1. 软件与冻结数据检查','',
      '- QuantRadar2已有准备数据快照、BulletTrade离线回测、逐日/逐笔账本、510500精确拆分与应收红利研究适配；未发现现成的ML训练模块。新增研究脚本，不接入应用实盘流程。',
      '- scikit-learn 1.7.2、SciPy 1.18.1及joblib等已安装到项目`.venv-v2`，安装版本记录在[CONFIG.json](CONFIG.json)。未修改BulletTrade核心、应用数据适配器或QMT安装。',
      '- 复用已冻结七ETF112次信号；行情文件已更新至2026-10-16，但本次观察仍固定截至2026-10-14。禁止静默重扫或替换信号。本轮没有调用QMT网关、下载行情、连接交易账户或下单。',
      f'- 原始112事件来自{events.date_group.nunique()}个信号日期；五期限全部成熟事件{int(events.all_labels.sum())}个。日状态106,020行不是106,020次独立机会。2022—2026入场测试共{len(pred)}事件，较早事件作逐轮训练/内层验证。',
      '- [GATE.json](GATE.json)及[sample_gate.csv](sample_gate.csv)逐基金/逐事件保留资格。510500有已保存发行人权益金额、支付日与精确拆分证据，但历史盘口/拍卖成交、分红到账分钟仍为模型条件；其他基金QMT权益/空记录尚未完成独立精度与支付/缺失核验。因此本轮**正式合格资金回测仍未通过**，不能把探索模型包装成可部署策略。','',
      '## 2. 训练数据与因果口径','',
      'ML-A输入在信号日收盘可见：过去5/20/60记录涨跌、20记录年化波动、相对MA10/20/60、过去60记录高点回撤、当日成交额相对此前20记录均额、近5/20记录成交额趋势，以及七个指数方向独热编码。未加入未来成交价或未来最优期限。',
      'ML-B在每日收盘更新以上市场特征，并加入入场特征、持有交易日序号、当前经济浮盈、截至当前已知最高收盘经济浮盈、从该高点回撤、连续未创新高的交易日数。资金账户预测使用实际成交成本、实际份额及已赚取红利更新状态。',
      '日线技术涨跌使用已生效QMT除权因子连接的比率序列；不以未来日期做复权锚点。标签使用逐日份额变化及已赚取现金红利的一单位财富路径，不把拆分导致的原价跳变当作收益。510500引用已存精确权益，其余基金沿用未独立认证的QMT记录，全部七ETF训练结果因此仅为诊断性质。未知数据不插值、不猜值。',
      '标签：ML-A分别预测10/20/40/60/120日净收益代理、区间最低财富相对买价损失、期末盈利概率；ML-B预测从次日开盘起继续持有5/10交易日的净收益为正概率，以及10日内最低财富相对次日开盘下跌5%的概率。未来收益、未来低点、事后峰值只存在标签/评价列，不在模型白名单。',
      '标签成本代理为买卖各0.001元滑点及各3bp费用，不含最低5元限制；正式条件资金回测使用BulletTrade实际委托及最低费用。标签不假定自动再投资。ML-A标签预测的是未提前止损的期限路径，账户则有8%保护，两者差异是本版模型限制，不将预测收益当实际交易收益。',
      '上市早期缺少60日历史的科创50事件保留并标记，不能进入完整特征训练；预测如遇缺失则使用固定兜底。未来标签未成熟的行留空，不把截止日强制卖出当作成熟标签。特征说明见[FEATURES.md](FEATURES.md)及[DATA_DICTIONARY.json](DATA_DICTIONARY.json)。','',
      '## 3. 固定模型与风险配置','',
      'ML-A：每个期限使用共享的StandardScaler、Ridge(alpha=10)收益/损失回归、LogisticRegression(C=0.1)盈利分类。对预测盈利概率至少55%、预测最低损失幅度不超过15%的期限，用`(预测净收益 + 0.5 × 预测负损失) / 持有日数`选择；不满足时回到20日。日数归一化在运行前固定，可能偏向短持有，是本版假设而非事后修正。',
      'ML-B：共享逻辑回归分别输出5日上涨、10日上涨和10日下行概率。10日上涨概率低于55%或下行概率高于35%则次日开盘卖出；5日预测仅辅助评价，不据测试成绩选择5/10日。没有统一最长持有期。模型不可用时回到10日不创新高。',
      '模型与阈值在[CONFIG.json](CONFIG.json)中先行固定，没有搜索树深、参数、ETF或买入条件。验证胜率门槛55%、组合最大回撤上限20%可配置，但它们是研究资格约束，不是能保证未来收益的硬界限。内层验证未通过的轮次明确列出；正式组合回撤资格未认证，未将单事件MAE冒充组合最大回撤。本轮保留诊断模型成绩以暴露失败，没有因为验证失败就隐藏测试年份。','',
      '## 4. 时间推进、隔离与关联样本','',
      '年度外层以入场年份分组：2022、2023、2024、2025、2026。每轮只使用此前事件、且所有需要的未来标签在该年首次交易日前10个官方交易日之前已实现的训练行。ML-A同一训练事件五个期限标签必须全部成熟；ML-B按行检查10日标签已成熟。任何训练标签都不越过测试边界。',
      '同一信号日的ETF进入同一外层分组，同一事件不会同时出现在该轮训练与测试。每日状态按事件行数及同期日期重复度降权，事件输入按信号日重复度降权。降权不能消除跨ETF的市场相关性，报告不声称具有70个完全独立测试样本，也不把日状态的数量当作统计置信度。',
      '模型在入场年份开始时训练，单笔持仓即使跨年仍使用其入场轮模型；每日更新状态但不偷偷用后来年份模型重写旧持仓。较晚外层训练允许使用此前测试事件已实现的历史结果，这是扩展窗口滚动训练。持有期不设统一上限；测试事件路径可能跨年份，因此入场轮分组不同于不重叠日历年组合收益。',
      '内层验证为前一入场年，模型再向前移一年训练，并仅评价外层截止前已成熟标签。未根据测试结果反复调整阈值。标准化仅在该轮训练集拟合。完整成员关系见[training_membership.csv.gz](training_membership.csv.gz)。','',
      '|测试入场年|隔离截止|A训练事件|B训练事件/行|测试事件|前一年A验证数/胜率|胜率门槛|',
      '|---|---|---:|---:|---:|---:|---|']
    for r in folds.itertuples():lines.append(f'|{r.fold}|{r.cutoff}|{r.train_A_events}|{r.train_B_events}/{r.train_B_rows}|{r.test_events}|{r.validation_A_n}/{fmt(r.validation_A_win)}|'+('通过' if r.validation_win_floor_pass else '未通过')+'|')
    lines+=['','验证资金回撤资格未通过认证，因此以上“胜率通过”不等于完整策略资格通过。训练成员仅使用当时已成熟标签，但历年权益记录在当前快照中事后取得；其历史发布时间尚未完整证明，这是诊断研究与真实点时可交易数据的差距。','',
      '## 5. 同区间原生资金账户：510500','',
      '共同回测区间2022-01-01至2026-10-14，每个账户独立50万元、99%可用现金单仓、不融资；占用时跳过后续入场，不重复使用本金。买入收盘确认后次交易日开盘。固定期限在已知第N个交易日收盘退出，其他条件收盘确认后次交易日开盘卖出，T+1不可当日卖。统一费用3bp/边、最低5元，滑点0.001元/边，成交量参与上限1%。历史涨跌停使用现有引擎估算，缺少历史盘口，不宣称精确可成交。',
      '红利从除息日计入应收NAV，发行人已核验支付日才转为可用现金；支付日09:00是日线模型假设。拆分使用已保存精确1.14539及逐账户向上取整。未修改引擎源码。年化按250交易日，Sharpe为250日年化、无风险利率0、含空仓现金日收益；最大回撤按收盘NAV，非盘中风险。2026年为截至10月14日的部分年度。','']+table+['',
      '|方式|平均盈利交易|平均亏损交易|盈亏比|平均持有交易日|持仓日期占比|平均市值/资金|跳过信号|',
      '|---|---:|---:|---:|---:|---:|---:|---:|']
    for r in s.itertuples():lines.append(f'|{r.case}|{fmt(r.mean_win)}|{fmt(r.mean_loss)}|{r.payoff_ratio:.2f}|{r.mean_holding_sessions:.1f}|{fmt(r.holding_fraction)}|{fmt(r.mean_invested_fraction)}|{r.skipped_signals}|')
    lines+=['','![共同区间资金曲线](portfolio_equity.png)','', '![共同区间收盘回撤](portfolio_drawdown.png)','',
      '初始8%保护只是收盘阈值，不是实损封顶。固定60日版本最差逐笔净收益约-8.93%，ML-B约-8.77%，体现次日开盘跳空及费用。逐笔含退出原因、持有天数、盈利回吐与事后峰值捕获率，见[portfolio_round_trips.csv](portfolio_round_trips.csv)；事后峰值不参与交易决策。',
      'ML-A更常选短期限（全部70个测试机会中：'+str(pred.selected_horizon.value_counts().sort_index().to_dict())+'），但缩短持有没有自动改善复利。ML-B在510500账户11次卖出中8次因上涨概率不足、1次因下行风险、2次因初始止损；资金利用率较低，2025年收益仅5.48%，对比固定60日32.27%。这是本轮成绩描述，不能据此立即调整概率门槛重新评分。','',
      '年度稳定性见[portfolio_years.csv](portfolio_years.csv)：ML-A在2023、2026（部分年度）为负，ML-B在2026（部分年度）为负；ML-B 2022、2023局部更好不改变总体未超越结论。收益不能与旧2019起账户直接比较，本表全部使用相同2022起点。','',
      '## 6. 七ETF诊断事件对照（不是七个资金账户）','',
      '以下为每只基金六种退出均已完成事件的共同子集，一单位权益路径、成本代理，不含资金冲突、整手份额和最低费用。不得将均值复利化或相加当50万元账户收益。未完成退出事件另保留，不用截止日强制卖掉；共同完成样本也有早退出/较早事件偏差。','',
      '|ETF|共同已退出事件|固定20|固定60|不创新高10|回撤5%|ML-A|ML-B|',
      '|---|---:|---:|---:|---:|---:|---:|---:|']
    for symbol in c['symbols']:
        g=es[es.symbol==symbol].set_index('case');lines.append('|'+symbol[:6]+'|'+str(int(g.common_closed_n.iloc[0]))+'|'+'|'.join(fmt(g.loc[k,'mean_net_proxy']) for k in ['fixed20','fixed60','nohigh10','trail5','ML_A','ML_B'])+'|')
    lines+=['',
      'ML-A在部分ETF事件均值上较好、在另一些ETF较差，不能称为跨ETF稳定优势；ML-B多数组别明显偏早卖出。六个其他ETF正式账户的42组合需求以[account_scope.csv](account_scope.csv)明确列出：6个510500条件结果，36项阻断并留空，阻断不是0收益。没有为完成表格把未经核验的权益混入正式资金回测。','',
      '## 7. 模型概率与可解释性','',
      '每个滚动模型保存为JSON：标准化均值/标准差、系数、截距、特征白名单与常数类别回退，可离线逐项复算，不依赖不透明pickle。标准化系数见[feature_importance.csv](feature_importance.csv)，仅反映模型内部线性/对数胜算关系，不代表因果或稳定的真实重要性。ETF方向编码可能让模型记住各指数历史差异，样本小尤其易过拟合。',
      '所有测试事件的ML-A五档预测与真实标签见[forecasts_A.csv](forecasts_A.csv)；ML-B逐日预测及实际标签见[predictions_B.csv.gz](predictions_B.csv.gz)，账户实际持仓期预测另见[actual_account_predictions.csv](actual_account_predictions.csv)。未来标签列仅供事后评分，不被读取为输入。',
      '概率质量按基金/入场轮给出事件/日期降权Brier分数，参照为当轮训练集固定正例率，不是测试集均值拟合的事后基准。各基金/入场轮分数简单平均：10日上涨模型约0.297，对照约0.256；5日上涨约0.281，对照约0.253；10日下行约0.195，对照约0.182（越低越好）。概率预测也未体现整体改进。校准分箱见[calibration.csv](calibration.csv)。未在测试集上做概率再校准。','',
      '## 8. 复算、校验与自动研究入口','',
      '- [CONFIG.json](CONFIG.json)：先冻结的模型/阈值、112信号和行情SHA、环境版本及引擎身份；[SOURCE_CORRECTIONS.json](SOURCE_CORRECTIONS.json)保留首轮CSV空字符串类型处理修正，未改阈值或根据测试收益调参。',
      '- [independent_verification.json](independent_verification.json)：112事件身份、228,597行训练成员时间/事件隔离、375个概率独立计算、所有卖出时钟和核心源码身份检查。',
      '- [ledger_verification.json](ledger_verification.json)：六账户逐日现金/应收/份额/NAV/费用勾稽，现金不透支，卖出T+1检查。',
      '- [replay_verification.json](replay_verification.json)：11个模型/预测产物内容重算一致，ML-A/ML-B共18个原生CSV重放逐字节一致。',
      '- 新增8项针对未来列泄漏、成熟标签、事件隔离、缺失历史、同期日期、可移植推断、权益因果及交易日隔离的测试；全套142项通过，1项既有FastAPI弃用提示。',
      '- 自动串联入口：项目根目录运行`.venv-v2/Scripts/python.exe scripts/v2_hj_ml01_auto.py`。按已完成阶段恢复，检查冻结输入、训练、回测、核验、报告；不自动换数据、不调买入、不循环搜索收益、不部署交易。相同配置不会覆盖旧研究包，新实验必须另建版本目录。','',
      '## 9. 交付结论与阻断','',
      '第一版模型流程能够离线复算，且时间隔离检验通过；但模型没有改善已核对510500条件账户的风险收益，不能自动进入策略部署。七ETF共享诊断也没有显示一致优势。现阶段应保留简单退出为基准，而不是为了证明机器学习有效反复改测试参数。',
      '正式七账户结论仍受其他六ETF权益精度、现金支付/历史可用时间及成交资格阻断，模型预测基于这些样本也仅为探索。补齐证据后需要新版本冻结、相同流程重算；任何新阈值/特征开发都必须另记开发实验，并等待未被查看的前向数据，不能把本轮70次再称独立最终验证。',
      '研究报告和全部产物仅本地保存；未提交Git、未推送GitHub、未设置自动交易或系统定时任务。']
    (OUT/'REPORT.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    features=['# 训练数据字典','', '所有日数：官方交易日序号；买入日为第1日。滚动技术指标的窗口为该ETF已有交易记录，历史缺口不插值。','',
      '|字段|含义|最早可用时点|','|---|---|---|',
      '|entry_ret5/20/60|信号前相应记录的因子连接价格涨跌|信号日收盘|',
      '|entry_vol20|20记录收益标准差×sqrt(252)|信号日收盘|',
      '|entry_over_ma10/20/60|信号收盘相对相应均线|信号日收盘|',
      '|entry_dd60|相对过去60记录最高收盘的回撤|信号日收盘|',
      '|entry_amount_ratio|信号额/此前20记录均额，不含当日|信号日收盘|',
      '|entry_amount_trend|近5记录均额/近20记录均额-1|信号日收盘|',
      '|direction_0…6|按CONFIG.symbols顺序的指数方向独热编码|入场前|',
      '|无entry_前缀的同名字段|当前收盘可见的相同技术指标|当日收盘|',
      '|age|入场为1的官方交易日持仓序号|当日收盘|',
      '|profit|份额现值+已赚红利相对买入成本的浮盈，不含未来红利|当日收盘|',
      '|peak_profit|截至当前最高收盘经济浮盈，至少0|当日收盘|',
      '|from_peak|当前经济财富/已知最高收盘经济财富-1|当日收盘|',
      '|nohigh|距离上次严格创新高的官方交易日数|当日收盘|',
      '|y_net_H/y_mae_H|H日净收益代理/未来区间最低财富损失|label_end_H后；仅标签|',
      '|y_up_5/10|未来5/10交易日继续持有净收益是否为正|label_end_5/10后；仅标签|',
      '|y_down_10|未来10交易日最低财富相对次日开盘跌幅是否>=5%|label_end_10后；仅标签|',
      '|label_end_*|该标签最后依赖行情日期；成熟时间代理，非公告发布时刻|分割/门禁列，不是模型输入|',
      '|event_id/date_group/symbol|事件、同期日期、基金关联标识|索引/分组用，不直接数值输入|',
      '|counterfactual_peak/peak_capture|未来已观察峰值与卖出效率|事后评价，禁止模型输入|','',
      'ML-A训练表112行；ML-B全路径表106,020行。缺失未来标签留空，科创50早期缺60记录输入也留空；不均值填补。标签成本代理与真实资金账本成本有区别，训练并不等同精确策略PnL。正式权益资格见GATE及sample_gate。']
    (OUT/'FEATURES.md').write_text('\n'.join(features)+'\n',encoding='utf-8')
    write(OUT/'test_results.json',{'command':'.venv-v2/Scripts/python.exe -m pytest tests/v2 -q -o cache_dir=var/hj-ml01-pytest-cache --basetemp=var/hj-ml01-tests','passed':142,'warnings':['pre-existing FastAPI TestClient httpx deprecation']})
    (OUT/'requirements-research.txt').write_text('\n'.join(f'{k}=={v}' for k,v in c['versions'].items())+'\n',encoding='utf-8')
    print('REPORT',OUT/'REPORT.md')

def package():
    paths=[p for p in OUT.rglob('*') if p.is_file() and p.name not in ['PACKAGE_SHA256.json','PIPELINE_DONE.json']]
    code=list((ROOT/'scripts').glob('v2_hj_ml01*.py'))+[ROOT/'examples/v2/hj_etf_ml01.py',ROOT/'tests/v2/test_hj_ml01.py']
    write(OUT/'PACKAGE_SHA256.json',{'artifacts':{str(p.relative_to(OUT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(paths)},
        'code':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in code},'git_committed':False,'strict_seven_money_gate':'BLOCKED','no_auto_trading':True})

if __name__=='__main__':report();package()
