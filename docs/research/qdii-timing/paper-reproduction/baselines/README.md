# 固定基准复算

## 可复现范围

- Faber 基准固定采用作者 2013 版的月末 10 月 SMA。在月末比较累计总收益水平和包含本月的 10 月均值，同月收盘生成仓位，下一月承担对应收益。相等保留原仓位是本项目约定。论文使用 GFD 的历史含股息标普序列及 90 天国库券。本地无法确认该原始数据和版本，因而使用作者 MTP 资料包中的 202204 CRSP 月频 Mkt−RF 加 RF 作为美国广义股票总收益代理，现金用同文件一月期 RF。该结果复算规则，不是原表数值复制。单独执行 Yahoo SPX 和 NDX 的零现金收益价格代理对照。所有固定对照省略摩擦。 [Faber 作者稿](https://mebfaber.com/wp-content/uploads/2016/05/SSRN-id962461.pdf)
- 论文原生 SLOW 基准采用前 12 个月月度超额收益算术平均的符号，下一月生效，单位风险敞口。它与 MOP 的 58 个期货和远期标的等权风险缩放因子分别报告。Yahoo 对照中的零现金定义也令其信号成为月度价格收益的 12 月算术均值。
- MOP 原论文因子使用各合约前 12 个月超额收益方向，以下月持有及40% 除以逐合约前置年化波动定仓，再在可用资产之间等权平均。AQR 原始公开工作簿只含总因子及股票、货币、债券和商品四个因子，不能据此独立重建逐合约选择、滚动、风险缩放及原论文回归。基准直接复算官方已发布因子的统计量，并核对论文称约 12% 年化波动的文字。 [MOP 正式论文](https://fairmodel.econ.yale.edu/ec439/mosk.pdf) · [AQR 原论文因子](https://www.aqr.com/Insights/Datasets/Time-Series-Momentum-Original-Paper-Data)

## 输出

| 数据 | 规则 | 年化复合收益 | 最大回撤 |
|---|---|---:|---:|
| 1969–2018 作者资料包广义美股 | 持有 | 9.72% | 50.39% |
| 同上 | Faber 10 月 SMA | 10.05% | 24.38% |
| 同上 | 论文 SLOW 单位超额收益 | 5.35% | 43.43% |
| 1985–2009 AQR 原论文因子 | 全资产 TSMOM | 17.60% | 15.23% |

AQR 输出覆盖连续 300 个月。全资产因子的年化算术收益 17.08%，年化波动 12.33%，与原文的约 12% 相符。复合净值以已发布超额收益序列为输入，属于超额收益累积曲线。Faber 2013 Figure 7 的原始标普/择时年化为 9.32%/10.18%，回撤 83.46%/50.29%，其 1901–2012 样本、标的和现金定义均和本地广义美股代理不同。相近的 10.05% 和 10.18% 不构成原表复现。

复跑从项目根目录执行 `.venv-v2/Scripts/python.exe docs/research/qdii-timing/paper-reproduction/baselines/run.py`。若工作簿未随提交附带，从 [官方下载地址](https://www.aqr.com/-/media/AQR/Documents/Insights/Data-Sets/Time-Series-Momentum-Original-Paper-Data.xlsx) 放回同目录为 `aqr-original.xlsx`，并核对 `input-sha256.json`。冻结公开因子工作簿用于本地复核，保留其版权信息。

[指标](metrics.csv) · [输入摘要](input-sha256.json)
