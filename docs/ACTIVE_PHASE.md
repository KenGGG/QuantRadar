# 白马冷热切换 · 投资建议群盘后接入

**Milestone** WHITE_HORSE_GROUP_DELIVERY

**Goal** PHONE_PAPER_CLOSE

**Status** PASSED · Milestone COMPLETE

PHONE_PAPER_CLOSE 通过。主机和局域网 7243 的 `/after-close` 提供相同的单次触发与回执查看功能。网页只接受同源、当日表单，不接受地址、密钥、标的或消息文本。两个实际入口均返回 200，五种宽度的浏览器检查及 242 项测试通过。手机宽度使用浏览器模拟，未在实体手机上复核。

本里程碑交付单次接入。当前会话不能创建自动化任务，每日无人值守运行未启用。原有 17:00 检查仅抽查数据，不运行策略或推送。没有其他排队目标。

FEISHU_GROUP_DELIVERY 通过。用户指定的「投资建议」群自定义机器人已绑定。2026-12-29 17:51:07 飞书返回 code 0，仅投递一条模拟仓缺数预警。60 项测试通过，验证了明确失败、结果未知、进程中断及重复提交。

VERIFIED_PAPER_CLOSE 通过。固定修订的大 QMT 单次模拟覆盖 1,265 个交易日，核对 63 次选股及持仓连续性。2026-12-29 的 242 只候选有 241 只财务指标完整，本次仅生成数据预警。34 项测试通过。

## 已完成的里程碑

# 飞书群模拟仓演示

**Milestone** GROUP_PAPER_PREVIEW

**Goal** SIMULATED_GROUP_MESSAGES

**Status** PASSED · Milestone COMPLETE

按用户指定的单个飞书群设计[消息预览](../scripts/after_close/preview.html)。历史模拟仓用 2026-05-28 至 06-01 的持仓和成交展示月末预案与模拟结果，另有独立数据预警。23 项测试及五种浏览器宽度验证通过。未绑定实际群、未发消息、未接券商、未启用提醒任务。没有排队目标。

## 已完成的里程碑

# 家庭工作台与盘后策略研究

**Milestone** HOME_WORKBENCH_AND_DAILY_SIGNALS

**Goal** AFTER_CLOSE_DESIGN

**Status** PASSED · Milestone COMPLETE

AFTER_CLOSE_DESIGN 已完成。[研究说明](../scripts/after_close/README.md)和 7243 的 /after-close 静态预览提供盘后检查、月度预选、开盘复核和飞书接入建议。1,264 个交易日共 63 次选股，前六复核一致，模拟成交 110 笔买入和 105 笔卖出。22 项相关测试通过，冻结回放重复输出一致。未新增提醒任务、发送消息、读取实盘账户或下单。没有排队目标。

HOME_WORKBENCH 已完成。家庭网络 HTTPS 入口已切换为免登录完整版，保留网段与浏览器同源检查。10 项测试通过，临时库完成策略和回测写入流程，真实入口通过研究预检，模拟异机首页在五种宽度下打开编辑器。未在实体手机上复核。

## 已完成的里程碑

# QuantRadar2 局域网与手机访问

**Milestone** LAN_ACCESS

**Goal** LOCAL_FULL_WORKBENCH

**Status** PASSED · Milestone COMPLETE

主机通过两个 7243 地址打开首页均跳转至 7242 完整版。家庭网络其他设备通过 HTTPS 只读入口免登录，保留网段、跨站和写入限制。Windows 已放行以太网同网段 TCP 7243。匿名首页返回 200，390 像素 Edge 从外站点击链接直接加载策略列表。本机 HTTP 127.0.0.1:7243 与局域网 HTTPS 入口均配置 Windows 开机延迟 30 秒和登录触发，两个任务分别重启验证通过。未在实体手机上复核。

## 已完成的里程碑

# 高息低估成长 · QuantRadar 交易复核与因子检验

**Milestone** DIVIDEND_GROWTH_EVIDENCE

**Goal** REPLAY_AND_FACTOR_TESTS

**Status** PASSED · Milestone COMPLETE

2026-12-28，QuantRadar2 离线引擎核对了 2021-10-15 至 2026-12-28 的高息低估成长交易。去重并标记两笔推定买入后，535 笔回放的累计收益、250 日年化和最大回撤与截图一致。独立信号在月首持仓中重合 555 / 608，未确认平台的完整选股和卖出实现。

已核验 75 个规则版本在两个区间的 150 组回测、888 组费税与执行延迟情景、32 种门槛组合、400 个随机排序和逐笔账本。归母利润与分红池补位的合并结果受股票仓位影响。研究脚本、因子口径、限制和复核说明见[高息低估成长](../scripts/dividend_growth/README.md)。本地 HTML、PDF 和数据包位于 var/dividend-growth-20261228/output。未改动原始流水、在线策略库或实盘配置。没有排队目标。

## 已完成里程碑

# QuantRadar2 Active Phase

Updated: 2026-10-13 (Asia/Shanghai).

**Milestone:** QUANTRADAR2_ETF_STRATEGY_EVIDENCE
**Goal:** ETF_BASELINES_AND_ROBUSTNESS_BACKTESTS
**Status:** COMPLETE

在真实 QuantRadar 应用中运行四只ETF买入持有、等权月度再平衡、简单25日动量、原策略参数/成本/起点对照，以及2025-12-08至2026-10-12的冻结规则后续区间。创建独立研究策略及任务，不修改原策略和已有运行。后续区间已存在于历史行情中，不能将本次回溯测试称为前瞻样本外。使用先准备后离线计算、固定50万元和沪深300基准，报告应用指标及实际数据覆盖。结果记录于docs/acceptance/quantradar2-etf-evidence。没有排队目标。

执行25组预先固定的对照，保留全部结果，不按结果调参或挑选最佳组合。成本压力2倍/3倍同时提高佣金与固定滑点；等权组为每月首个交易日恢复等权，简单动量每天开盘根据前25个交易日收盘涨幅选一只、无绝对现金过滤。原策略全区间结果先与已有740.3669%核对。六个基础对照统一2019-05-29之前不交易；参数扰动保留源码自身窗口预热逻辑，报告不同首笔交易日，后续区间独立50万元起步。

25组全部SUCCEEDED。原策略复跑8份CSV与历史任务逐字节一致；网页公式计算和全部交易日覆盖校验通过。全区间原策略年化37.24%，简单动量23.62%，等权19.44%；8组参数年化33.59%—41.08%；2/3倍成本年化33.89%/31.68%；2022起点33.08%。后续202交易日原策略累计26.94%、回撤23.98%，纳斯达克持有风险调整收益更好，不能只按累计收益判断。5项基线规则测试及真实浏览器列表/详情/指标/原修订不变检查通过。完整报告见[对照结果](acceptance/quantradar2-etf-evidence/RESULTS.md)。没有修改生产原策略、执行实盘交易或优化后重新挑选参数。里程碑完成，无排队目标。
