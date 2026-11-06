# Momentum Turning Points 复现规格

## 版本和原始材料

Christian L. Goulding、Campbell R. Harvey、Michele G. Mazzoleni，Journal of Financial Economics 149(3)，2023 年 9 月，378–406，DOI 10.1016/j.jfineco.2023.05.007。以作者在 Duke 公开的期刊版和论文指定的作者复现包为准。2023-05-23 的 SSRN 版包含 Internet Appendix，可用于核对推导及备选策略。正文与预印本编号不同，记录验收表号时注明版本。[期刊版 PDF](https://people.duke.edu/~charvey/Research/Published_Papers/P158_Momentum_turning_points.pdf) · [SSRN 及附录](https://doi.org/10.2139/ssrn.3489539)

期刊版 Data availability 明确指向 Mendeley Data v1，DOI 10.17632/k59vgvhhkg.1。该页面显示 CC BY 4.0，提供数据及程序，指定从 Read Me.txt 开始。已取得公开归档并核对九个成员的 SHA-256，后续按原包运行。公开 Kenneth French 月频因子可作为独立交叉核验，但实时下载的修订版未必等于作者版本。[作者复现包](https://data.mendeley.com/datasets/k59vgvhhkg/1) · [Kenneth French Data Library](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html)

## 信号与时间

原样本为美国市值加权股票市场月度超额收益 Mkt-RF。月末 t，用最近 12 个已结束月份超额收益的算术平均作为 SLOW，刚结束一个月超额收益作为 FAST。非负为 +1，负为 −1。下月收益等于月末权重乘以下月市场超额收益。保留空头和零仓位，不映射成长仓 ETF。两信号相同为 Bull (++), Bear (--)，分歧为 Correction (+−), Rebound (−+)。状态指可观察的动量配置，不用后验峰谷。静态混合权重 w(a)=(1−a)×SLOW+a×FAST，固定 a=0、1/4、1/2、3/4、1。Market 对照恒为 +1。

DYN 保持同向状态的 ±1。分歧状态用式 (32)、(33) 的样本条件矩和频率计算速度，截断到 [0,1]，随后以固定速度跑对应窗口。训练统一从 1926-07 开始，到对应评估期前一个月为止。每个训练观测必须按下一月已实现收益归属，防止首个评估月泄漏。OPT 是评估窗口上事后最大 Sharpe 的上界，作为对照。不得用于决策。

记 D = E[r_next|Bull]P(Bull)−E[r_next|Bear]P(Bear)。期刊版印刷式 (32)/(33) 使用 E[r_next²|Bull 或 Bear]P(Bull 或 Bear) 乘分歧状态条件一阶矩与二阶矩的比值，再除以 D，分别在 1/2 基准内减/加。已渲染期刊 PDF 第 398 页核对，Bu 和 Be 在式中上下叠排，纯文本提取会遗漏 Be。作者代码与原式均合并 Bull 和 Bear，但实现对频率取整至三位小数，对速度取整至两位后截断。两条复算轨分别保留原代码取整和原式不取整。表 6 的一处文字例子也将 1983-12 截止对应的首个评估月写成 1981-07，按表格行 1984-01 和作者程序核对。

## 验收顺序

1. 图 1–2 和表 2。1969-01 至 2018-12，600 个月，使用此前 12 个月作为预热。逐月输出状态、双信号和下月收益。表 2 六个列的年化算术收益为 5.91%、6.46%、6.17%、5.88%、5.59%、5.30%，Sharpe 为 0.38、0.41、0.48、0.51、0.44、0.34。核对波动、仓位、回归 alpha/beta、t 统计量、回撤和平均收益/绝对回撤口径。
2. 表 3–4。复现状态贡献及 beta/alpha 的市场择时和波动择时分解。用原程序确认条件方差、频率加权、年化和显著性估计口径。
3. 表 6。八个固定训练截止为 1968、1973、1978、1983、1988、1993、1998、2003 年末，评估均到 2018-12。首行 DYN 0.524，OPT 0.570，效率 0.920；末行 DYN 0.611，OPT 0.621，效率 0.984。比较速度、Sharpe、OPT 和效率，以发表精度报误差。图 7–9 作为可视化复核。
4. 宏观表 1、国际市场表 7 和附录扩展按作者包可用性验收。缺少原数据、许可或原统计估计器时标明对应目标的复现级别。Yahoo SPX/NDX 价格指数只能用作后续迁移实验。

运行记录和误差对照见 [MTP 复现结果](mtp/REPORT.md)。
