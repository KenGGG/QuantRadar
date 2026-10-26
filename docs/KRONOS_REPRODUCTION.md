# Kronos 本地复现

原文：中金公司《大模型系列（5）：大语言时序模型Kronos的A股择时应用》，2025-10-11。原始22页PDF位于 `var/kronos/source.pdf`，SHA256 `d0810f5dd0d63acbb4c6748171314d855b030acf224bcda96418a469e6a1fab5`。已核对第11、14、15、16页并渲染关键表格。

## 已执行结果

2025-01-01—2025-09-30，中证1000指数；184个信号时点、每个时点预测未来5个交易日，每个版本920行预测。实际预训练 Kronos-base，102310592参数，匹配base tokenizer。GPU RTX4070 SUPER 12GB；CUDA PyTorch2.11.0+cu128，FP32、禁用TF32。不是合成数据或示例收益。

| 本地版本 | 零成本收益 | 每边5bp收益 | 零成本最大回撤 | 已平仓交易 |
|---|---:|---:|---:|---:|
| 原始模型，400日/T0.6/p0.9/10轨迹 | 3.11% | 3.01% | 1.03% | 1 |
| 原始模型加月度搜参，未微调消融 | 24.74% | 22.09% | 14.86% | 21 |

指数同期27.15%。月度搜参有一笔期末未平仓，按收盘估值，未虚构平仓。研报33.9%对应微调加滚动系统，不是这里的未微调消融，不能声称复现成功或跑赢指数。

九个月各48组验证共432组分数已独立重算，4个成本账户现金/份额/费用/净值已独立核对。第5日价格Spearman：基础0.703724，滚动未微调0.880531；收益Spearman分别0.097076和0.047879。价格相关性高不等于收益预测有效。

## 运行

在仓库根目录的PowerShell执行：

```powershell
.venv-v2/Scripts/python.exe scripts/v2_kronos_install.py
# 仅在首次、空实验目录中准备输入；不要对已有实验重新prepare。
.venv-v2/Scripts/python.exe scripts/v2_kronos_reproduce.py prepare
$env:HF_HUB_OFFLINE='1'
var/kronos/venv/Scripts/python.exe scripts/v2_kronos_reproduce.py run --device cuda --rolling
.venv-v2/Scripts/python.exe scripts/v2_kronos_audit.py
.venv-v2/Scripts/python.exe scripts/v2_kronos_offline_check.py
```

安装隔离于 `var/kronos/venv`，不改应用 `.venv-v2`。安装器默认南京大学CUDA轮子镜像、清华PyPI、hf-mirror模型镜像。最高公开版本是base，large没有公开权重。模型/分词器固定修订及SHA256、源码固定提交和实际环境见结果包。源码所有文件已与固定提交档案逐字节核验。

相同输入/权重/代码/设备/环境下支持断点缓存；身份不一致时拒绝混用。首次准备后保留 `bars.csv` 等冻结文件，后续只运行run；新数据/代码实验先保留整个旧结果目录。完成结果在 `var/kronos/reproduction/result.json`，该目录含逐日预测、参数选择、每日账户及成交CSV；`code/` 保存经过哈希核验的实际推理源快照。

网页：只读验收服务 `http://127.0.0.1:7243/`，点击“研报复现”。后台worker关闭，不触发旧研究或回测队列。结果及ZIP接口为 `/api/v2/report-reproduction/kronos` 与 `/export`，完整原文PDF为 `/source`。原7242服务未重启。

## 微调数据边界

训练器 `scripts/v2_kronos_finetune.py --panel <manifest.json>` 已实现分词器→预测器、250+5窗口、10epochs、每epoch60000样本、有效batch30、AdamW等研报参数；微批次默认2，通过累积实现30。独立硬件测试实际完成两个组件各一次反向传播，但没有保存检查点，也未用于预测。硬件测试不是成分股训练完成证据。验证抽样6000及按验证loss选择checkpoint是原文未披露部分的实现约定。

完整成分股微调尚未执行。训练器需要带来源、复权说明、哈希和历史成员区间的面板清单，未获资格则拒绝用最新股票池冒充。原文未披露成员截面、随机种子、精确权重版本、退出具体时点和成本；本地第五持仓日收盘退出、零成本/每边5bp为明确假设。指数账户使用分数份额，不是可直接成交ETF或BulletTrade实盘账户。

QMT网关重试已恢复；2010—2024行情可读，但历史成员接口忽略日期，2014/2020/2024返回相同名单且含2021年上市股票。离线 qmt-parser 固定提交0862d09可直接读原始日线；最新池1000个文件均存在，1000个均已通过修正后的解析器。002605开头的64字节特殊元数据记录曾被误读为2041年行情；bridge0.2.0仅按精确标记跳过，原始DAT不被手工改写。与大QMT重叠3095条真实记录的OHLC及换算成交量误差均为0，成交额最大误差1元；额外162条QMT零量零额行单独保留，不冒充文件内成交记录。846只在训练和验证期分别至少255条记录；这不是全部交易日覆盖或历史股票池资格证明。股票raw volume、amount与网关样本比均为100；指数volume比为1、amount比100，价格有至多0.005四舍五入差。原始字段不直接冒充复权价或标准单位。

`Weight/sectorChange.txt`仅有000016/000300/000905且更新至2017-12-11，没有中证1000。完整微调缺口仍是可核验历史成员与复权面板。独立QMT原生只读诊断已准备；用户Escape中止桌面操作后未继续操作，未获得原生导出成功结果。现有网关未修改。

CPU/GPU实测4时点×10轨迹×400回看×5预测：GPU1.453秒，CPU54.141秒，约37.3倍。包含预处理与传输，单次硬件实验不是所有任务的承诺。CPU与GPU随机流不同，不能要求采样预测逐值一致；同设备固定种子GPU重跑与保存值误差为0。

## 验证

后端全套194通过；最后API变动针对9项复测通过；TypeScript/生产构建通过。真实Edge桌面/手机、两版本切换、成本切换、预测与账户数字、原文PDF哈希、ZIP内容/CRC/输入哈希检查通过。证据位于 `var/kronos/browser-acceptance`、`independent-audit.json`、`hardware-benchmark.json`、`offline-inspection`。没有订单、推送或完整微调成功声明。

002605可重复核验命令：`.venv-v2/Scripts/python.exe scripts/v2_kronos_verify_002605.py`。原生行情调用可能由QMT自己补齐其缓存，脚本保存前后哈希和独立副本，不手工修补原DAT。解析回归证明普通非法时间戳仍会失败，不按日期过滤隐藏坏记录。修复核验证据为 `var/kronos/reproduction/002605-parser-repair.json`；完整研报复现状态见 `replication-status.json`。
