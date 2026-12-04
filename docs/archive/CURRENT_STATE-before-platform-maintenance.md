小盘三正归因/ETF对照/压力研究已完成：2019—2025年10万元，原参数、排除北交所、日线开盘近似；11组统一修正301限价模型，原基线六类文件与原任务完全一致。净利润股票116356.61元、ETF206737.30元（63.99%）；三ETF等权持有/原ETF资金规则年化14.6245%/17.3332%，原策略23.6452%；佣金3倍＋额外20bp成本＋延迟1日年化15.9826%、最大收盘回撤14.8352%。逐笔费用/预算/因果及1699日归因勾稽通过；255回归、16定向、构建及真实7242桌面/手机/下载验收通过。结果位于策略评估页和docs/research/small-three-positive-evaluation/REPORT.md；未接实盘。

两篇HMM论文：已交付可运行方法诊断、两份已保存策略修订及实际7242研报入口，覆盖592个原文数值目标和1047个本地账户。第一篇新版562次训练全部正向收敛，IC0.07404838/std0.13597096，理论多空／指数对冲年化43.7991%／11.4224%；实际股票2808日、17195笔原始开盘成交、374个源权益核验通过，期末675971.22元，6份数值重放一致。第二篇238有效／2退化，714模型＋94对照＋216解释诊断账务通过，510300三分支733日各自独立核验、14份重放一致；标普500既有Yahoo缓存4277日与独立XNYS规则一致。真实桌面／手机、原件／CSV／证据包、272回归和前端构建通过。严格数值复现未通过：申万000926仍缺97个早期成员日、作者口径未齐，未来状态池已单列。详见docs/research/hmm-papers/REPORT.md及ACCEPTANCE.json。另有首日全额认购的配股情景，2808日、17209笔成交和31项配股核验通过，期末675978.76元，7份重放文件一致。隔离API已验证新账户及CSV，现有7242服务的进程身份检查因Windows权限失败，仍待重新加载。273项V2回归通过。未连接实盘。

全市场ETF聚宽82617原版已逐字节保存并通过实际7242 API导入，strategy cd50d185d9fa4f3fb5aa63e2c3d281da/revision95853965636747cb8e8ec7ce71c41339。代码加载通过；分钟回测提交HTTP400，未创建回测，无收益结果。基金finance/query、历史全市场ETF主表和分钟缓存未接入；已有聚宽配置实际认证失败（invalid_credentials）。证据docs/research/full-market-etf/REPORT.md、var/quantradar2/research/full-market-etf/intake.json和jq-access.json。无实盘。

小盘三正策略：沪深A股（排除北交所）及原ETF资金规则，原修订cc0eac953c1342e3b0e7d54da057649e。已补齐历史动态选股/本地财务query与QMT原始值推导；5349证券、1699交易日，81只缺失沪深日线已恢复，仅300114.SZ五类财务文件缺失保留NaN。最终日线开盘近似任务5b4f252d14284a66b70da1b6e50905b6已成功：2019—2025年10万元，期末423093.91元，累计323.0939%、250日年化23.6452%、最大收盘回撤12.7386%。独立1699天选股/持仓、2323笔成交、1232笔预算门槛检查通过；零北交所成交，现金/净值误差小于1.2e-10。241项测试及构建通过；真实桌面/手机结果、标签与下载验收通过。离线重放61009dd32c5145f695175b2cfe91606f已成功，6类CSV/审计JSON逐字节一致、无联网回退。报告docs/research/small-three-positive/REPORT.md。财务使用QMT保存版本、非真实9:35成交，限制保留。无实盘订单。

# Report reproduction workbench current facts

Formal7242 catalog/detail/Kronos/source/export return200. Registry list opens real report results before detail;11 report/local comparison steps show source pages,methods,unknown assumptions andspecific confirmed RNG defect. Canonical audited results are primary;9 revised/diagnostic plus4 archived variants visible.5-seed stability,naive baseline,candidate price/return/bias/trigger metrics andnext-month outcomes are inspectable. Desktop left/right,mobile stacked/no overflow,history/search/filters,real predictions/costs/PDF/ZIP andlegacy switching pass againstactual7242.211 backend tests,13 focused tests andproduction build pass. User-staged prior content preserved; noorders/nopush.

# Kronos current facts

Full QMT historical panel and10+10 training epochs remain unchanged;validation-selected tokenizer10/predictor2 hashes preserved. Legacy task/batch RNG bug confirmed(121 trainedpairs,12 signalflips); old results archived. Canonical single-date10-trajectory inference fixes identity acrossentry/partition/order/resume andexcludesfuture prices. Primary experimentseed20251011;all5 presettrainedseeds andoriginalprimary computed.2736 scores/34 accounts/85 horizonmetrics/3128 identities/92 upstreamfiles audited;726 cross-entrypairs exact0 differences/flips. Fresh184-date GPU invariance passes fortrained/base;actualprocessresume andCUDArecovery recorded. Primary trainedrolling31.3895%(5bp29.3687%),fixed25015.1711%(5bp12.6650%),index27.1454%;5-seed rollingmedian21.34%,range9.50%..42.63%,STD12.81%. Revised originalfixed11.83%,rolling30.50%. Original48-grid priceSpearman and0.5% unchanged;extra window/250-Tp/5-seed diagnostics explicitlyposthoc. Report33.9%/9% notexactlyreproduced,highseed sensitivity remains. Results/predictions/trades/evidence at7242;docs/KRONOS_CANONICAL_REPAIR.md and.json;docs/KRONOS_REPRODUCTION.md;old filesretainedunder var/kronos/reproduction. No modelretraining,noorders,nopush.

# Current ETF research facts

Three-round ETF study accepted2026-10-23; no demonstrated stable improvement. Original rule retained;6% protection observation candidate only. Six ETF financial qualifications remain false. Accounts84/126/84; native controls/candidates9;184 backend tests pass; frontend build and real Chrome detail/export pass. Latest verified read-only UI5174;7242 has old backend. Report: docs/research/ETF_THREE_ROUND_REPORT.md. User replaced further Hermes calls with this conversation. No live trade or push.

# QuantRadar2 Current State

Automatic research UI now opens an editable draft by default. Security names/codes are searchable through the current display-only QMT directory; historical sessions are explicitly read-only with a clone-to-draft action. Six backend-derived phases expose waiting/running/completed/paused/failed states, repeated hypothesis-training-backtest cycles, validation within phase5 and success only after output creation. Similar cases and scan rows include names and codes. Full suite162 passed; desktop/mobile selection, target submission contract, named cases, historical cloning and phase rendering passed. No new research/model/backtest was run for this UI follow-up. Acceptance: docs/research/auto-research-v2/UI-FLOW-ACCEPTANCE.md.

Automatic research v2 is implemented at /api/v2/pattern-research and the application's 自动研究 navigation. Final real session 71311b96d5604f7eb8c2346967091189 completed two Hermes-proposed experiments and eight real validation accounts. STUMPY1.14.1, Optuna5.0.0 and 52 Qlib-source features are exercised; feature/source parity and temporal checks pass. Result: no confirmed stable advantage; frozen historical annual return0.34%, drawdown2.66%, two closed trades, formal qualified-account result null. Report: docs/research/auto-research-v2/REPORT.md. Old HJ-ETF-ML-01 package204 hashes are unchanged. Eight CSV files from a real offline replay match byte-for-byte. Desktop/mobile research UI and Kline drag selection pass browser checks. Backtest history omits large research schedules from polling responses while preserving original inputs.

Application/API default: http://127.0.0.1:7242/ (QUANTRADAR2_PORT override). Development UI: 5174. Separate data service default: 58621. Current API exposes /api/v2/data/overview and /api/v2/data/health; both verified HTTP 200, overview has 10 offline categories, 6 native categories, zero sample parse errors.

Offline no-cooldown comparison: docs/research/hj-etf-no-cooldown-check. Original record algorithm in 2019 has 451 signals / 450 mature events, mean 3.7605%; strict official-calendar lookback has 449 / 448, mean 3.8057%. Report-style 2015 seven-ETF counts all match (738 / 732), mean raw return 2.6683% versus report seven-ETF approximate 2.3780%; four ETF rounded means match. Raw 510500 contains a 2015 price discontinuity and a 302.49% event, so full adjusted-price parity is unverified. Frozen 112 parity evidence remains in hj-etf-difference-audit. Source hashes unchanged; no QMT refresh, training, or Git commit.

- HJ-ETF-ML-01离线原型位于docs/research/hj-etf-ml-01：scikit-learn1.7.2已安装到.venv-v2；112事件/106020状态、五轮共享模型、70个时间外推测试事件及510500六个条件资金账户完成。共同2022—2026区间ML-A年化9.88%/回撤18.42%、ML-B11.65%/13.32%，未超过固定20日17.80%/11.82%或固定60日22.01%/14.01%。142项测试、11模型产物内容重算、18原生CSV重放及228597行训练成员隔离核验通过；自动离线入口已运行完成。正式七ETF资金资格仍BLOCKED（36项其他账户留空），没有部署、交易、Git提交或推送。
- 独立完整路径/退出研究位于docs/research/hj-etf-02-exit-discovery：170主表、160092路径行、3400事件规则路径完成独立核验；官方日历到止损前峰中位46.5交易日间隔/69自然日。510500的29个单仓条件组合完成账本核对，10日不创新高年化20.62%/最大收盘回撤13.08%，5%移动17.69%/12.34%；均属开发样本，不认定最优。三组24CSV重放、与旧基线8CSV一致，140项测试通过。完整十ETF资金组合仍受权益/交易资格阻断，原研究包未覆盖，无提交或实盘。
- HJ-ETF-02退出比较位于docs/research/hj-etf-02：同19个510500候选入场日，15组固定模型逐日账本勾稽通过，A/D各8CSV重放一致，132项测试通过。D移动保护年化16.17%、最大收盘回撤17.65%、Calmar0.916；A固定20日14.95%、11.82%、1.265。D未达风险条件，未替换A或扩池。研究专用适配提供精确拆分及应收红利/到账现金分离，核心与QMT未改。历史盘口、到账分钟、其他ETF权益及份额数据限制保留，新样本0，无实盘或自动计划，本轮未提交。
- 十ETF事后最高反弹补充研究位于docs/research/hj-etf-01-peak-study，共170事件，按买入价下跌8%、T+1、跳空开盘和日线顺序范围统计；170行独立核对、5项测试通过。前两阶段研究包未修改。未复权价格上限不是策略收益，权益及资金流资格阻断保留，未提交Git。
- HJ-ETF-01第二阶段报告及独立产物位于docs/research/hj-etf-01-phase2。18组BulletTrade原价条件模型、合成拒单场景及匹配子集完成，独立账本核算及主模型8CSV离线重放通过。固定510500无止损模型年化14.95%、最大收盘回撤11.82%；买入持有8.84%/39.26%。这些为开发样本条件模拟，分红到账、拆分精度、历史成交资格未获严格验证。119项测试通过，本轮未提交Git。
- 指定十ETF共同日线区间为2020-11-16至2026-10-14，共1431条共同记录；历史逐日ETF总份额及真实发布时间未取得，净申购及完整回踩臂为阻断。2026-10-16之后规则已冻结，只读手动信号跟踪入口已提供，后续样本数0，未设置自动跟踪或交易。
- 本轮官方行情交叉核对触发现有大QMT网关历史查询的隐式缓存刷新，四个原DAT现已至2026-10-16，历史量额也有变化、OHLC未变；该接口采集已禁用，差异记录保留。第一阶段研究包17个文件SHA全部通过、未覆盖。研究运行仅使用已保存快照，应用引擎、prepared.py及QMT安装文件未修改。
- 数据与连接页已替换为qmt-parser离线读取和BulletTrade大QMT已有读取结果两栏；包含10类离线数据、6类附件数据、逐证券记录范围和独立连接检查。13项后端测试、构建及5174桌面/手机验收通过。正式7242仍是旧API，Windows管理员重启授权待处理，新概览接口尚未在正式服务生效。
- 离线数据读取固定使用.venv-v2调用真实sunnysab/qmt-parser（0862d09），无需conda或XtQuant服务。Rust JSON读取器约2.5MB；日线、分钟及7001—7008财务真实文件已读通。QMT目录只读，不下载或复制全库，分红LevelDB不直接打开。
- 已保存QMT附件与4ETF+指数2024年1210行对照证实单位及精度差异；原始解析值保留，不替换既有回测。历史ST、行业/成分及财务时点仍未验证。103项测试和前端构建通过，旧1883日回放8CSV一致。
- 数据可靠性G1—G4已完成。数据健康、原始文件预览、统一研究前/执行前检查及每日17:00任务已实现。2026-10-15 09:09:52任务结果0；默认四证券池，四个原始文件现已由QMT更新至10月14日。主7242 API已通过原身份核验及Windows管理员授权重启，正式地址桌面/手机验收通过，临时5174实例已关闭；QMT及原数据服务未停止。

- 2026-10-14：Hermes Research Loop Level 1–4已验收。真实Hermes通过CLI/MCP参与研究，自动提议50%仓位并在回测后再次分析选择停止；5组真实回测成功。50%仓位年化18.75%、回撤15.51%、Sharpe0.991，降仓未改善Sharpe。85项测试、构建/依赖、桌面/手机和重启持久化通过。首版自动执行限ETF参数白名单，按需运行。见[本地验收](acceptance/research-loop/RESULTS.md)。


- 2026-10-14：轻量研究工作区可创建问题/假设、固定修订/配置、实验和证据关联笔记；复用回测队列，Markdown记录保存在var/quantradar2/research。4组仓位实验已成功；99%至70%仓位回撤27.84%至20.57%，Sharpe下降。代码分支feature/research-loop；开发/验收docs已解除跟踪但本地保留，仅运行说明仍允许提交。现有Git历史未改。

- 2026-10-13：QuantRadar已新增“验证ETF”前缀的25个独立研究策略及成功任务，覆盖买入持有、等权月度再平衡、简单动量、8组参数、2/3倍成本、2022起点及2025-12-08至2026-10-12后续区间。原策略源码/修订未变，复跑8CSV与历史任务一致；网页指标和全部交易日覆盖检查通过。参数年化33.59%—41.08%，3倍成本31.68%；后续原策略累计26.94%、回撤23.98%，并非风险调整最优。5项新基线测试及真实浏览器核验通过。后续为回溯检验，未完成前瞻样本外验证。见[完整结果](acceptance/quantradar2-etf-evidence/RESULTS.md)。

- QMT 原策略完整对齐已验证：5895a74a覆盖1681日，收益740.3669248628%、索提诺1.691178；194笔成交全部一致、1585日目标分歧0。6bd5eb34离线重放成功，8份CSV逐字节一致。策略源码及修订未修改。68项测试、类型/构建/浏览器提交和指标导出检查通过。数据服务实际在线；此前网络失败来自沙箱限制。见[QMT对齐验收](acceptance/quantradar2-qmt-parity/README.md)。



Updated: 2026-10-12 (Asia/Shanghai).

- 应用兼容层已修复默认前复权撮合/估值、报价舍入、精确费用和当日成交量限制，不修改外部BulletTrade。日胜率、年化信息比率、总毛盈亏比、下行风险及现金零波动口径已更新，应用指标JSON可导出。原生历史产物不改。日均超额按相对净值日收益均值展示，文档累计增量口径另存JSON；文档与截图定义存在矛盾。
- ec853550完整1681日成功，f56ac7b3回放8CSV一致；错误涨跌停拒单272→0，成交149→194（聚宽194），毛盈利/非盈利60/40（聚宽60/40）。本地779.15%仍不同于聚宽740.37%；前18笔成交日期/方向/价格/数量一致，首次行情分歧2019-10-11，持仓/目标4日不同。全跨平台对齐尚未完成，见[阶段验收](acceptance/quantradar2-jq-alignment/README.md)。
- 聚宽诊断副本etf_three_factor_joinquant_diagnostic.py已生成，原因子/订单逻辑不变，收盘后导出四检查点行情及全区间每日权益两份CSV。后端和导出回调测试、公式手算、类型/构建、真实页面应用指标下载比对通过。

- 自动数据规划已支持明确导入的builtins.max/min模块及函数别名，修正版_py.max解析为84根，参数调整相应扩大窗口；重新绑定保持保守回退。56项测试通过，API已加载；同一失败修订d770ac6f65344748a45f46a59840c792重新提交后63e263c6完整1681日成功，约38.48秒，缓存准备0.246秒，无网络回退。策略修订未改变。本地679.07%与聚宽740.37%差异仍未修复。见[验收](acceptance/quantradar2-builtins-plan/README.md)。

- 用户粘贴策略的独立修正版位于examples/v2/etf_three_factor_joinquant_fixed.py，显式使用Python内置any/max，防止NumPy同名函数遮蔽；4项针对性测试通过。策略参数、因子、交易成本、价格模式不变；既有应用策略及修订未修改，尚未在聚宽实际重跑。价格及指标已应用上方修复，底层行惁及全部指标跨平台对齐仍不完整。

- 新任务强制先缓存、校验后纯本地回测；系统从策略语法和extras自动生成数据清单，不执行策略来识别需求，不修改原码或增加修订，无需用户声明DATA_REQUIREMENTS或填写JSON。原有显式需求兼容。当前固定池日频及常见历史窗口表达式可自动解析；无法解析的count使用5000根窗口。分钟、动态全市场/成分/财务接口仍不支持预准备，不会回退在线查询。

- 原无声明ETF修订78bbcd7c8e894e41ae76853b2db59bfb完整1681日自动准备/缓存复用两任务均SUCCEEDED，约124.63/43.28秒，8份CSV和金融指标一致，用户原码及修订未改。51项测试、类型/构建、浏览器检查通过，API已加载新版。见[无感自动准备](acceptance/quantradar2-transparent-cache/README.md)。

- 策略编辑及预览的日期控件支持中文日历、直接输入和底部年份/月跳转。2019-01-01手输/点击、原年月标题及闰日选择验证通过，运行请求日期与界面一致；类型/构建通过。验收模拟保存与提交，不新增任务或修改策略。见[历史日期验收](acceptance/quantradar2-dates/README.md)。

- 默认首页为聚宽式策略列表，顶部入口及“新建空白策略”按钮可见。支持搜索/分页/打开编辑、跨全部修订历史回测计数与筛选、复制、归档与恢复。命名创建后进入真正空编辑器；空源码可保存，前端/API拒绝空代码运行，新建清空旧摘要/日志。44项测试、生产构建及真实创建/编辑保存/搜索/历史/手机浏览器验收通过，API已加载新版。测试草稿已归档，旧策略与回测产物保留。见[策略列表验收](acceptance/quantradar2-strategy-list/README.md)。

- 用户已授权补齐应用统计：Alpha/Beta、相对超额收益、信息比率、策略/基准波动率、日均超额、超额回撤/Sharpe、收益/Sharpe/Sortino、净卖出成交胜率等及全部侧栏1/3/6/12月滚动表。统一250日、4%无风险和样本标准差，缺数据/零分母显示“—”，原生报告与产物仍保留。策略编辑页为深色代码/右侧六项摘要与图/底部日志，高级设置弹窗、查找/换行/快捷键/日志收起可用。43项测试、公式边界、CSV、类型/构建和真实回测桌面/手机浏览器检查通过。见[指标与编辑器验收](acceptance/quantradar2-metrics-editor/README.md)。


- QMT本地预准备已上线，固定证券池日频支持预准备模式；缓存命中无需连接QMT，执行前关闭QMT连接，任务固定独立SHA256数据快照。首次完整1681日任务183c460311b14371a09cbec982ba29aa约137.56秒，缓存复用80cb8c0f9aa94ae0afe9661b7246f2f4约38.79秒，离线回放b2cb643d329f47819e79d1f1d6838850约38.38秒，均SUCCEEDED。三份运行的8份CSV逐字节一致，金融指标一致。旧5053fab2已有1147日权益和1051日因子/选择一致。原修订ec1321ab5cfd4cbbb38aeecc4065ea8e、参数和参考日不变，2019-01-02至2025-12-05完整覆盖，96日现金warmup及原生报告有效。43项tests/v2、前端生产构建和pip check通过；API/回测日志目录独立。见[预准备验收](acceptance/quantradar2-data-preparation/README.md)。分钟/动态池等未支持预准备，禁止启动在线回测，历史数据资格限制不变，G3未启动。

- 应用Provider的双日期/count=None日历查询显式使用自然日数上界，不再默认截断250。旧926664c872a14a42a532629700e17468仍为超时失败，旧5053fab22fc24ea29fe970888bd5f785在API恢复时标记INTERRUPTED；其原产物完整保留，不把这些旧任务改为成功。此前日历修正证据保留于[日历修正](acceptance/quantradar2-calendar-correction/README.md)。

- 首版 G0/G1/G2 已验收，G3 未启动。实际仓库 D:/Projects/QuantDev/QuantRadar2；本地分支 codex/quantradar2-workbench；未推送或合并。
- 外部 BulletTrade 为 D:/Projects/BulletTrade，0.10.0，提交 9c34c213753c51883852a7bf528dd216b2c8fa3f；G0 审查时与上游一致。原引擎及配置未修改，外部工作树干净。旧 vendor 0.9.2 不作为 V2 引擎。
- Windows Python 3.12.15、Node 24.21.0、npm.cmd 11.19.0、Git 2.56.0.windows.2；独立 .venv-v2，依赖声明 pyproject.toml、环境快照 requirements.lock。npm.ps1 受执行策略限制，使用 npm.cmd。
- V2 API/WebUI 在 http://127.0.0.1:7242/；独立数据服务 127.0.0.1:58621，features=[data]、big_qmt ready。API trading=false；底层既有 Gateway 9000 仍启用交易能力。没有调用真实交易接口。
- SQLite 仅存策略、不可变修订、任务及产物索引，默认 var/quantradar2/metadata.sqlite3；schema2 可保留已有数据升级。策略可复制、归档、恢复；运行产物独立保存，未接入旧数据库或 DataHub。
- 单任务 FIFO 子进程、增量日志、停止、超时和身份核验恢复可用。重启核验并终止本应用遗留运行器，完成标记有效则恢复结果，否则 INTERRUPTED，不重跑原任务；排队任务继续排队执行。
- 网页提供策略工作台、记录/原生报告、数据连接及有限预览。源码和参数可恢复为新任务；没有实盘交易 UI、任意 RPC 或其他数据源。
- 冻结记录保存实际 Provider 响应及请求键/hash、来源、策略/参考日期/引擎/配置/依赖/适配代码身份。回放不连接 QMT、不读取线上凭证、缺请求或身份不符失败；支持有限、确定性策略，不是任意 Python 的通用可复现环境。
- 四组策略（股票买入持有、ETF 日频双均线、固定 ETF 池月度动量、分钟回调）均完成真实行情记录/API 离线回放/直接运行器离线回放；三份原生 CSV 和核心指标逐项精确一致。冻结包和证据见 G2 验收目录。
- 最终 18 项测试通过；真实取消/超时/回调错误/非正常重启及浏览器验收通过。V2 生产构建、pip check 通过；TestClient 有依赖弃用警告，前端有大包体警告。
- 股票/ETF/指数日线和分钟仅证明已归档有限窗口；研究 RPC 21 接口测试包含空值、无效乘数、pandas.Panel 不兼容、历史成分时点未通过等限制，未冒充完整回测能力。
- BigQMT 历史涨跌停字段缺失，当前原生 current-data 请求由 BulletTrade 自身估算；历史 ST/新股规则、财务历史可得时点、历史成分/行业资格未通过。Tick/期货期权不纳入首版资格。
- 原生 HTML 与原生指标产物不覆盖。用户授权的新详情页使用单独应用统计，不写回原生报告。原报告把首日收盘权益标为初始资金，网页补充引擎实际初始权益说明；分钟调度/竞价/单位差异见 G2 及运行说明。
- 可信 Python 策略的独立进程不是恶意代码沙箱。V1源码和旧文档均已按用户要求删除，历史版本可在Git追溯；运行数据库、凭证、环境和生成目录不提交。

- 后续页面修正已恢复原版深蓝导航、工作区标签、双栏深色编辑器/右侧结果；生产构建及桌面/手机浏览器检查通过。全项目扫描后清理370个开发临时文件（约22.7 MiB），主SQLite与33条任务及其产物目录完整。详见 [页面恢复与清理](acceptance/quantradar2-ui-cleanup/README.md)。

- docs 已按用户要求删除193个旧 QuantRadar 开发文档文件（30159799字节）；仅保留本次四份主文档和四个验收目录。主SQLite和运行产物未改动。

- 项目已彻底移除V1功能代码/目录、旧入口、vendor及旧依赖清单；frontend dev/build统一V2。当前服务依赖日志集中于var/quantradar2/logs。清理后18项测试、标准生产构建、pip check通过；详见代码清理记录。

- 2026-10-13：回测详情已参考用户提供的聚宽 HTML 优化标题、主要指标、导航分组和响应式样式；图表支持3/6个月区间、日期范围限制、每日盈亏/持仓/现金提示与资产共用刻度。类型检查、构建、指标和图表边界检查通过；浏览器视觉验收未执行。

- 回测收益图已支持底部全周期概览、双端拖动缩放、选区平移和键盘调整；图内悬停浮层显示日期及策略/基准收益。真实浏览器数值对照CSV、拖动/平移/恢复全周期、手机无横向溢出验收通过；类型、构建和指标检查通过。验证脚本为scripts/v2_chart_interaction_check.py。


ETF exit demo (2026-10-18): scripts/v2_etf_exit_demo.py completed two real Hermes rounds and three valid native conditional accounts. Frozen19 entries and60-record signal cooldown preserved; fixed60 total256.77%/DD17.64%, trail4 total179.11%/DD12.28%, MA10 total43.01%/DD11.98%. One MA60 history failure preserved as Optuna FAIL. Exit ledgers verified; baseline9CSV parity and parent hashes passed. Dedicated CLI demo, not yet a pattern web UI recipe. No formal qualification or new unseen validation. Report: docs/research/etf-exit-auto-demo/REPORT.md.

Multi-ETF exit RD research (2026-10-18): seven funds/112 frozen signals; two real Hermes calls and11 Optuna trials with development-only feedback. Fixed8% control selection hold20 (development20.90%, later63.52%); unconstrained tested-control ranking hold60/no-stop (development22.61%, worst fund DD39.70%). Trail5 later64.42% does not prove a general optimum. Seven diagnostic ledgers audited; three fresh native510500 accounts have zero daily NAV difference;171 backend tests pass. Six funds remain unqualified and159915 one missing day uses explicit non-executable valuation with exclusion check. Independent CLI research, report docs/research/multi-etf-exit-rd/REPORT.md; no webpage mode or live orders.

ETF cooldown current facts (2026-10-22): 84 diagnostic accounts; six native510500 cooldown controls pass daily NAV/cash parity <1e-5;17 existing exit/causality tests pass. Temporal accounts and action-adjusted event data saved under docs/research/etf-cooldown-phase1. Phase1 remains unaccepted. Actual Hermes feedback launch failed because its configured Python executable is missing; no model feedback success claimed.

Model feedback access correction (2026-10-22): installed Hermes Python directory exists but sandbox access is denied; missing executable is not established. Escalated model-review execution was rejected by automatic approval review because Hermes destination and disclosure authorization for research/account data are unconfirmed. No bypass attempted. Local evidence audit passed for84 diagnostic accounts,6 native parity accounts, win-rate reconciliation, event maturity and source manifest. Phase1 remains unaccepted.

Phase1 evidence report consolidated at docs/research/etf-cooldown-phase1/REPORT.md: full-period cost/exposure comparison, development versus historical review, event/account distinctions, attribution and remaining limitations. Report encoding corrected using native UTF-8 file writes. No phase acceptance or second-stage result claimed.

ETF research UI source now includes a dedicated read-only view for actual phase1 accounts, cost comparisons, per-ETF six-cooldown NAV curves, report and JSON export. It explicitly displays unaccepted status and missing model feedback. TypeScript check passed; production bundling in progress, browser acceptance pending. No model execution retried.

Hermes research feedback available (2026-10-23): user approved minimized development aggregates; real session20261023_090849_c8f087 completed and retained cooldown60 as a research baseline. Model stop applies to exhausted six-value cooldown search. Its exit-anchored wording is corrected in the report: implementation is accepted-signal anchored. First-stage acceptance still pending; no optimized strategy claim.
