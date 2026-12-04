# Breaking Bad Trends 方法复现

## 期刊版与公式审核

期刊版 80(1), 84–98。已下载作者在 Duke 公开的 1,361,001 字节排版 PDF，SHA-256 为 3fef67e171ab0368cd8a1937bdc53680c067c3a8b18d4b85c3bb7ff45fba7b1c。以 Poppler 渲染 PDF 第 13 页并肉眼核对 Appendix C。式 (8) 和 (9) 均印为负号，式 (10) 的两个条件均值都以合并牛熊状态的平方收益均值为分母。正文对反弹项方向的描述与印刷式 (9) 相反。主结果逐字遵循印刷公式，另给单独的仅变更反弹符号的正文方向敏感性。没有作者确认的勘误，也没有根据收益选择符号。[作者公开期刊版](https://people.duke.edu/~charvey/Research/Published_Papers/P167_Breaking_bad_trends.pdf)

## 原始数据边界

原文的 43 个市场是 Barchart 月度期货超额收益，按真实合约滚动构造。期刊、作者公开文稿、SSRN 和题名检索未定位同版的原始回测面板或代码。Barchart 官方历史查询属于订阅 API，且通用 nearest 查询未证明等同于论文到期月月初滚动。严格数值复现仍需要有授权的同版 43 市场面板、月度超额收益构造与合约滚动口径。 [原论文](https://doi.org/10.1080/0015198X.2023.2270084) · [Barchart 历史接口说明](https://www.barchart.com/ondemand/faq)

可执行结果只使用 QuantRadar 已冻结的 Yahoo SPX、NDX 价格指数和公开 FRED TB3MS。按月末价格算收益，减去滞后两个月的年化贴现率除以 1,200 作为现金近似。选择两个月滞后为避免假设当月月均利率在月底已经发布。价格指数不含股息，没有期货展期、三资产类组合或期刊使用的资金成本。NDX 也不属于原论文资产宇宙。这些运行用于核验公式和识别口径敏感性。 [FRED TB3MS](https://fred.stlouisfed.org/series/TB3MS) · [Yahoo SPX](https://finance.yahoo.com/quote/%5EGSPC/history/) · [Yahoo NDX](https://finance.yahoo.com/quote/%5ENDX/history/)

## 已执行方法和结果

12/1 用于 Figure 1–3 同期频率诊断，12/2 用于主要动态混合，12/1 动态属于附录敏感性。静态对照使用 1、3、12 月及三者等权。所有头寸由当月以前的月数据决定。动态每状态至少 12 个历史结果，首次满足后以该月份为锚每 30 个月扩展重估，裁剪到 [0,1]。首次更新锚点属于实现约定，估计分母为零的月份不建立动态仓位。报告提供未缩放收益、固定样本事后 10% 波动缩放，以及按当时的四状态归因。全部为无交易成本的模型收益。

在 1990–2022 年，代理的 66 个完整资产年及 33 个同期组合年度点均已生成。以两指数等权 12 月静态策略的月收益先统一缩放至年化 10% 波动，再按年复合，并排除 2020，回归斜率为每增加一个年度分歧月对应 −4.56 个百分点，R² 为 0.371。该估计使用两个股票指数，与原文 Figure 2 的 43 市场组合在数据和范围上不同。

按印刷动态策略可参与的相同月份比较 12/2，数字为年化算术超额和 Sharpe。

| 代理 | 匹配月数 | 静态 12 月 | 期刊印刷动态 | 仅改反弹符号 |
|---|---:|---:|---:|---:|
| SPX | 396 | 5.44% / 0.364 | 1.65% / 0.110 | 1.86% / 0.124 |
| NDX | 241 | 7.39% / 0.399 | 7.97% / 0.443 | 8.65% / 0.482 |

SPX 动态在代理中明显弱于慢速。NDX 有小幅改善，但符合暖机的比较期更短。符号改变也会改变结果，例如 NDX 的 2009–2019 年化超额从 7.99% 变为 14.96%。这些是机制、暖机和口径敏感性的结果，原文跨资产组合与报告表格的数值复现仍待原始数据。

## 复跑和证据

从仓库根目录运行：

```powershell
.venv-v2/Scripts/python.exe docs/research/qdii-timing/paper-reproduction/bbt/replay.py --output var/bbt-method-replay
```

两次独立输出目录重放，七份结果逐字节一致。8 项真实数据前缀检查、更新间隔、四状态最低样本、重估时序和分解加总断言均通过。所有输出保留了持有月和分支，完整估计保存历史样本数及裁剪前后的权重。默认结果包括 [逐月头寸与收益](results/monthly.csv.gz)、[匹配样本](results/matched-metrics.csv)、[混合权重](results/fit-weights.csv)、[分歧频率](results/asset-years.csv)、[组合年度点](results/proxy-portfolio-years.csv) 和 [输入摘要](results/manifest.json)。

## 原始面板接入

已另加 panel.py 接入 vetted 原始月度输入。CSV 字段为 month、asset、asset_class、excess_return，收益采用小数。类别为 equity、bond、commodity。输入应有 11、8、24 个市场、各市场连续月份以及 2022-12 结束日。该入口生成逐市场及等资产类组合账本、双公式分支、转折归因、年度频率回归和绩效。需独立核对每个市场的身份、样本起点和滚动构造；结构校验本身不能证明原始来源。重复代理序列构造的 43 路由冒烟通过了三类聚合和归因恒等式，未纳入研究结果。原始面板取得后执行：

```powershell
.venv-v2/Scripts/python.exe docs/research/qdii-timing/paper-reproduction/bbt/panel.py <panel.csv> <output-directory>
```

原始面板复算后，用 `reconcile.py <output-directory> <comparison.csv>` 逐项对照锁定的图 1–4 和表 E.1 公布值、原单位差值与显示精度容差。数值吻合只表示该格落在容差内，数据来源须独立核验。月度收益面板无法重建合约滚动导致的换手，当前表 E.1 换手格明确标记为缺失。43 路机械测试完成了 17 个对照格的生成，包括两格缺失。机械测试的输入和对照表留在 var，属于接口测试。

接入器按期刊附录 A 的 43 个市场逐一校验固定键、资产类、首月、连续性和 2022-12 终点。供应商字段需要先明确映射到 universe.csv 中的键。使用附录 A 日期形状构造的机械测试，从预热及完整年度规则独立得到 1,258 个资产年，其中 2009–2019 为 466 个，其余为 792 个，与图 1 和图 3 样本数一致。这是样本边界复核，尚未验证原始收益、转折频率和绩效。错误市场键、起始月和提前结束的面板均被拒绝。 [期刊附录 A](https://people.duke.edu/~charvey/Research/Published_Papers/P167_Breaking_bad_trends.pdf)

面板结果另列 target_turnover_annual，即逐市场的组合目标权重变化绝对值加总再年化，涵盖市场纳入或剔除和资产类内权重变化。首月建仓不计，实际合约展期及持仓漂移不在该指标内。因此对账仍将期刊换手列为缺失。以附录日期形状的机械输入验证了计算路径。
