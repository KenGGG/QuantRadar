# QuantRadar2 Windows 运行说明

研究工作台在主机上执行策略。家庭网络入口和本机具有相同的研究操作权限。现有大 QMT Gateway 仍可能开放交易，V2 专用数据服务禁用 broker；不要把其他服务地址当作 V2 数据服务。

## 启动

在 PowerShell 进入 `D:\Projects\QuantDev\QuantRadar2`，先启动并登录 QMT；涉及 QMT GUI 的操作手动完成。已有服务在运行时不要重复启动。

```powershell
& 'D:\Projects\BulletTrade\.venv\Scripts\python.exe' -B scripts/v2_data_service.py
```

另开终端启动 V2 API：

```powershell
& '.\.venv-v2\Scripts\python.exe' -B scripts/v2_api.py
```

访问 http://127.0.0.1:7242/ 。服务只绑定环回地址；端口占用直接报错，不关闭其他进程。应用元数据为 `var/quantradar2/metadata.sqlite3`，独立回测产物在 `var/quantradar2/runs/<任务ID>`。不启动旧版数据库或 DataHub。

数据服务配置和 token 在 `var/quantradar2`，不提交或复制到报告；不要公开整个运行目录。

## 停止和恢复

网页停止按钮仅停止本应用验证身份后的模拟任务；排队任务直接取消。前台 API 用 Ctrl+C 正常关闭。隐藏启动的 API 可使用：

```powershell
& '.\.venv-v2\Scripts\python.exe' -B scripts/v2_stop.py
```

该命令验证 API PID、创建时间和命令再停止。启动后，遗留任务先核验身份；已有有效完成文件的恢复结果，其他运行中任务标记 INTERRUPTED，不自动重跑。QMT 与数据服务不会随 API 停止。数据服务用其启动终端 Ctrl+C 关闭。

任务代码可信，进程分离不是恶意 Python 的沙箱。禁止在策略中调用外部交易客户端。

## 开发和依赖

独立 `.venv-v2` 使用 Python 3.12。唯一应用依赖声明为 `pyproject.toml`；安装应用及开发工具使用 `pip install -e ".[dev]"`，另以 `pip install -e D:\Projects\BulletTrade` 安装外部已验收引擎。不要安装旧 vendor 或旧 requirements 清单。`requirements.lock` 是本机完整环境快照，包含原生引擎/报告的传递依赖及外部 editable 路径；迁移机器时路径需调整。网页验收使用已有 Edge，不下载浏览器。

```powershell
& '.\.venv-v2\Scripts\python.exe' -m pip install -e 'D:\Projects\BulletTrade'
& '.\.venv-v2\Scripts\python.exe' -m pip install -e '.[dev]'
```

```powershell
npm.cmd ci --prefix frontend --ignore-scripts --no-audit --no-fund
npm.cmd run build:v2 --prefix frontend
$env:PYTHONPATH='backend'
& '.\.venv-v2\Scripts\python.exe' -B -m pytest tests/v2 -q
```

前端开发用 `npm.cmd run dev:v2 --prefix frontend`，访问 `http://127.0.0.1:5174/v2.html`。使用 npm.cmd，不修改系统执行策略。旧版入口和配置已移除；标准 dev/build 命令也指向同一 V2 入口。

## 数据限制

交易日历兼容层：原生引擎的双日期、`count=None` 查询在 BigQMT 会默认只取最后250条；应用 `ResearchQmtProvider` 对此模式显式发送区间自然日数（含两端）作为条数上界，不使用固定2000。显式 count、仅起日/仅止日/count-only 模式保持原生语义；双日期结果核验范围、严格递增及唯一性，不制造缺失日期。修正后仍应以任务 CSV 和冻结的日历响应核验实际覆盖，不能仅信任请求元数据。适配身份变化后旧冻结包不能冒充新身份回放，需新录制。

历史涨跌停字段不可获取，当前仅对原生 current-data 请求省略这两个字段，让 BulletTrade 使用自身估算。真实历史 ST、上市初期规则与精确涨跌停资格未通过；报告实际配置明确列出限制。股票/ETF日线成交量按 Provider 返回单位，不全局乘100；首分钟可能含竞价合并。历史成分、财务历史时点、Tick、期货期权暂不进入首版回测资格。

原生日历 PNG 是可选产物，缺少 snapshot_selenium 时保留日历 HTML。原生指标直接展示，网页不重新计算。回测收益不是实际交易结果。

## 冻结记录与离线回放

所有新回测由系统自动识别数据需求并完成QMT缓存和校验，之后才进入纯本地回测。固定池日频策略无需改码、填写JSON或增加DATA_REQUIREMENTS；语法中的证券码、历史count及extras自动纳入准备清单。已有显式需求仍兼容。页面支持主动刷新缓存，默认复用已校验的对象。当前适配上限为100证券/5000根窗口，不能解析的count使用5000根窗口。分钟、动态全市场/成分/财务数据接口暂未支持预准备。超出缓存边界的查询拒绝，不会临时联网。股票未上市或上市初期不足窗口保留策略原有warmup行为。

任务先检查 `var/quantradar2/data-cache`：按证券池、窗口、日期、复权参考日、字段及软件身份复用已经校验的完整数据对象。缓存命中无需连接QMT；未命中才连接独立data-only服务，准备日历、整段行情、按回测历史日期查询的证券信息和分红拆分事件。每证券三种行情视图在首/中/尾窗口与QMT逐项精确对照，保留指数原始字符串索引、数值类型与浮点精度。准备完成后关闭连接，再进入纯本地回测。每任务复制独立快照，校验SHA256；共享缓存刷新不改变已有任务。勾选“重新从 QMT 准备数据”或API `refresh_data=true` 可重新获取，已有缓存不会自动随行情更新。

预准备首版支持固定池日频、单证券行情查询、none/pre复权及任务固定参考日期。分钟、多证券返回形状、动态选股、额外行情字段、未声明日期/证券/频率均不静默回源；不支持的请求即使被原生引擎捕获，也会导致任务最终失败。未来数据约束沿用原生API；证券历史信息和历史涨跌停等来源资格限制保持不变，缓存不提升QMT的历史时点资格。

日志中的 `[DATA]` 表示准备阶段；`data_preparation.json` 记录首次准备/复用耗时及窗口校验数。API日志在logs/api，回测日志在各任务logs目录，避免多进程轮转同一个app.log。

成功的“预准备”或旧“记录数据”任务可下载 frozen_data.zip，并在记录页面创建“离线回放”。回放沿用不可变源码、参数和复权参考日期，在本机软件身份一致时运行，不读取线上数据配置、不连接 QMT。缺请求键/数据范围、响应损坏、策略/引擎/依赖/原生配置/适配器身份不一致直接失败，不自动回源。旧实验任务未记录 strict_data 策略的冻结包不提供回放入口。

记录的是该任务真正使用的有限 Provider 响应，不是全市场行情仓库。回放资格仅涵盖已验收确定性策略；策略自行读取文件、联网、使用随机数/当前时间或未冻结外部模块，不能据此保证一致。升级代码或依赖后应在新身份下重新记录、重新验收，不跳过 hash 检查。

[四组首版夹具及验收结果](acceptance/quantradar2-g2/README.md) 在仓库内；运行目录中的源码、参数、日志、原生报告及冻结包按单任务保留。源码修订不可变；归档策略可在策略管理中恢复，归档不删除历史回测。

## 原生时间及报告口径

BulletTrade 0.10.0 的 every_minute 回调为 09:30–11:29、13:00–14:59；QMT 分钟行情索引是 09:31–11:30、13:01–15:00。分钟示例另在 15:00 显式核对当日 240 次回调，两个交易日共 480 次 every_minute 回调。遵循原生时序，未修改引擎。股票/ETF 首分钟可能合并竞价，指数价格有精度差异，不跨接口强行合并或全局换算成交量。

原生 CLI 报告概览把首日收盘权益显示为“初始资金”；网页顶部显示 metrics 元数据中的引擎实际初始权益，并解释标签口径。原生 HTML 下载、CSV、指标均保留原内容，不由网页重新计算。缺 snapshot_selenium 时日历 PNG 不生成，日历 HTML 仍可用；首版无需安装该可选组件。

验证中的 TestClient 弃用警告与 Vite 大包体提示已记录，不影响本次通过结果。前端使用生产构建访问 7242；源码变更后需重新执行 build:v2。

## 局域网电脑与手机

先确认主机 7242 服务正常。在本仓库根目录使用安装了 lan 或 dev 依赖的 Python 3.12，需 Git for Windows 自带的 OpenSSL 或 PATH 中的 openssl。当前同步工作区使用上级项目的虚拟环境。

```powershell
& '..\..\.venv-v2\Scripts\python.exe' -B scripts/v2_lan.py 192.168.8.118/24
```

首次使用时在管理员 PowerShell 放行本机以太网的指定端口。地址或子网变化后按实际值调整启动参数和规则。

```powershell
New-NetFirewallRule -DisplayName 'QuantRadar Viewer 7243' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 7243 -LocalAddress 192.168.8.118 -RemoteAddress 192.168.8.0/24 -InterfaceAlias '以太网' -Profile Any
```

同网段设备打开 https://192.168.8.118:7243/ 。使用自签名证书，先与启动终端的 SHA-256 指纹核对。手机可在表格内左右滑动。页面和 API 使用相同地址，浏览器写入需携带匹配的 Origin。工作台支持 POST、PUT、PATCH 和 DELETE，保留原服务的请求校验、版本记录与归档行为。

**仅适用于全部设备均可信的家庭网络。** 入口免登录，共享同一个策略库。允许的设备可以读取源码、修改或归档策略、运行 Python、启动和停止研究任务，包括经旁路由转发的设备。执行策略可能访问主机上该进程有权限访问的文件和服务。源站检查只能减少跨站误操作，无法识别同网段用户。请隔离访客和不可信设备，限制旁路由访问范围，不要共享私钥或映射到公网。

当前主机的 QuantRadar Local Viewer 7243 将 http://127.0.0.1:7243/ 跳转至本机完整版 http://127.0.0.1:7242/，QuantRadar LAN Viewer 7243 提供局域网 HTTPS 入口。主机自身通过以太网地址打开首页也会跳转到本机完整版，其他设备在 HTTPS 下直接使用同一工作台。两个任务在开机延迟 30 秒及登录时触发，依赖原有 7242 服务。用 Start-ScheduledTask -TaskName 'QuantRadar LAN Viewer 7243' 启动，Stop-ScheduledTask -TaskName 'QuantRadar LAN Viewer 7243' 停止。任务异常失败后每分钟重试一次，最多五次，日志在 var/lan/viewer.log。任务运行时不要重复启动入口。

前台运行时按 Ctrl+C 停止入口。停用后可在管理员 PowerShell 执行 `Remove-NetFirewallRule -DisplayName 'QuantRadar Viewer 7243'`。重启后如遇 502 请检查本机 7242 服务。证书一年到期后移走对应 crt 和 key 并重启，重新核对指纹。

盘后提醒的[使用说明](../scripts/after_close/README.md)包含单次操作、凭据更新和回执核验步骤。主机可访问 http://127.0.0.1:7243/after-close ，手机可访问 https://192.168.8.118:7243/after-close 。家庭网络内的设备在交易日收盘后可点击“运行并推送到群”，只运行固定的白马冷热切换模拟仓，向「投资建议」群推送当日结果，缺数据只发预警。打开页面或切换历史样例不会发送。无定时推送任务，不接券商。

## 通过 Tailscale 旁路由访问

手机仍使用 https://192.168.8.118:7243/ 。旁路由需发布 192.168.8.0/24 或 192.168.8.118/32 并在 Tailscale 管理端批准，访问策略需允许手机到主机 TCP 7243。默认源地址转换（SNAT）下主机看到旁路由的局域网地址，沿用局域网规则即可。若外部 Wi-Fi 也使用相同网段，先改用蜂窝网络测试。

只有在旁路由关闭 SNAT 且已配置返回手机地址的路由时，才需要在启动命令后加 `--tailscale-peer 100.99.1.2`（替换为手机实际 Tailscale IPv4），并为该单个来源放行主机 TCP 7243。该参数只控制应用访问，不能建立路由。首页应直接返回 200，403 时检查来源限制。连接中断时先检查路由、主机入站规则和 TLS。
