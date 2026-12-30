# QuantRadar2

Windows 家庭局域网研究工作台。使用 BulletTrade 原生回测引擎、大 QMT 数据和 SQLite，支持策略编辑、日频和分钟模拟回测、研究项目、冻结回放、盘后模拟建议与手工成交记录。系统没有券商下单接口。

本机访问 http://127.0.0.1:7242/ 。手机或其他电脑通过主机的局域网 IPv4 地址和同一端口访问。首次使用先在主机设置管理员密码。详见[运行说明](docs/QUANTRADAR2_RUNBOOK.md)。

研究工作区支持记录研究问题、假设、固定策略修订、实验参数、回测结果和研究结论。可以导出包含全部实验的 Markdown 研究包交给 Hermes 分析，再将分析和下一轮研究保存到工作区。

已安装的 Hermes 可直接分析研究包，也可通过研究 MCP 查询和执行实验。AutoResearch 支持限定参数、实验次数和时间预算的“提出实验 → 回测 → 分析 → 下一轮”循环，详见运行说明。首版自动实验支持现有 ETF 三因子策略参数，不生成策略代码。

本地 main 是正式开发基准。当前阶段、运行说明及工作台使用的研究证据随代码维护。原始行情、模型权重、数据库和个人运行记录保存在本机。

当前应用无需 Dolt/DataHub、Qlib 或 Kronos。依赖统一由 pyproject.toml 声明，requirements.lock 记录已验收完整环境。

### KiT 与 Kronos 七指数实验

在「研报复现 → Kronos → KiT 与 Kronos 七指数对照」查看五日收益预测、扣费前后收益和逐日账户。展示使用本地冻结结果，打开页面无需 GPU。重新推理需要既有的七指数快照、Kronos 两套权重和 CUDA 环境。

KiT 使用 [上游仓库](https://github.com/Luciferbobo/KiT) 的 `78acec5f9de5787672f0f9cc201f73c6e3526c43`，放在 `var/kit/upstream`。从[模型仓库](https://huggingface.co/Lucifer744/KiT_model/tree/main/step_market_284M)取同目录的权重、`stats.json` 和 `instruments.json`，从[数据仓库](https://huggingface.co/datasets/Lucifer744/KiT_data_demo)取 `trade_dates.csv`，四个文件直接放在 `var/kit`。脚本校验权重与七份行情的 SHA-256，每个模型单独保存运行身份。指数使用 A 股日历和未知标的、行业编码。

```powershell
$env:TORCH_FORCE_WEIGHTS_ONLY_LOAD = '1'
foreach ($variant in 'base','trained','kit','evaluate') {
    & var/kronos/venv/Scripts/python.exe scripts/v2_kit_comparison.py $variant
    if ($LASTEXITCODE) { throw "Comparison failed: $variant" }
}
& var/kronos/venv/Scripts/python.exe scripts/v2_kit_publish.py
npm --prefix frontend run build
```

完整预测、账户流水和运行身份保存在 `var/kit/seven-indices-v1`。发布步骤仅把本地实验表复制到前端静态资源目录。指数账户按每个指数初始 10 万元、次日收盘成交计算。七个指数的共同区间与训练期重叠。

数据与回放资格限于已验收场景；历史 ST、财务时点、历史成分等限制详见运行说明。策略进程仅面向可信代码，不是恶意 Python 沙箱。既有底层 Gateway 仍开放交易，V2 使用独立数据专用服务。
