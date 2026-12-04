# 研报复现工作区

正式地址：http://127.0.0.1:7242/?section=reproduction 。Kronos详情：http://127.0.0.1:7242/?section=reproduction&report=kronos-a-share-timing 。

## 页面结构

入口只显示登记的研报列表、机构/日期/范围、原文收益、本地主结果和执行状态。点击“查看复现结果与逐步对照”后进入详情；返回、浏览器前进后退和刷新深链接均受支持。

详情默认逐步对照。桌面左侧陈述原报告每一步、依据页码及披露程度，右侧展示本地操作、实际产物、差异、可能影响和证据。手机按“原报告→本地”上下排列。可筛选差异并展开每步证据，月度搜参可选择测试月份查看全部48组评分、成熟样本数及胜出规则。

修正后“全部版本结果”保留9个修正版/诊断版本与4个旧随机协议归档版本；新增“随机修正与5组seed”展示已确认缺陷、全区间一致性验证、朴素基线和全部预设seed结果。“预测、回测与训练明细”保留原有训练损失、验证选模、逐日预测、净值、成交、成本、PDF和ZIP下载。

## 状态含义

- 主要方法一致：本地主要参数与公开方法相符，不代表逐点预测或收益已重现。
- 已确认口径差异：范围、数据来源或明确实现与报告有差异。
- 原文未披露 / 本地约定：无法从公开原文确定，明确记录本地选择。
- 最终结果不一致：比较的是同名主要策略的区间收益，不混用固定版与滚动版或区间/年化指标。
- 已确认工程问题 / 已修正并验证：仅用于有冻结文件或控制实验支持的具体缺陷，收益归因另行判断。
- 本地执行证据已核验：表示记录、截止日、权重或账本通过本地核对，与“复现成功”分别判断。

已通过冻结输出配对确认任务名/分批影响随机预测的工程缺陷，新增第11个随机性对照步骤；其预测差异来源标记为已确认。完整收益差距的单项因果贡献仍未确认，不能把全部收益变化归于旧12次信号翻转。既不把未知项包装成程序错误，也不把账本通过包装成研报结论成立。

## 新研报统一登记

内置目录为 `backend/quantradar2/report_catalog.json`。后续研报可登记在 `var/quantradar2/report-reproduction/catalog.json`，格式为JSON数组；请求时合并读取，无需为每篇增加列表或详情页面。相同ID的本地登记覆盖内置元数据，ID须为小写字母、数字或短横线。

每篇至少提供id/title；建议填写institution、published_date、scope、source_url、reported_return、primary_variant与steps。每个步骤须有唯一id、title和original文本数组；可附pages、disclosure、local、status、difference、impact、evidence、verified。没有产物时保持待复现，收益显示空值，不能填演示收益。

每篇默认独立产物目录为 `var/report-reproduction/reports/<id>`；也可在evidence_directory中填写相对var的路径，禁止逃逸到var之外。标准result.json包含variants，每个版本具有id/label、accounts中的summary（cost_bps_each_side、total_return、max_drawdown等）及可选metrics。full_pipeline_executed只在实际流程完成后设为true。通用界面可显示步骤与版本汇总；模型特有的预测/训练明细需要相应适配器。

Kronos使用adapter=kronos，读取既有冻结实验及完整微调证据，不改写训练权重或预测文件。该适配器对应本次既有Kronos实验；其他协议不得指向它冒用旧结果。登记研报不会自动训练模型，也不会自动宣布复现成功。

## 接口与部署

- GET /api/v2/report-reproduction：目录与实际主要结果摘要。
- GET /api/v2/report-reproduction/reports/<id>：原文步骤、本地证据、差异、全部版本摘要及月度评分。
- 既有 /api/v2/report-reproduction/kronos、/source、/export保持兼容。

所有新目录/详情接口只读，访问页面不启动模型训练或回测。来源、产物与结论分别保留，报告文件本身不是执行指令。

本次7242的404根因为旧后端进程未加载新路由，而静态前端已更新。已在确认无活跃回测/研究后，使用scripts/v2_restart_api.ps1核对PID创建时间和启动命令，仅更新正式API；QMT与数据网关未停止。没有用7243地址掩盖正式7242的问题。

## 验收证据

本次修正后端完整211项测试及生产构建通过。真实7242接口返回200；桌面左右分栏、手机上下布局/无横向溢出、报告列表搜索、步骤筛选、48组评分、返回/前进/刷新深链接通过；原有预测/账户数值、成本切换、PDF哈希及ZIP CRC检查通过。页面验收使用实际文件与服务，没有模拟结果或数据写入。

命令：

```powershell
$env:PYTHONPATH='backend'
.venv-v2/Scripts/python.exe -m pytest tests/v2 -q --basetemp var/pytest-report-delivery
.venv-v2/Scripts/python.exe scripts/v2_report_reproduction_browser.py --url http://127.0.0.1:7242
.venv-v2/Scripts/python.exe scripts/v2_kronos_browser_check.py --url http://127.0.0.1:7242
```

证据：var/report-reproduction/browser/result.json及桌面/手机截图；var/kronos/browser-acceptance/result.json。真实Kronos结果仍见docs/KRONOS_REPRODUCTION.md和docs/KRONOS_FULL_REPRODUCTION.json。
