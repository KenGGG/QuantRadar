# Momentum Turning Points 独立复算

作者原档 Mendeley v1，CC BY 4.0，DOI 10.17632/k59vgvhhkg.1。ZIP SHA-256 为 67a6741e28e9dfad8bbd4e61b62131714a5c56189d216b6edf41776b6a6db008。九个成员均与公开目录 SHA-256 一致。独立脚本读取 ZIP，不需要安装作者 Jupyter 环境。取 1969-01 至 2018-12 的 600 个月做美国主样本，按当月收益发生前可知的月度市场超额收益计算状态。24 项反事实未来数据扰动均通过。16 份输出二次运行逐字节一致。[作者数据与代码](https://data.mendeley.com/datasets/k59vgvhhkg/1)

## 实际复算

- 作者 notebook 已保存表格的 600 个数值单元格中，595 个达到原显示精度。表 1、2、3A/B、4、5、6、8、9 和附录 C.1 均逐格匹配。表 7 的 Bull 行有五处差异，最大 0.4 个百分点。复算 Bull 样本数 290。该差异未归因为特定原因，也未强行调整数据或规则。
- 正文表 2 的年化收益、波动、Sharpe 和最大回撤对齐。FAST 年化 alpha 与两个收益/回撤比单元格各偏 0.01。作者 notebook 保存输出支持复算值。市场、SLOW、MED、FAST 的 Sharpe 分别约 0.38、0.41、0.51、0.34。MED 在两种信号分歧时归零仓位，最大回撤 −34.43%，市场为 −54.36%。
- 表 3A 保留全精度贡献和分项加总。表 3B 期刊版采用状态分项收益与总收益协方差，作者 notebook 用频率乘状态内样本方差。独立脚本分别保留，两者不能视为同一数值口径。
- 表 6 用作者实现重算八个 DYN/OPT 窗口，40 个已保存单元格全部匹配。期刊显示值与作者保存值存在轻微不同，见 paper_differences.csv。按复算未四舍五入结果换算为期刊精度，DYN/OPT Sharpe 最多偏 0.001、速度最多偏 0.01、效率最多偏 0.002。首行 DYN 0.524392，OPT 0.569612，效率 0.920613。末行 DYN 0.610755，OPT 0.621264，效率 0.983084。
- 期刊公式 (32) 和 (33) 采用 Bull 或 Bear 的二阶矩。已直接核对第 398 页渲染，PDF 纯文本提取遗失上下叠排中的 Bear。原作者实现还把训练期频率和速度取整，另保留不取整轨。OPT 是期内事后网格上界。
- 国际样本 20 个市场，表 8、9 复算分别匹配 80、160 个 notebook 单元格。MOP 附录基准复算 Sharpe 0.36，MED 为 0.51，MED 相对 MOP 的年化 alpha 为 3.14%。这是作者对美国市场因子的 MOP 对照，独立于 MOP 原始跨资产论文组合。
- 本轮生成图 1 的状态频率、条件收益、波动和偏度数据。没有重绘全部理论图形或复算 C.1 之外的附录，未进行 Yahoo 指数迁移和 ETF 成交适配。

运行命令为 `.venv-v2/Scripts/python.exe docs/research/qdii-timing/paper-reproduction/mtp/replicate.py`。

[期刊版 PDF](https://people.duke.edu/~charvey/Research/Published_Papers/P158_Momentum_turning_points.pdf) · [作者数值对照](results/author_differences.csv) · [期刊表 2/6 对照](results/paper_differences.csv) · [审计](results/audit.json) · [独立代码](replicate.py)
