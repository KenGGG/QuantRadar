# 量化研究院 · 数据中心使用手册

[进入本机数据中心](http://127.0.0.1:7242/?section=hub) · [研究档案](http://127.0.0.1:7242/?section=archive) · [原数据与连接](http://127.0.0.1:7242/?section=data) · [三只 ETF 历史示例](http://127.0.0.1:7242/?section=cockpit)

数据中心解决研究前的三个问题。市场当时有哪些标的，当天能看到哪些信息，同一份数据能不能再跑一遍。输入任意已下载的股票、ETF、指数代码，分别核验。旧驾驶舱沿用原冻结案例，不会因为查过某只股票就改变持仓。

## 第一次使用

1. 打开数据中心。在查询条件里输代码和日期，也可以从已入库目录点选。展开「来源详情与本地文件数」能看到本机存量。文件数包含不同证券类型，不能据此推断可投资标的数量。
2. 例如选招商银行 `600036.SH`，日线，2026-11-02 至 2026-11-30，来源选 QMT 本地文件。点击「预览行情」。没有下载的日期不会自动补零。
3. 点「手动检测连接」只检查本机服务。点「对照行情」才向两端请求相同日线，最多 31 个自然日。匹配数仅指逐日开高低收，量和额的倍率另列。
4. 点「更新入库」，然后「查询版本」，选版本并「回看入库版本」。数据没变不会多生成版本。修改查询条件会清除上次结果。
5. 选择需要的日线、财务、行业等项目，点击「检查需求」。需要核对交易日和除权分红时，先点「同步日历与权益」。这会显式访问本机大 QMT，并核对区间内该代码的在线日线与本地沪深 300 的交易日期。指数文件必须覆盖请求起止日，服务日历与指数日期不符或证券无行情时不写入快照。两条路径仍来自同一供应商。日线初检不能代替逐笔成交资格核查。
6. 查沪深 300 成分时把代码换成 `000300.SH`，选历史成分及截至日期。查利润表时填股票代码，类型选历史财报。公告日没有具体时分时当天不使用。缺少历史修订或清盘名单的题目留在研究阶段。

## 本机启动和隔离

在仓库根目录运行。已有前端产物时可以仅执行第二条。使用独立回环端口，未改变原 7242 服务与 7258 模拟版。停止时在本次服务终端按 Ctrl+C 即可。

~~~powershell
npm.cmd --prefix frontend run build -- --outDir ../var/qdata1/web
.venv-v2/Scripts/python.exe -B scripts/v2_hub_preview.py --port 7268
~~~

前端构建写入专用构建目录。研究数据库只在 `var/qdata1/runtime` 下，原运行库中的人工标注、策略副本和执行队列不会迁移到这个隔离实例。保留原入口查看。大 QMT 使用现有 `var/quantradar2/data-service.env`，仅通过研究数据接口只读访问。本地行情由原工程固定版本的 `var/bin/qmt-reader.exe` 解析，默认安装根可由 `QUANTRADAR2_QMT_ROOT` 指定。密钥不要写入代码、文档、命令行或对话。

## 批量更新与研究脚本

默认从文件读取，增加 `--source qmt_online` 才改用本机只读服务。独立的 `--reference` 会访问该服务保存交易日历及权益。每个代码单独事务，部分失败时命令返回非零。无定时任务。

~~~powershell
.venv-v2/Scripts/python.exe -B scripts/v2_hub_sync.py --symbols 600036.SH 510300.SH --start 2026-10-01 --end 2026-11-30 --reference
.venv-v2/Scripts/python.exe -B scripts/v2_hub_sync.py --source qmt_online --symbols 000001.XSHE 159915.SZ --start 2026-10-01 --end 2026-11-30
.venv-v2/Scripts/python.exe -B scripts/v2_hub_sync.py --symbols 600036.SH --start 2026-10-01 --end 2026-12-04 --incremental --overlap 7
.venv-v2/Scripts/python.exe -B scripts/v2_hub_sync.py --symbols 510300.SH --frequency minute --start 2026-12-03 --end 2026-12-03
~~~

尾部更新默认回看上次最后一根日线之前七个自然日。首次载入或补更早历史时请求完整范围。更早的更正要去掉增量开关复查。源头本次未返回的记录不会删除已有行，出现缺日时要独立比对原始数据和交易日历。以北京时间收盘后五分钟为当天历史行情读取下限，这不保证源头已更新。只保存原价。

在仓库根目录、`PYTHONPATH=backend` 下使用现有虚拟环境。以下是独立研究查询接口，聚宽常用代码后缀可用。指定版本后读取本机仓，不会联网，也不会改写现有 BulletTrade 策略。

~~~python
from pathlib import Path
from quantradar2.hub_client import ResearchData
from quantradar2.runtime import Runtime

hub = ResearchData(Runtime(Path("var/qdata1/runtime"), Path("var/quantradar2/data-service.env")))
versions = hub.store.versions("600036.SH", "daily", "qmt_file")
version = versions[-1]["version"]  # 首次选择后把版本号和来源记入研究记录
bars = hub.get_price("600036.XSHG", "2026-11-02", "2026-11-30", version=version)
calendar = hub.get_trade_days("2026-11-02", "2026-11-30")
assert bars.index.strftime("%Y-%m-%d").tolist() == calendar
members = hub.get_index_stocks("000300.SH", "2026-11-30")
income = hub.get_fundamentals("600519.SH", "2026-11-30", table=7002)
~~~

- 同一证券、来源和频率各自编号，库内按变化存版本，读取先验完整快照。页面指纹代表产生该版本的写入批次，版本覆盖起止日与条数指整条序列。跨库研究还应保存所用切片摘要。
- `sync_reference(a, b, codes)` 返回日历及各代码的独立指纹。重跑时给 `get_trade_days` 和 `get_split_dividend` 传 `snapshot=`。不指定时选最近写入且覆盖全区间的本地快照。
- 财报支持 7001、7002、7003、7004 和有可靠公告日的 7008。注明来源文件指纹。当前文件可能缺历史修订版本，不能等同于当时的完整数据库。ST 和成分来自本机生效事件，须核对事件文件在待研究时期的更新覆盖。
- `import_universe` 要求包含 `kind`、`coverage_start`、`coverage_end`、`evidence`、真值 `complete` 和 `includes_delisted`、`records`。记录包含 symbol、kind、listed、delisted，未退市填 null。退市当日起剔除。`get_all_securities("stock", date, snapshot=...)` 或 `"etf"` 按快照查询。声明必须有可复核来源，导入不能证明其真实完整。
- 有完整历史行业档案时可用 `import_industry(security, records, evidence=..., through=...)` 导入按生效日递增的 industry、announced、effective 记录。再用 `get_industry(security, date, snapshot=...)` 查询。默认缺资料时拒绝。禁止拿今天的行业、名单、基金表现填历史。
- `/api/v2/hub` 下 GET 有 status、health、bars、versions、compare、history、check。POST 有 sync 和 reference。接口明细见本机 [OpenAPI](http://127.0.0.1:7268/docs)。不支持在网页指定文件路径或密钥。

## Financial-API

[官方 Python 文档](https://github.com/Hithink-Tech-Org/Financial-API/blob/main/python/README.md)区分本地 MarketDB 和远端取数。这里使用仓库版本 `850d0e70d592163a0e2a1b62347a75214f2a11f8` 的本地 SDK，隔离安装于 `var/qdata1/sdk`，没有改动原量化虚拟环境。本地已有授权副本时，在根目录执行下例并替换文件路径。

~~~powershell
.venv-v2/Scripts/python.exe -B scripts/v2_hub_marketdb.py --db "D:/data/market.duckdb" --symbol 600519.SH --start 2026-11-02 --end 2026-11-30
~~~

按官方库结构只读提取人民币、1d、未复权记录，校验行情后单独入库，来源选「同花顺本地副本」回看。不会从远端自动拉数据。未验证服务授权、真实覆盖、额度或费用。远端需要官方授权且在本项目使用前须确认费用边界。安装本地 SDK 不会授予数据权限。

## 真实双源工程验收

~~~powershell
.venv-v2/Scripts/python.exe -B scripts/v2_hub_acceptance.py --runtime var/qdata1/acceptance
~~~

显式请求本机数据服务和文件。加 `--output 新文件.json` 可保留逐笔回执，拒绝覆盖已有报告。验收脚本固定三个对照样本，不改变可查范围。每天收盘用含当日的 20 日均线，目标为 50% 或现金，下一交易日开盘模拟撮合，10 万元、整手和前 20 日均量约束。仅适用于已核实无权益事件、非 ST 主板股和普通宽基 ETF 的示例窗口。买卖各千一为成本代理，未建模最低佣金、分项税费、滑点与排队。未证明策略有效，不产生实盘指令。
