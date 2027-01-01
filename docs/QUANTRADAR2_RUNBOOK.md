# QuantRadar2 Windows 运行说明

## 策略验证

在量化研究院选择「策略验证」，或在当前工作台打开 `/?section=validation`。默认进入稳健性验证。页面沿用工作台的局域网登录。研究结果只在本机保存或由用户下载，不触发下单、通知或自动研究。

| 页面 | 所需输入 | 可以核对的内容 |
| --- | --- | --- |
| 稳健性验证 | 历史 ETF 研究档案或成功的日频回测 ID | 逐标的历史对照、滚动选参、独立封存和揭晓 |
| 三因子对照 | 随代码提供的 25 组实验档案 | 成本、参数、同池基准、后段及起点变化 |
| 白马排名 | 已重建的月调缓存 | 5、20、60 个交易日的分组表现、排名相关性、相邻月变化及个股证据 |
| 成交与容量 | 固定三 ETF 冻结行情 | 理想权重至实际模拟账本的逐层差额、受限原因和资金梯度 |
| 组合配置 | 2 至 12 项已登记回测或固定策略 | 配置、留存现金、调资费用、回撤、贡献、相关性和持仓重叠 |
| 实验登记 | 现有研究、回测 ID 或未执行的试验编号 | 追加判断、核对来源、导出结果与完整证据 |

### 先固定待检验的选择

1. 使用「实验登记」记录原版、候选、未执行或被拒绝的尝试。续登时打开最新快照。出现版本冲突时刷新后核对已有记录。没有留下运行或研究记录的尝试需要手动补记。
2. 在「稳健性验证」选择原版和候选。滚动测试仅在训练窗内给候选排名，在相邻的完整后窗与原版比较。另可加入最多四个同池对照，例如月度等权和简单动量，它们只展示测试窗表现。选择对照时，所有回测必须有相同的登记标的池。查看配对失败原因、尾段长度和跨窗排名。二维图需要在其他条件相同时有完整的参数组合。
3. 做独立封存时使用恰好覆盖训练起止日的独立回测。日期填回测登记区间，即使首日休市也保留登记起点。预先确定测试区间、选择标准与是否已查看。保存后核对选择、摘要及分类。
4. 测试期结束后，用仅覆盖测试期的原版和已选候选运行揭晓。配置、成本、执行口径和日历须匹配。失败记录保留供核对，成功揭晓一次后即固定。同原版重叠区间不能重复封存。观察过的数据仍按历史回顾处理。系统无法独立证明平台外的未见性或策略本身没有使用未来信息。

### 本地证据与重建

运行根默认是 `var/quantradar2`，可用 `QUANTRADAR2_RUNTIME` 覆盖。其下 `validation/robustness.sqlite3`、`validation/experiment-ledger.sqlite3` 分别保留稳健性记录和实验登记。迁移时停止写入，使用 SQLite 备份或停服后连同日志一致备份，并保留对应运行目录。JSON 下载适合复核，无法代替完整数据库恢复。

白马重建只读取指定运行及可选预警底稿，校验通过后原子替换本运行根的 `validation/white-horse.json.gz`。在项目根用已配置的 Python 执行下列命令。未显式指定来源时会在当前运行根寻找同一验收编号。

```powershell
python -B scripts/v2_validation_white.py --source-run "D:/Projects/QuantDev/QuantRadar2/var/quantradar2/runs/a8989c9637df4641a0404c77b510668a"
```

可重复添加 `--workpaper <已导出的盘后预警底稿.json>`。底稿对应运行的冻结身份文件须位于来源的同级运行目录。预警与历史月调分开显示。代码或缓存校验失败时重新生成。无源档案时页面显示缺项，禁止用前十名反推全池。

固定三 ETF 需要项目 `var/kit/2026-11-19-qmt/qmt-calendar.csv` 以及 `var/quantradar2/research/focus-20261213/inputs` 中的 `prices.csv.gz` 和 `actions.json`，按 `decision_market.FILES` 核对摘要。可选的 `docs/research/etf-entry-phase2/VALIDATION.csv` 缺失或不匹配时，仅采用已核验报告中的年化数值，费用留空。研究数据不随代码复制。

详细口径、复核数据和版本限制见[策略验证验收记录](STRATEGY_VALIDATION.md)。

## Orca 工作树与本地依赖

本地 `main` 是正式开发基准。新增工作树后，在该目录构建 QMT 读取器。读取器会校验分红数据库副本的位置，因此各工作树应使用自己构建的 `var/bin/qmt-reader.exe`。

使用项目 Python 3.12 环境和锁定的前端依赖。在链接工作树中，`scripts/v2_api.py` 从主检出的位置定位已审核的 BulletTrade 安装。单独调用回测执行器时，可用 `QUANTRADAR2_BULLETTRADE_SOURCE` 指定该安装。隔离验证通过 `QUANTRADAR2_RUNTIME` 选择独立的元数据库及任务目录，通过 `QUANTRADAR2_DATA_CONFIG` 指向本机数据服务配置。

全量后端验收需要 HJ 冻结研究样本。在新检出中，按原相对路径从本地研究备份提供 `docs/research/hj-etf-ml-01`，并补齐其中 `CONFIG.json` 的 `sources` 所列输入。测试读取训练成员、预测、标签和配置，并复核源文件哈希。QMT 原始行情、模型权重和第三方原始研究数据单独配置。KiT 页面使用随代码提交的汇总、预测和账户表。

## QMT数据可靠性

固定使用项目`.venv-v2`，通过真实sunnysab/qmt-parser Rust库读取QMT离线文件，不需要conda、XtQuant服务或QMT在线。原目录只读；不下载、不接管QMT更新、不复制完整数据库。日线/分钟读取保留文件昨收，财务读取保留未知字段和重复列名，不推断复权、停牌或历史公告资格。

首次构建：`.venv-v2/Scripts/python.exe scripts/v2_build_qmt_reader.py`。需要Rust 1.90+；本机工具链隔离在var/toolchain，产物仅var/bin/qmt-reader.exe（约2.5MB）。依赖固定上游0862d09de5bcf6fc489b5d1db75d774139cff06e、关闭Polars并锁定Cargo依赖。源代码和许可证见native/qmt-reader。

离线读取示例：

```powershell
.venv-v2/Scripts/python.exe scripts/v2_qmt_files.py daily 'D:\国信iQuant策略交易平台\datadir\SH\86400\510300.DAT' --start 2024-01-02 --end 2024-01-05 --output var/preview.json
```

operation支持daily、minute和finance（7001—7008）。网页“数据与连接”提供原始文件预览和指定池健康检查；文件存在或最大日期不等于完整。缺K线需核对上市/停牌；没有覆盖该区间的已保存官方日历则标未验证，不从行情猜交易日。当前证券列表、历史ST、行业、成分和财务时点均不能因文件存在而自动通过。

单位限制：本机4ETF的文件解析量/额与已保存QMT接口值相差100倍，金额还存在最多约1元精度差异；指数成交量比例不同，接口价格按两位小数。原始输出保留这些差异，预览标明文件单位，不直接替换现有回测。分红LevelDB暂不直接打开，以免锁文件或写入原库。

离线验证：`.venv-v2/Scripts/python.exe scripts/v2_data_validate.py`。默认只读本地文件，与已有prepared附件作静态对照；--against-run指定参考任务，--securities指定样本，--start/--end指定区间，--detail输出完整证据。报告在var/quantradar2/data-health/offline-validation/latest.json。limited表示已识别单位/精度限制，不是严格回测资格。官方SDK/context对照只在--official或--context-output时运行，是可选诊断，不阻塞离线解析。

手动体检：`.venv-v2/Scripts/python.exe -B scripts/v2_data_check.py --securities 510300.XSHG,159915.XSHE`。默认四证券示例池，不代表全市场。健康报告在var/quantradar2/data-health/latest.json；实验最终报告在任务目录data_health.json，准备时间与源文件更新时间分开。已有缓存通过校验不表示最新。

每日检查：`powershell -ExecutionPolicy Bypass -File scripts/v2_register_data_check.ps1 -Preview`预览；去掉-Preview注册当前用户登录时每日17:00任务。已有QuantRadar2-DataHealth任务无需重建，直接使用新的离线读取器。StartWhenAvailable支持漏跑后补跑；不重叠，不下载，无法确认日历时报告未验证。-Remove卸载。

新实验共用程序检查（Web/API/MCP/AutoResearch），不足研究可保存草稿但不能执行。Hermes可提出需求，不能移除必要条件。执行仍复用已有prepared附件、ETF复权、参考日期、费用及回放流程；未验证的解析值不混入原回测口径。

既有模拟回测数据服务仍与离线文件检查分开。V2专用服务禁用broker，QMT Gateway本身可能有交易能力；本次没有新增交易调用或数据服务。

## 家庭网络与盘后工作台

本机访问 [QuantRadar2](http://127.0.0.1:7242/)，其他设备通过主机的局域网 IPv4 地址访问同一 HTTP 端口。本机环回直连，家庭网络登录后具有相同的编辑和回测能力。旧书签 `/after-close` 跳转到投资建议与实盘。复现项目和数据与连接位于量化研究院，原来的 `?section=projects` 和 `?section=data` 链接仍可使用。

在主机设置或更换密码。命令只在本机交互输入密码，重新启动 API 后生效。

```powershell
& '.\.venv-v2\Scripts\python.exe' -B scripts/ops/v2_set_admin.py
```

默认用户名为 `admin`。未配置密码时局域网登录关闭。环境变量 `QUANTRADAR2_ADMIN_USER` 和 `QUANTRADAR2_ADMIN_PASSWORD` 可覆盖本机配置。密码校验值和会话签名密钥保存在运行目录，登录有效期最长 30 天，换密码并重启后旧会话失效。

只在可信家庭网络内开放 TCP 7242。HTTP 不加密传输，勿将端口映射到公网。防火墙地址范围需与主机实际看到的来源一致。通过旁路由的 Tailscale 子网路由访问时，如旁路由保留了客户端的 Tailscale 源地址，还需单独核对防火墙范围和 `QUANTRADAR2_ALLOW_TAILSCALE`。仅限本机时将 `QUANTRADAR2_HOST` 设为 `127.0.0.1`。

### Windows 开机与登录

安装目录须有原来的两项 Viewer 任务。管理员在项目根目录运行 `& .\scripts\ops\v2_startup.ps1`，更新现有任务，保留原任务名和低权限账户。脚本不创建任务、触发器或保存 Windows 密码。任务名中的 7243 是历史名称，两项操作都指向 7242。执行前导出原任务 XML，修改运行中的任务前先确认没有进行中的回测。

- `QuantRadar LAN Viewer 7243` 使用原开机触发器和 S4U，按原延时提供 7242 网页。此阶段不运行后台回测与自动推送。
- `QuantRadar Local Viewer 7243` 使用原登录触发器，原配置用户登录后接管。只有这个会话可以可靠地解密飞书绑定、访问本地行情服务并启动后台工作线程。若用户先登录，延时到来的开机进程会直接退出。
- 检查 `var/quantradar2/api-process.json` 的 mode、端口、PID，查看 `var/quantradar2/logs/api/startup-*.log` 与网页中的飞书和调度器状态。想在当天自动发送，需在当天登录配置账户并保持在线，确认行情源可用。锁屏可以，注销会终止交互会话。
- 停机工具遵循 `QUANTRADAR2_RUNTIME`。新进程通过实例标识优雅退出，外部监听进程不被接管。维护期间如需关闭自动启动，请禁用上述两项原任务。

### 多策略跟踪

在「投资建议与实盘」选择「接入策略」，按策略工作台当前版本建立独立的跟踪记录、手工账本及推送设置。默认关闭新账户的群推送。「编辑」可修改名称、账本初始资金、推送时间和开关。「策略源码」打开工作台的最新版本，修改源码后需单独接入新版，既有账户继续跟踪原版本。「跟踪记录」分为盘后记录、模拟运行与设置留痕。成交记录在手工账本中另行留痕。

其他策略只展示本版本当天盘后核验的严格日频模拟持仓快照。先在策略工作台完成当日预准备回测，快照验证版本、参数、产物与持仓资产，遇到多组参数、缺数据或校验失败只生成预警。模拟运行必须与本账户上次已推送快照的起始日、本金、基准、模型及附加参数一致。普通日频和历史股票的日线开盘近似分别校验冻结行情与任务身份，卡片区分执行模型。持股变化不直接转换为买卖。手工资金设置不会改写回测本金。

### 白马冷热切换

指数面板同时显示沪深 300 单日收盘位置和策略使用的近 5 日均值在 220 日内的位置。低于 20% 判冷，高于 90% 判热，中间区域按反弹及前次调仓温度判断。默认显示前十并可展开全部入选股。月初首个交易日调仓，目标五只，原持股进入前六可保留，还受涨停等条件约束。数据不全时，排名仅供本地核查，卡片不包含候选股和操作。历史快照带日期。飞书样式预览只生成本地内容，历史消息的原文和回执不会改变。

#### 核对每日排名变化和预警

- 正式卡片在「候选排名」下展示「排名变化原因」。对照日固定取已核验的 220 个收盘日中的倒数第二天。只使用同组合、同策略版本及源码、经校验的底稿，优先采用该日飞书已接收的正式名单。该日没有正式回执时，注明采用本地已核验底稿。缺失、受损或未通过完整核验时明确提示，仍可发送当日独立核验通过的正式报告。
- 工作台列出两天前十及模拟持仓涉及的名次变化。卡片优先解释筛选资格、榜首、前五和第六名保留线，最多列八项，更多变化可在工作台展开。冷市看取两位后的 PB，热市按单季 ROA 排名。名次也会受其他股票进出或超越影响。名次变化本身不触发交易。
- 当日数据不齐时，变化仅在工作台展示，并标注样本范围。飞书只发预警。月初调仓缺口按该次存档的查询名单及取数日期复查。只有本机利润表的文件摘要与该次快照吻合，才在预警中指出具体缺期或日期问题。历史底稿、推送原文和回执保持不变。
- 自动盘后预检会同时检查仍持有的原成分股。大 QMT 短时超时或断线时，前两轮等待重试，连续第三次失败才发预警，之后每十分钟探测一次。交易日不符、成分不完整等明确问题直接预警。已发送预警后有新缺口时只更新工作台，同日数据补齐仍可发送一次正式更新。
- 同一交易日的普通自动重跑至少间隔三十分钟，已有三次匹配运行时停止盲目重跑。缺失财报的本机文件出现可验证变化后，可重新核验。手工刷新不受自动次数限制。刷新不会修改已冻结的快照。

#### 查看近一个月的股价走势

在「投资建议与实盘」选择白马冷热切换。收盘快照默认显示前十名，点「全部」展开其余入选股。模拟仓里未入选的股票也有单独的走势。点小图或涨跌幅可放大，手机横向滑动、电脑移动鼠标或按左右键能逐日查看。用「上一只」「下一只」按排名依次查看，未入选的持仓排在最后。

时间从快照日往前推一个自然月。上月没有同一天时取上月末，遇休市则取之后第一个交易日。例如 12 月 31 日的快照从 11 月 30 日算起。各图按本股的价格范围绘制，比较涨跌大小请看旁边的百分比。涨跌幅按末日收盘价除以首日收盘价再减一计算。展示不复权的收盘价，除权除息可能造成跳变，未计入分红或交易费用。

「跟踪记录」及「预览与详情」展开后只读取对应盘后记录的行情。停牌或缺价时折线断开，首日或末日缺价时涨跌幅显示「—」。旧记录没有计算底稿时不显示走势。若该次运行的行情文件缺失或校验失败，排名仍可查看，恢复原始快照后点「重试」。查看走势不会触发重新选股、调仓或推送。

#### 查看与核对选股计算底稿

在「投资建议与实盘」选中白马冷热切换，点「查看计算底稿」。以页面标注的计算日为准。回看某一天时，从该账户的「跟踪记录」展开对应盘后记录。该功能启用前没有保存底稿的记录会明确标注，不用当天数据补写。

1. 基础名单按代码升序展示所有符合基础条件的股票，序号只表示名单顺序。成分核对页按冻结的沪深 300 当日原始成分记录板块、ST、*ST、PT 和交易状态。前项已剔除时，后续检查显示未判断。冻结日线显示停牌且成交量为零时，核对同一哈希的 QMT 原始日线。当日有零量记录才按无成交剔除。缺文件、日期错位、前收盘填充但缺少当日记录等情况单列待核验。
2. 财务计算页保留每只基础股的报告期、公告日、原始 PB、采用 PB、单季 ROA、ROE、净利润同比、扣非归母净利润与经营现金流入。点击证券名查看每项结果及所有落选原因。缺项、报告过旧或公告日期不合规时保留在基础池，不以零代填，不评分。流入比的分母为单季扣非归母净利润，非正时不计算。
3. 冷、温市场用单季 ROA 的百分点数除以 PB 排序，热市用单季 ROA。冷市 PB 按原策略取两位小数。得分降序，同分时代码升序。排名只覆盖通过全部条件的股票。指数温度页列明最近 220 个交易日的收盘价。模拟持仓可包含已调出指数的股票。财务、行情、模拟仓或交易日待核验时暂停操作建议，底稿和观察排名只在本机服务查看。
4. 弹窗底部可下载带公式的 Excel、含全部成分及原因的 UTF-8 CSV、包含完整底稿与摘要的 JSON。Excel 是某次筛选的离线复算副本，在「规则核对」查看冻结值和复算值。临界 PB 在「财务计算」的 AA、AB 列保留模型输入和采用值。更改副本不会回写系统。盘后正式判断始终使用原策略与当次核验结果。

底稿存储在 `advisory.sqlite3` 的 `advisory_workpapers`，与对应信号在同一事务写入。相同内容共用一份，历史信号各自保留摘要。查看或下载时按账户和信号核对所属策略、版本、运行、日期和 SHA-256。不要单独替换或清空此表。缓存目录 `workpaper-exports` 只存本机导出副本，不是原始存档。备份时保留完整的数据库、运行目录及配套文件。

Excel 使用 `scripts/ops/white_horse_workpaper.mjs` 在主机离线生成。部署可将 `QUANTRADAR2_EXCEL_RUNTIME` 指向配套 Node 运行目录，或使用 `<运行目录>/excel-runtime`。其中需有 `bin/node.exe` 及 `node_modules/@oai/artifact-tool`。本机默认回退到已安装的 Codex 配套 Node 目录。更换组件后重启 7242，用真实 Excel 对照「规则核对」和「入选排名」。组件不可用时仍可查询底稿、下载 JSON 和 CSV。运行目录、证券明细、群配置及导出缓存均不提交 Git。

使用配置机器人的 Windows 用户运行主 API。已有绑定会自动读取。更换群机器人时在该账户下执行 `& '.\.venv-v2\Scripts\python.exe' -B scripts/after_close/binding.py`，只输入“投资建议”群机器人的信息。工具使用 Windows DPAPI 加密，不发送测试消息。请勿同时运行旧的独立盘后发送器。

推送开关和时间保存在 `advisory.sqlite3`。调度器与主 API 同进程运行，依赖本机已核准的策略修订、基准模拟仓和行情。仅在已核实的正常交易日 15:00 后核验，默认推送时间为北京时间 17:15。排队中不发消息。每个组合每天最多一条数据预警和一条正式模拟仓建议，先发过预警时，补齐数据后正式建议标为“数据补齐更新”。回执不明时不自动重发。若补录了原始报表，可勾选“刷新核验数据”重新核验。月初调仓日前给出条件预案，其他交易日说明持仓状态。

实盘账本只记录手工输入的成交、费用、资金和分红。编辑历史保存在 `advisory_execution_edits`。账本不驱动模拟仓，也不连接券商。备份时同时保留元数据、账本和历史运行文件。飞书密钥、登录校验值和 SQLite 文件不提交 Git。

## 启动

仅离线检查/预览不要求QMT在线，可直接启动V2 API。下面原数据服务启动步骤仅供沿用既有回测路径时使用。主API若由高权限启动，需要原权限运行`powershell -ExecutionPolicy Bypass -File scripts/v2_restart_api.ps1`；脚本在无排队/运行回测时核验PID身份，只重启该API，不停止QMT或数据服务。

在 PowerShell 进入 `D:\Projects\QuantDev\QuantRadar2`，先启动并登录 QMT；涉及 QMT GUI 的操作手动完成。已有服务在运行时不要重复启动。

```powershell
& 'D:\Projects\BulletTrade\.venv\Scripts\python.exe' -B scripts/v2_data_service.py
```

另开终端启动 V2 API：

```powershell
& '.\.venv-v2\Scripts\python.exe' -B scripts/v2_api.py
```

服务默认监听 `0.0.0.0:7242`，端口占用时直接报错，不关闭其他进程。应用元数据为 `var/quantradar2/metadata.sqlite3`，独立回测产物在 `var/quantradar2/runs/<任务ID>`。

数据服务配置和 token 在 `var/quantradar2`，不提交或复制到报告；不要公开整个运行目录。

## 停止和恢复

网页停止按钮仅停止本应用验证身份后的模拟任务；排队任务直接取消。前台 API 用 Ctrl+C 正常关闭。隐藏启动的 API 可使用：

```powershell
& '.\.venv-v2\Scripts\python.exe' -B scripts/v2_stop.py
```

该命令验证 API PID、创建时间和命令再停止。启动后，遗留任务先核验身份；已有有效完成文件的恢复结果，其他运行中任务标记 INTERRUPTED，不自动重跑。QMT 与数据服务不会随 API 停止。数据服务用其启动终端 Ctrl+C 关闭。

任务代码可信，进程分离不是恶意 Python 的沙箱。禁止在策略中调用外部交易客户端。

## Research Loop 与 Hermes

网页顶部“研究工作区”创建研究，选择固定策略修订并填写日期、资金与基准配置。ETF三因子研究修订支持 `allocation` 等 `extras` 参数；其他策略可以使用空参数创建基线实验。实验保存后点击运行，读取结果并关联实验保存结论。每次运行复用现有模拟回测队列。

“导出给 Hermes 的研究包”下载 Markdown，同时在本地 `var/quantradar2/research/<研究ID>/research.md` 保存副本。手动把研究包交给 Hermes，分析后选择“粘贴 Hermes 分析”写回；也可直接点击“交给 Hermes 分析”，状态会显示在下方。

半自动分析和 AutoResearch 使用 Microsoft Store Hermes 已安装的 CLI 及模型配置，不另配模型凭证。自动发现 `%LOCALAPPDATA%/hermes/installs/*/environments/*/venv/Scripts/hermes.exe`，或通过 `QUANTRADAR2_HERMES_COMMAND` 指定本地运行器。出现模型/连接错误时在任务下查看错误，详细日志只保留在研究目录的 jobs 子目录。不要公开这些日志。

统一 JSON 文件入口：

```powershell
& '.\.venv-v2\Scripts\python.exe' scripts/v2_research.py study study.json
& '.\.venv-v2\Scripts\python.exe' scripts/v2_research.py experiment experiment.json <研究ID>
& '.\.venv-v2\Scripts\python.exe' scripts/v2_research.py run <实验ID>
& '.\.venv-v2\Scripts\python.exe' scripts/v2_research.py result <实验ID>
& '.\.venv-v2\Scripts\python.exe' scripts/v2_research.py report <研究ID>
```

study.json 包含 title、question、hypothesis、revision_id、run_config；run_config 至少包含 start_date 和 end_date。experiment.json 包含 label、reason、parameters、submission_key；同一研究的 submission_key 重复提交相同配置会返回原实验，不会重复执行。

MCP 接入使用 `scripts/v2_research_mcp.py`（stdio），仅提供研究查询、实验、结果和笔记工具。运行 `scripts/v2_hermes_setup.py --print-only` 查看配置；安装可选依赖 `.[hermes]` 后运行该脚本，将研究工具合并到已安装 Hermes 的配置，原配置先备份，不修改其他服务器。Hermes 新会话加载工具；已有会话可以使用 `/reload-mcp`。

命令行只启用研究工具时使用 `hermes chat -t quantradar_research`（服务器别名）。在 Hermes 桌面新会话中可请求“用 QuantRadar 研究工具读取最近研究，分析证据，提出下一轮实验”。工具不提供策略源码修改或交易接口。

AutoResearch 在网页指定允许参数值、固定评价条件和实验次数，点击启动。Hermes读取历史记录、提出一个单变量实验，QuantRadar校验并执行，再将结果交给Hermes形成下一轮。最多10次新增实验，网页默认总时长30分钟；模型选择停止/观察、重复方案、失败、超时或预算耗尽时结束。固定规则通过仅说明历史回测满足条件。停止按钮只停止该自动任务和它创建的在途回测，其他人工回测保留。

重启时自动研究标记 INTERRUPTED，不自行重新调用模型或重复运行。研究与分析都保留已有证据；再次研究使用新任务。服务与工具仅供本机可信使用。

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

## 数据与连接

页面展示两条路径：qmt-parser 离线文件读取，以及 BulletTrade 大QMT连接路径已有实验附件。刷新调用 `/api/v2/data/overview`，扫描日线、分钟、7001—7008财务文件，解析固定四证券样本；日期来自实际记录，仅表示已解析样本范围。发现文件数不是股票数，也不保证中间日期完整。

BulletTrade 栏读取最近成功实验的校验通过数据附件，显示原始日线、前复权、参考日复权、交易日历、证券信息查询日期和已有分红事件日期；保留原ETF适配。连接检查独立调用健康接口，不触发行情下载。附件日期不是实时全市场覆盖范围，未出现的数据类型不表示接口不支持。原健康检查、研究前检查及每日检查任务继续工作。



## 平台维护

- 运维入口在 `scripts/ops`，原有 `scripts/v2_api.py` 和 `scripts/v2_stop.py` 仍可调用。专题浏览器验收入口在 `scripts/research`。
- 运行 `python scripts/ops/cleanup.py --dry-run` 预览七天以上的测试目录和失去引用的新版缓存对象。确认候选项后用 `--apply` 执行。
- 备份运行元数据时一并备份 `metadata.sqlite3` 与同级 `run-inputs`。大型调度配置按 SHA-256 存放，恢复时会校验摘要。
- 后端快速回归使用 `python -m pytest -m unit`，完整回归使用 `python -m pytest tests/v2`。前端使用 `npm run lint`、`npm test` 和 `npm run build`。
- 运行 `python scripts/ops/compact_metadata.py 原库路径 同目录新库路径` 可创建瘦身副本并检验数据库完整性。副本对应备份快照时点，切换前须停写并重新备份。

- Kronos 证据目录默认为运行目录同级的 `kronos`，可通过 `QUANTRADAR2_KRONOS_ROOT` 单独指定。
- 新的预准备回测保存逐文件摘要。下载 `frozen_data.zip` 时按需构建并核对内容，响应完成后删除临时包。已有任务继续下载原归档。
## 复现项目工作区

首页按复现项目组织。打开项目可以查看原文、数据检查和证据，或关联已有研究实验及其策略修订。新建项目先登记来源和复现目标。原有 `?section=`、`?report=` 和回测详情链接继续可用。

日频样板使用 `maisie-etf-rotation`。准备本地 QMT 日线、分红库和已构建的 qmt-reader，将作者仓库检出至 `var/third-party/maisie-etf-rotation`，或用 `QUANTRADAR2_MAISIE_SOURCE` 指定本地检出。锁定修订为 `a8ea35603927d76f64c713d81928397f77a15305`，上游地址和必需文件在项目页可见。

点击“运行周度轮动复现”时，平台在运行时目录的 `project-inputs` 下首次冻结 38 份日线和公司行为快照。随后复算读取同一快照。每次运行写入独立的 `project-runs/<运行 ID>`，项目页可下载原文对照、净值、订单、信号及 SHA-256 校验结果。恢复工作区时应一并备份 SQLite 元数据和这两个目录。

全市场 ETF 项目列出历史证券主表、份额与跟踪指数、公告时点持仓及分钟执行的缺口。原版预检受阻时保留接入报告，直接提交运行也会返回缺口。数据中心可从项目跳转查看该项目的需求。

## 固定池日线采集和离线恢复

数据中心可显式归档官方交易日历，再按标的和日期检查本地覆盖。日历标注获取时间、已收市区间及 SHA-256。当前行情文件中缺一日且缺少上市或停牌证据时，页面保留缺口。首次在线操作使用运行目录中的数据服务配置，亦可通过 `QUANTRADAR2_DATA_CONFIG` 指向现有配置。

在“历史数据准备与核验”中填写与回测相同的证券池、起止日期、预热天数、基准和复权基准日。采集任务复用校验通过的原始日线分片和逐日证券信息，按固定请求重新读取整段复权序列。连接中断时保留进度，可按原参数续传。重叠行情变化时旧分片失效。各标的完成日期覆盖和原生窗口核验后发布到原有 `data-cache`，同配置的固定池回测可直接命中。分钟频率和历史动态池沿用其原有准备路径。

“对照归档行情”比较指定原生回测运行的价格、量额单位及公司行为。核对值和容差只适用于显示的标的与区间。“扫描周度项目源文件”按复现截止日区分尾部新增、历史修订、截止日后的变更和缺失损坏。扫描结果记录在运行目录的 `data-health` 下。

在已完成周度运行的“输入身份与运行证据”中导出离线复现包并保存页面显示的 SHA-256。包内含固定行情、公司行为、锁定上游代码与结果清单。恢复机须安装同版项目和依赖、Git 和同哈希的 qmt-reader。在仓库根目录运行以下 PowerShell 命令，替换包路径、空目标目录和哈希。

```powershell
$env:PYTHONPATH = 'backend'
.\.venv-v2\Scripts\python.exe -m quantradar2.snapshot_bundle restore D:\backup\weekly.zip D:\QuantRadar-restore --sha256 <下载时记录的SHA256>
$env:QUANTRADAR2_RUNTIME = 'D:\QuantRadar-restore'
$env:QUANTRADAR2_PORT = '17845'
.\.venv-v2\Scripts\python.exe -B scripts\v2_api.py
```

在恢复工作区的周度项目页重新运行，核对七份产物及原文对照。包中的历史证据位于 `restored-evidence/results`。运行环境、上游修订或输入哈希不符合要求时，恢复会报告具体错误。

## 隔离预览投资决策工作台

在项目根目录使用现有环境。下面的构建目录只供预览。7258 被占用时可以用 --port 指定其他空闲端口。

```powershell
npm.cmd --prefix frontend run build -- --outDir ../var/decision-preview/web
& .venv-v2/Scripts/python.exe -B scripts/v2_decision_preview.py
```

访问 http://127.0.0.1:7258/ 。前台预览用 Ctrl+C 停止。var/decision-preview/runtime 下的数据库、运行结果和日志独立于原工作台。预览不复制原任务和数据服务凭据，不重启 7242。需要专用数据服务的旧回测仍按下文使用正常工作台。

1. 投资驾驶舱可以从调仓日回看原因、收盘持仓与净份额，主动展开下一交易日的模拟回执。当天没有新信号时保持份额，数据校验失败时先核对输入。
2. 策略组合中三项预算合计不超过 100%。轮动及趋势子策略最高使用自身预算的八成，未用部分留现金。保存会从同一笔十万元初始资金重新计算，重复保存不会增加账户资金。按日收盘计算回撤，20% 只作历史研究筛选。不能生成当前实盘指令。
3. 在量化研究院导入整理后的索引 var/quantradar2/research/focus-20261213/library.json，重复导入保留个人笔记和阶段。原有九个功能和带 section、report、run 的链接继续使用。

只读本机 var/quantradar2/research/focus-20261213/inputs 下的 prices.csv.gz、actions.json 和 var/kit/2026-11-19-qmt/qmt-calendar.csv。只接受 decision_market.py 登记的输入版本，缺少快照时暂停模拟。更新时需要重新验证原始价、日历、单位、分红及份额变化，另存版本。

GET /api/v2/decision 按当前预算重算。POST 只接受 budgets 下的 rotation、trend、bond 小数。GET /api/v2/decision/runs 及其下的标识路径可核对已保存的模拟。GET /api/v2/decision/archive、POST /api/v2/decision/archive/import 和 PATCH /api/v2/decision/archive/{id} 管理本地档案。新模块不接收委托或账户号。

在有冻结输入的开发机运行 `.venv-v2/Scripts/python.exe -B scripts/v2_decision_acceptance.py`，在临时库从现金、分红、成交和份额独立重建每日权益，检查截断重算、保存重开和缺失输入。
