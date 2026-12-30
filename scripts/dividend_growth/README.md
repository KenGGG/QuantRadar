# 高息低估成长 · 离线研究说明

本研究按用户的截图与同名交易 CSV 核对 2021-10-15 至 2026-12-28 的模拟表现。较早对照从 2016-01-04 至 2021-10-14。两段各从 100 万元开始。所有策略由本机 QuantRadar2 的 JoinQuantBacktestEngine 在隔离的 DynamicProvider 数据快照上运行。没有连接交易账户，也没有在日常策略库创建或改动策略。

## 怎么读

1. 读者可以在 05_报告 中打开 report.html 或五页 PDF。网页可在没有网络的环境下切换曲线、历史区间和费税。选择另一方案只改变上方曲线，正文和表格保留写作时所注明的对照。
2. 01_中文速查 提供按方案汇总、成本、按年和按月收益、每日权益、补齐订单、逐月持仓差异、因子及行业归因。后八张表是四套策略的真实模拟成交和调仓时目标名单。目标数量会受现金、整手、停牌、涨停保护和月中卖出影响。上市公司财务数据中的“百分数”列以 11 表示 11%。
3. 02_研究明细 用小数表示收益、回撤和持仓比例，例如 0.15 表示 15%。带有 _pp 的差额以百分点计。价格单位为元，股数单位为股。字段 d 是日期，sym 是代码。main 是截图期，earlier 是早期。年化基准为 250 个交易日，cagr 用经过的自然天数折算，sharpe 只作描述，假设年化无风险利率 4%。每日收盘估值，不计现金利息。
4. 03_引擎证据 含四套策略在两段历史上的原生每日账户、持仓、成交、派息送转与选股记录，以及补齐流水的回放记录。交易汇总里的四舍五入展示列不参与逐笔复算。用英文 commission、tax 和 cost 列可保留引擎精度。个别表的代码后缀 XSHG 和 XSHE 对应 SH 和 SZ。
5. 04_复核代码 收录研究脚本和单元测试。SHA256.json 是文件摘要清单，另含原始输入文件与冻结快照的摘要。包中无原始交易编号、凭据或大 QMT 全市场底库。展开整个压缩包后再查看网页。

## 复核结果与使用边界

| 方案 | 截图期累计 | 截图期年化 | 最大回撤 | 早期年化 |
|---|---:|---:|---:|---:|
| 修复流水回放 replay | 137.81% | 18.69% | -18.77% | 无流水 |
| 独立选股 base | 138.30% | 18.74% | -19.21% | 19.35% |
| 只补位 yield15 | 149.84% | 19.85% | -19.02% | 19.35% |
| 只加归母 parent_dual | 144.96% | 19.39% | -15.84% | 19.47% |
| 同时调整 dual_wide | 151.09% | 19.97% | -17.93% | 19.76% |

合并改动相对独立选股，截图期年化差约 +1.23 个百分点。以连续三个月为块重抽 10,000 次，差值的 95% 区间约为 -1.48 至 +3.90 个百分点。把双方前收盘股票仓位缩小到共同较低水平后，年化差约 +0.03 个百分点。这个事后诊断没有考虑再平衡成本或盘中仓位变化。2026 年截至 12 月 28 日两者分别为 6.21% 和 9.59%。历史比较已被分析者看过，不能充当未来收益承诺。

原 CSV 有 535 行，2024-11-01 两组买入完全重复。去重后有两笔卖出没有对应买入。按后续卖出数量、盈亏、佣金及开盘行情推定当日买入 601318.SH 2,800 股和 601168.SH 8,900 股。原始文件保持不变。对过往卖出盈亏按原表口径回算，最大绝对差约 0.043 元，出现在经历送转的 002014.SZ。原文件的费用列体现佣金。回放另计卖出千分之一的模拟税，价差已包含每边 0.10% 滑点。44 次现金分红中一次同时发生股数调整。2025-07-01 原流水短时有 11 只股票。独立基线严格执行 10 只上限，按日、代码、方向有 456 笔匹配，调仓后持仓重叠 555 / 608。

## 如何重建因子

- 股票池取主板及创业板，排除 ST、停牌和首个可用行情日未满 300 个日历日的股票。财报公告、股本、分红和价格截至上一交易日，开盘按可交易状态过滤。现金分红取最近 1,095 天除息记录乘对应历史股本，合计除以前一交易日总市值。在有正分红的公司里取比例向下取整的前 10%。dy 是三年合计百分数，ann_yield 为其三分之一。分母取市值，与分母取利润的派息率不同。
- 财报按大 QMT 的公告日筛选，主表、现金流及补充字段对齐后取最近单季，最长允许报告期距信号日 240 天。单季用累计数相减，增速是差值除以上年同期绝对值，上期为零时留空。PE 用总市值除以近四季归母净利润。扣非 ROE 取单季扣非归母净利润除以平均归母权益。PEG 分母使用单季合并净利增长的百分数。此定义有别于[预期每股盈利增长口径](https://pages.stern.nyu.edu/~adamodar/New_Home_Page/lectures/peg.htm)。
- 基线要求 0 < PE < 25、扣非 ROE > 3%、营收增长 > 5%、合并净利增长 > 11%、0.08 < PEG < 1.9。按三年股息率降序取前十，相同值按代码排序。B 只增加当季归母同比 > 11% 的条件，已有 PEG 和合并净利门槛不动。A 按原顺序把分红池扩至前 15%，原名单合格满十时不改变前十，只有缺额才会往后补。两项一起时，归母检查同样应用于后补公司。
- 举例见[海澜之家 2024 年一季报](https://money.finance.sina.com.cn/corp/view/vCB_AllBulletinDetail.php?id=10161511&stockid=600398)。合并净利同比约 11.54%，归母约 10.41%。另一个例子是金科股份 2021 年二季度，合并净利同比约 11.48%，归母约 0.87%。用[半年报](https://money.finance.sina.com.cn/corp/view/vCB_AllBulletinDetail.php?id=7503279&stockid=000656)减去[一季报](https://static.cninfo.com.cn/finalpage/2021-04-30/1209870159.PDF)，上年同期同样计算。
- 起始日及各月首交易日先卖后买，保留仍入选的持仓，不主动等权再平衡。可用现金乘 99% 后按空位分配，买入按 100 股取整。月初上日涨停保护，月中以收盘达到估算涨停价的 98% 后回落作为次日卖出信号。这一阈值是回看流水推断的，65 次非月首卖出中严格涨停仅解释 45 次。基线按日线开盘模拟 09:31，无法模拟逐笔成交、排队和盘中冲击。流动性测算按 100 万起始资金，无法直接外推更大规模。
- 每边佣金 0.025%，最低 5 元。个人费税情景按[印花税调整](https://jrj.sh.gov.cn/ZXYW178/20230828/376580d83c4f4b889dfc8aa41a118c97.html)从 2023-08-28 将卖出税改为 0.05%，根据[过户费调整](https://jrj.sh.gov.cn/SCDT197/20220429/f715759a877b4158812eb6df70ccb49e.html)从 2022-04-29 将双边过户费从 0.002% 降至 0.001%。[个人股息税](https://guangdong.chinatax.gov.cn/gdsw/grsdsgg_hmqsc_pyzbsc_ssgs/2021-08/31/content_0e7cfaeb5b7e45af9d0137ad2c52447f.shtml)仅在卖出时近似计提现金部分，不超过一个月 20%，超过一个月至一年 10%，超过一年免征。没有模拟全部送转税、因账户而异的费用、尚未卖出的潜在税。
- 股票账户用未复权价格与分红送转事件。2019-06-21 [小天鹅换股](https://static.cninfo.com.cn/finalpage/2019-06-19/1206364891.PDF#page=30)按 1 比 1.15144821 取整股。对部分对照策略持有的退市股票按零回收进行压力处理，包含[雏鹰农牧](https://static.cninfo.com.cn/finalpage/2019-09-18/1206929002.PDF)、[神州长城](https://static.cninfo.com.cn/finalpage/2019-12-19/1207175919.PDF)、[天夏智慧](https://static.cninfo.com.cn/finalpage/2021-04-12/1209666517.PDF)、[阳光城](https://www.szse.cn/disclosure/notice/company/t20230804_602471.html)。实际回收额可能不同。不参与配股，experiments 中 rights 大于零者需留意。持仓遇停牌除息时，对照账本同步引擎在下一市场交易日处理的口径。
- 数据起点 2013 年，沪深日线 4,860 只个股覆盖当前和已退市公司，原始联合名单中有 78 只缺日线、7 只在 2013 年前已无行情。ST 变更记录可能滞后，财务数据库不能还原每次历史修订，仍可能有幸存者偏差与数据修订偏差。2026-12-01 共有 4,380 只符合基础范围，4,371 只有可用财报。历史行业约束用 000986 至 000995 指数成员，未识别的证券不限制。现金流条件用 399986、399966 历史成份近似排除金融股。当前申万标签只作事后解释。

## 研究明细索引

| 文件前缀 | 阅读方法 |
|---|---|
| reconciled_orders、duplicate_rows、orders_compared | 去重与推定、原始重复行、不要求股数相同的逐笔匹配。left_only 为回放独有，right_only 为重建独有 |
| replay_equity、closed_positions、open_positions、replay_actions | 回放每日账户和已实现、未实现损益及分红送转。回放净权益取 eq |
| account_bridge、stock_contribution、industry_contribution、sector_weights | 按年与分证券的损益拆分，已包括期末浮盈亏。peak_to_trough 取 2024-05-13 收盘至 2024-09-13 收盘 |
| coverage、funnel、monthly_top10、position_match、rank_match | 公告可用性、门槛依次通过数、调仓候选与持仓重合。持仓还受保护仓及可交易性影响 |
| experiments、performance、by_year、by_month、paths_* | 正式方案表现和同期指数、ETF。价格指数不计息，ETF 以分红再投资估算，未扣买卖费用 |
| factor_ic、ic_months、factor_liquidity | 每月横截面 Spearman 秩相关、五分组及受阻退出数。high_div 是分红股前 10%。q5 减 q1 为强减弱，低 PE、低 PEG 和小市值方向取反。首期含起始日到下一月初的短期，末期无下一月行情故排除。停牌时按可得估值，high_div_exit_clear 另去掉退出受阻样本 |
| gate_months、gate_summary | 固定其他条件，合格与不合格两组下一月收益差。部分条件可比较月份极少，不能仅凭区间大小得出结论 |
| gate_combinations、shapley | 固定分红池、正 PE 与股息率排序，列举 5 个门槛的 32 种组合，等价平均全部 120 个加入顺序。贡献含替补、现金比例和成本效应 |
| priority_controls、priority_summary | 每个随机种子给每只股票一个固定优先级，保留筛选与交易约束。400 个种子只作排序对照，非独立市场样本 |
| paired_tests、later_starts、style | 配对的 3 个月循环分块重抽，10,000 次。不同起点为同一路径截取。市场、红利和市值风格代理回归使用 5 阶 HAC 标准误，不把截距视为可持续超额收益 |
| dual_*、diagnostic_exposure | 归母门槛、单月和单股影响。dual_attribution 指只加归母，dual_wide 指同时补位。diagnostic_exposure 按前一日收盘仓位把两者缩放至较低水平，作为解释性诊断 |
| sensitivity、fixed_roster、participation、exit_* | 固定费率以外的 888 组压力测试、沿用月首名单的卖出对照、交易占比和月中退出。冻结名单使用原持仓，不能单独作为可执行策略 |
| native_checks、checks.json | 引擎与验证账本对比。按同日、同代码、同方向核对数量、成交价、佣金、税，再核对现金和总权益。全区间有效运行含重复验证，去重后 75 个方案乘两段历史。两个计算路径共用选股逻辑与行情 |

## 本地复核方式

需要本次研究所用的 QuantRadar2 运行环境、BulletTrade 0.10.0 及原始 QMT 数据。归档不带全市场数据库。重新读取已更新的 QMT 时应指定新的 QR_DIV_CASE 目录，避免混用旧数据。报告正文是本次冻结研究，数据变化需要重审文字。以下命令在含 scripts 和 tests 的目录下执行，环境变量指向本机资源。

```powershell
$env:QR_ROOT = '本机的 QuantRadar2 完整运行目录'
$env:QR_REFERENCE = '高息低估成长-交易记录.csv 的绝对路径'
$env:QR_DIV_CASE = Join-Path (Get-Location) 'var/dividend-growth-new'
$env:PYTHONPATH = (Join-Path $env:QR_ROOT 'backend') + ';' + $env:QR_ROOT
$env:PYTHONUTF8 = '1'
$env:QR_JOBS = '4'
$pythonPath = Join-Path $env:QR_ROOT '.venv-v2/Scripts/python.exe'
foreach ($step in 'prepare','market','panel','sectors','reconcile','snapshot','complete','ledger','audit_stats','factors','interactions','stress','verify') {
  & $pythonPath -B -X utf8 "scripts/dividend_growth/$step.py"
  if ($LASTEXITCODE -ne 0) { throw $step }
}
& $pythonPath -B -m pytest -q tests/v2/test_dividend_growth.py
& $pythonPath -B scripts/dividend_growth/build_report.py
& $pythonPath -B scripts/dividend_growth/check_reader.py
& $pythonPath -B scripts/dividend_growth/build_report.py --bundle
```

冻结数据已在本机时，verify.py 可单独重审账本和哈希。prepare 至 snapshot 只用于准备新的本地研究快照。本研究的原生选股通过财务扩展字段读取冻结快照，不能把 strategy.py 单独粘贴到空白环境运行。回放脚本包含历史订单，仅作对账用。预留的本地研究文件中含 pickle，请仅加载自己生成的可信缓存。
