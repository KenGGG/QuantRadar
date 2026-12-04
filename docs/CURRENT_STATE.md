# 当前状态

- 本地 main 为正式开发基准。KiT 七指数页面提供三个评估窗口的预测明细、账户流水和汇总。

- 本地工作台 API 使用 7242，Vite 开发服务使用 5174，数据服务默认使用 58621。
- 两篇 HMM 研报覆盖 592 个原文目标。正式验收记录有 1088 个已审计或列明资格的账户。严格数值复现仍缺作者原始数据和口径。
- 全市场 ETF 原策略已导入。分钟预准备和历史基金主表尚未就绪，当前没有该策略的回测结果。
- 小盘三正结果及限制见 [评估报告](research/small-three-positive-evaluation/REPORT.md)。
- 工作台编辑器按需加载。大型调度配置由 SQLite 引用同级 `run-inputs` 中的校验对象。7242 正式服务已切换到压缩库；部署备份位于 `var/quantradar2/backups/deployment-20261129-150343`。
- 其他研究事实、运行标识及历次验收证据见 [完整状态存档](archive/CURRENT_STATE-before-platform-maintenance.md)。
