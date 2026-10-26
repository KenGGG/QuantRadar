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

## 历史面板与正式微调

完整执行入口改为 `scripts/v2_kronos_train_full.py`；旧硬件检查入口保留。正式训练运行中，不能把进行中的训练称为已完成的微调回测。

大QMT本地历史成分源：`bin.x64/dataapi_file/上证行情/财务数据/成分历史/000852.txt.0`，32字节版本头后为GB18030 JSON，包含2840只曾入选证券及进入/退出区间；退出日为不再入选首日。2014-10-17、2020-01-02、2022-12-30、2024-12-31检查点均1000只。既有网关的日期参数被忽略，不能用其最新名单替代这个历史文件。

训练池采用2022年截止前曾入选成员并集2399只，使用其可得2010—2022日线；验证池采用2023—2024成员并集1396只，使用2023—2024日线。两者合计2663只，包含后来退出及退市成员。该并集方案可以使用入选前的历史，不等同每个窗口末日均为指数成分的方案；原文未披露成分截面，这是明确实现假设。截断2025年以后的成员信息与行情。后采集快照不等同当年存档，修订历史无法独立重建。

日线优先使用datadir原始文件，缺失退市股票通过QMT只读历史查询让客户端补齐自身缓存；不手工修改DAT。读取成功2662只。600381.SH存在本地权益负送转记录，超出当前权益计算库支持范围，明确排除且保留源事实。IPO历史不足不虚构补齐。样本按个股实际行情记录排列，不补停牌日；250条历史记录不一定等于250个指数交易日，这是与潜在Wind停牌填充口径的差异。训练面板2379只有至少256条、验证1386只；异常OHLC/零量记录切断窗口，不跨缺口拼接，最终4944534个训练窗口、298471个验证窗口。3794份分割CSV哈希与窗口计数独立审计通过；训练358条、验证110条不满足OHLC/正成交量条件，切断窗口后实际有可用窗口的股票为2379/1370只。

复权读取DividData的隔离副本，原始LevelDB不被打开或写入。用分红、送转、配股及真实前一成交收盘重建除权参考价，按股票分币ROUND_HALF_UP，训练/验证各以2022/2024期末为固定前复权锚点；成交量换为股后逆向复权，金额换为元。不能使用库内恒为1的legacy adjust_factor槽。600519、000001、002605共10305条OHLC与股数成交量同QMT原生前复权逐条零误差；这属于抽样口径验证，不能外推为全部证券均已独立原生复核。

```powershell
.venv-v2/Scripts/python.exe scripts/v2_kronos_snapshot_qmt.py --recover-histories
.venv-v2/Scripts/python.exe scripts/v2_kronos_prepare_panel.py
$env:HF_HUB_OFFLINE='1'
var/kronos/venv/Scripts/python.exe scripts/v2_kronos_train_full.py --microbatch 30 --precision bf16
.venv-v2/Scripts/python.exe scripts/v2_kronos_audit_panel.py
# 中断恢复添加 --resume，身份不一致拒绝混用
var/kronos/venv/Scripts/python.exe scripts/v2_kronos_evaluate_finetuned.py
.venv-v2/Scripts/python.exe scripts/v2_kronos_audit_finetuned.py
```

正式流程依次全参数微调Tokenizer和Predictor，各10轮，每轮60000样本，有效batch30，AdamW beta0.9/0.95、weight decay0.1，lr2e-4/1e-5；250天历史、5天预测，共256点用于移位训练；仅用过去250点计算归一化参数。均匀随机抽样可用窗口，验证固定6000样本；OneCycleLR、裁剪梯度、验证损失选择最佳权重遵循固定上游实现及公开约定。训练采用BF16 autocast，参数/优化器状态保持FP32，推理FP32、关闭TF32。原文未披露精度、种子及验证样本数量，这些均保存在config中。每1000步保存可恢复模型/优化器/随机状态；每轮记录训练和验证损失，按2023—2024验证损失选择最佳轮次。

完整微调预测独立写入 `var/kronos/reproduction/finetuned`，原始模型对照不覆盖。固定参数版使用250回看、T0.6/p0.9，滚动版每月对T/p/回看48组搜参，前月第5日已成熟的目标才参与评分。两者各生成184×5条预测并独立核算零成本/每边5bp账户。原文的“滚动微调”按第15—16页执行为固定历史区间微调权重+每月滚动推理选参，未擅加2025年月度权重训练。

指数账户仍为分数指数份额诊断，不是ETF实盘。原文未披露精确权重/随机种子/成员截面/退出时点/成本，本地第五个持仓日收盘退出和成本敏感性为明确假设；不强行匹配33.9%。

CPU/GPU实测4时点×10轨迹×400回看×5预测：GPU1.453秒，CPU54.141秒，约37.3倍。包含预处理与传输，单次硬件实验不是所有任务的承诺。CPU与GPU随机流不同，不能要求采样预测逐值一致；同设备固定种子GPU重跑与保存值误差为0。

## 验证

后端全套194通过；最后API变动针对9项复测通过；TypeScript/生产构建通过。真实Edge桌面/手机、两版本切换、成本切换、预测与账户数字、原文PDF哈希、ZIP内容/CRC/输入哈希检查通过。证据位于 `var/kronos/browser-acceptance`、`independent-audit.json`、`hardware-benchmark.json`、`offline-inspection`。没有订单、推送或完整微调成功声明。

002605可重复核验命令：`.venv-v2/Scripts/python.exe scripts/v2_kronos_verify_002605.py`。原生行情调用可能由QMT自己补齐其缓存，脚本保存前后哈希和独立副本，不手工修补原DAT。解析回归证明普通非法时间戳仍会失败，不按日期过滤隐藏坏记录。修复核验证据为 `var/kronos/reproduction/002605-parser-repair.json`；完整研报复现状态见 `replication-status.json`。
