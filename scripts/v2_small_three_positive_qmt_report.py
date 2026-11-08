"""Summarize observed QMT evidence; never manufacture backtest performance."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'var/quantradar2/research/small-three-positive'
PROBE = OUT / 'qmt-probe'


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def main():
    state = read(PROBE / 'historical-state/manifest.json')
    finance = read(PROBE / 'rpc/finance-official-fields.json')
    ordinal = finance['date'].index(20190102)
    assert finance['stock'][0] == '600381.SH'
    indicator_report = datetime.fromtimestamp(finance['value'][11][ordinal] / 1000,
                                              timezone(timedelta(hours=8))).date().isoformat()
    raw_income = read(PROBE / 'files/600381_7002-after-download.json')
    annual = next(r for r in raw_income if r['report_date'].startswith(indicator_report))
    conflict = {'security': finance['stock'][0], 'asof': '2019-01-02',
                'indicator_report_period': indicator_report,
                'indicator_announcement_timestamp_ms': finance['value'][10][ordinal],
                'indicator_value_field': finance['field'][9],
                'indicator_value': finance['value'][9][ordinal],
                'same_period_income_announcement': annual['announce_date'][:10],
                'interpretation': 'Indicator announce_time exposes a report period before the income announcement; cannot qualify as causal financial input'}
    assert indicator_report == '2018-12-31'
    assert conflict['same_period_income_announcement'] > conflict['asof']
    inventory = read(PROBE / 'file-inventory.json')
    minute_gaps = [r['symbol'] for r in inventory['prices']
                   if r['operation'] == 'minute' and (r.get('first') or '') > '2019-01-02']
    summary = {'status': 'INCOMPLETE_EXTERNAL_QMT_DATA_GAPS',
               'request': {'start_date': '2019-01-01', 'end_date': '2025-12-31',
                           'initial_cash': 100000, 'rules': 'original user strategy unchanged'},
               'historical_state_snapshot': state, 'financial_asof_conflict': conflict,
               'factor_query': read(PROBE / 'rpc/factor-samples.json'),
               'minute_coverage_gaps': minute_gaps,
               'minute_download_attempts': read(PROBE / 'gateway-index.json'),
               'tests': {'command': '.venv-v2/Scripts/python.exe -m pytest tests/v2/test_qmt_history.py tests/v2/test_research_check.py -q',
                         'passed': 8, 'warnings': ['existing Starlette/httpx TestClient deprecation']},
               'backtest_executed': False, 'performance': None,
               'remaining_external_inputs': [
                   'QMT or authorized export with 2019-2025 trade-time prices and suspension/limit facts',
                   'Publication-dated financials sufficient for exact PB, deducted ROE and operating-cashflow/revenue signs, including missing-value and revision semantics'],
               'software_remaining_after_data': [
                   'Integrate frozen dynamic universe, historical status and validated financial query into offline preparation/provider',
                   'Validate 09:35 native execution then run and audit original strategy'],
               'no_strategy_changes': True, 'no_live_orders': True}
    summary['evidence_files'] = {str(p.relative_to(OUT)): hashlib.sha256(p.read_bytes()).hexdigest()
                                 for p in sorted(PROBE.rglob('*.json'))}
    (OUT / 'QMT_AUDIT.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2,
                                                 allow_nan=False), encoding='utf-8')
    report = f'''# 小盘三正策略：QMT 数据补齐核验

回测要求已确认：2019-01-01—2025-12-31，初始资金 100,000 元；保留 Gyron 原策略。
状态：尚未执行策略回测，无收益率、净值、回撤或成交结果。现有 QMT 未补齐全部必要数据。

## 已完成的实际补充

通过 QMT 原生数据管理下载“过期合约列表”“板块成份股”，并为 600381 下载全部财务原表；界面均显示下载完成。通过现有数据专用网关请求补充 2019-01-02、2025-12-31 的股票/ETF 分钟样本。没有修改网关源码、重启既有服务或调用交易端点。

- 399317 历史成分：{state['index_transitions']:,} 条变更，已按加入/移除的生效日期重建。
- 历史 ST：{state['st_transitions']:,} 条变更，涉及 {state['st_symbols']:,} 只证券，支持正常、ST、*ST、PT 状态切换。
- QMT 官方交易日历：{state['trading_days']:,} 个交易日；首日 {state['first']['date']} 成分 {state['first']['members']:,} 只，末日 {state['last']['date']} 成分 {state['last']['members']:,} 只。
- 冻结成分和 ST 变更文件后，全部研究日期的成员列表及成员 ST 状态与实时源重建结果相同。日期边界、未来上市证券排除、冲突记录拒绝及原有回测数据检查共 8 项测试通过。

`backend/quantradar2/qmt_history.py` 是文件时点读取模块；尚未把它当作完整动态回测准备功能上线，也没有放开原有财务/分钟数据检查。

## 仍然不能可靠执行的部分

1. **财务可见时点冲突**：原生研究 RPC `getFinancialData(reportType="announce_time")` 在 {conflict['asof']} 对 600381 返回报告期 {indicator_report} 的主要指标，`du_return_on_equity={conflict['indicator_value']:.8g}`。该指标表的公告时间戳等于报告期末；同一报告的利润表实际公告日期为 {conflict['same_period_income_announcement']}。补充财务原表后问题仍在，不能直接当作无未来数据输入。
2. **三正字段尚未精确对齐**：聚宽 `inc_return` 是扣除非经常损益后的 ROE，不是利润增长率或普通 ROE；`ocf_to_revenue` 分母是营业收入。QMT 已验证普通财务字段有值，但官方字段样本中的扣非 EPS 存在整段零值，候选扣非 ROE 字段返回缺失或口径未对齐。不能把零值当有效财务指标，或用普通 ROE 替代原条件。因子查询直接返回空的 field/date/value；本机旧因子目录只有配置，未建立有效的 2019—2025 年数据面板。
3. **9:35 行情覆盖不足**：补充后取得 600381 在 2025-12-31 的 10 根有效分钟线，包含 paused 字段；2019-01-02 样本仍为空或报“缺少截至时间内可见成交价格”。ETF 样本的部分网关查询超时；本地分钟文件也没有覆盖完整研究期。不能把日线开盘或收盘价当作原来的 9:35 成交价。
4. **SDK/原生探测限制**：旧版自带 SDK 导入时进程退出码 -1073741819；本机新版 SDK 无法连接 58610。QMT 编辑器中的独立数据脚本未产出接口数据，独立进程日志显示开始后结束，不能把空输出写成接口测试成功。已成功的原始文件读取、58600 研究 RPC 和 58621 数据网关结果分别留档。

## 原策略规则核对

先从当日历史 399317 成分中去 ST，取市值最小的 10%，然后 dropna 并筛 PB、扣非 ROE、经营现金流/营业收入均为正；在最前 36 只中优先保留原持仓，最多选择 30 只。每只新股票使用总资产的约 1%，至少一手，并不每日等权再平衡；三只基金按原顺序每日各追加约 1%，每次追加前检查 5% 现金阈值。原 fallback 000012.XSHG 也保留，若触发则需要单独验证其可交易性。

以上数据缺口会改变选股与成交，不能靠改股票池、删去三正条件、使用最新财务值或把交易时刻改成收盘来宣称完成原策略回测。

完整证据索引：`QMT_AUDIT.json`；冻结历史状态：`qmt-probe/historical-state/manifest.json`；原始响应与补充记录：`qmt-probe/rpc`、`qmt-probe/gateway-index.json`。

官方口径参考：[QMT 行情与财务接口](https://dict.thinktrader.net/innerApi/data_function.html)、[聚宽官方财务字段定义](https://github.com/JoinQuant/jqdatasdk/blob/master/jqdatasdk/finance_tables.py)。
'''
    (OUT / 'QMT_DATA_REPORT.md').write_text(report, encoding='utf-8')
    print(json.dumps({'status': summary['status'], 'historical_trading_days': state['trading_days'],
                      'report': str(OUT / 'QMT_DATA_REPORT.md'), 'backtest_executed': False}, ensure_ascii=False))


if __name__ == '__main__':
    main()
