# 数据口径与固定基准

## 论文复现数据

| 对象 | 原始口径 | 下一阶段取数与证据等级 |
|---|---|---|
| Momentum Turning Points (JFE 2023) | 美国市场主实验使用 Kenneth French 月频 Mkt−RF，主表静态对照的评价区间为 1969-01 至 2018-12。其他部分需要按作者材料分别冻结 | 优先使用作者 2023-05-16 发布的 Mendeley v1 数据和程序，DOI 10.17632/k59vgvhhkg.1，页面标注 CC BY 4.0。锁定文件版本及哈希，读 Read Me 和许可范围，先执行作者路径，再独立复算。若须用 French 公开数据补齐，优先核对接近论文时间的 FIZ 历史数据切片，和作者数据分轨记录 |
| Breaking Bad Trends (FAJ 2024) | 附录 A 使用 43 个 Barchart 期货市场的月收益，11 股票、8 债券、24 商品。1990–2022 为评价段，早期可用数据用于预热。近月合约于到期月月初展期 | 先确认作者复现包或授权可取得的合约与月份。数据来源、展期、可用日、市场集合和缺失必须逐列对齐。若原面板缺失，公开替代数据只能做方法复算与近似证据，不能作为原表重现。先完成已具原数据的 JFE 部分 |
| 已冻结 QuantRadar | Yahoo 标普 500 与纳斯达克 100 日收盘，分别 24,830 / 10,355 行，至 2026-11-05。已具 513500 和 513100 复权交易数据，但旧研究仍缺点时盘口与溢价 | 现有指数价格不能替代 Mkt−RF、含股息总收益、期货超额收益或 43 市场面板。只供未来指数移植与 ETF 验证使用，保持其哈希与旧研究冻结 |

French 自 2025 年 1 月发布起将美国研究收益切换至 CRSP CIZ。使用现行下载时需披露与论文数据时代差异；可查档案切片。直接拿 ^GSPC、^NDX 价格收益减某个利率也无法复原市场因子或期货展期收益。应记录下载 URL、版本或 vintage、哈希、单位、月末定义、温启动长度、原样本覆盖、现金和展期规则，并保存逐月差异。[JFE 正式文稿](https://people.duke.edu/~charvey/Research/Published_Papers/P158_Momentum_turning_points.pdf) · [作者复现包](https://data.mendeley.com/datasets/k59vgvhhkg/1) · [French 档案](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/Data_Library/f-f_factors_archive.html) · [FAJ 正式文稿](https://people.duke.edu/~charvey/Research/Published_Papers/P167_Breaking_bad_trends.pdf)

## Faber 固定基准

建议锁定作者 2013 更新版。按月末含股息总收益序列计算含本月的 10 月简单移动均线，收盘超过均线持有，低于均线转现金。相等时维持上期仓位作为显式项目约定，首次有效比较前作为预热。论文计价在信号当日收盘，现金以 90 天短期国债估计，无税费佣金滑点。作者 2007 刊版现金使用 90 天商业票据，切勿和 2013 口径混用。2013 更新版的 1901–2012 标普总收益数据来自 Global Financial Data，早期为其重建系列。若没有该版本及现金序列，只做固定公式基准并分列数据差异。交易可实现性版另使用信号后首个可交易时点。市场指数层后续可另作无股息价格代理，但必须明确标签。 [Faber 2013 作者版](https://mebfaber.com/wp-content/uploads/2016/05/SSRN-id962461.pdf) · [2007 刊版全文副本](https://wpstaq-ap-southeast-2-media.s3.amazonaws.com/smart-retirement/wp-content/uploads/media/2015/06/200-day-A-Quantative-Approach-To-Tactical-Asset-Allocation-Faber.pdf)

## 时间序列动量固定基准

保留两个明确命名的对照。其一是论文自身 SLOW，使用各论文明示的月频 12 月超额收益定义和符号，权重应用到下一月。其二是 Moskowitz、Ooi、Pedersen 2012 JFE 的 TSMOM12/1，按标的过去 12 月自身超额收益符号设定下一月多空头寸，每标的用 40% 除以前置年化波动率定仓，再跨标的平均。原文日频指数加权波动率中心为 60 日并用 261 年化。AQR 的公开原论文数据为使用 58 标的构造的因子结果，可核对聚合层面，不能替代逐标的输入、期货/远期口径或原始合约。单指数可另报告无波动缩放的月频符号基准，纯多头映射留在后续 ETF 阶段。[MOP 正式论文](https://fairmodel.econ.yale.edu/ec439/mosk.pdf) · [AQR 作者团队数据说明](https://www.aqr.com/Insights/Datasets/Time-Series-Momentum-Original-Paper-Data)

本次为版本核验与任务设定。没有获取或验收新原始数据，也没有运行回测。
