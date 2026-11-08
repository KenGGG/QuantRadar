"""Publish actual audited results, never substitute source-article numbers."""
import argparse,hashlib,json
from pathlib import Path
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'var/quantradar2/research/small-three-positive'
DOC=ROOT/'docs/research/small-three-positive'
def read(p):return json.loads(p.read_text(encoding='utf-8'))
def main():
    ap=argparse.ArgumentParser();ap.add_argument('run_id');ap.add_argument('replay_id');args=ap.parse_args()
    run=ROOT/'var/quantradar2/runs'/args.run_id;replay=run.parent/args.replay_id
    source=(run/'strategy.py').read_text(encoding='utf-8')
    assert source==(ROOT/'examples/v2/small_three_positive_joinquant.py').read_text(encoding='utf-8')
    intake=read(OUT/'intake.json');assert source==intake['strategy']['source']
    assert read(run/'completion.json')['status']==read(replay/'completion.json')['status']=='SUCCEEDED'
    comparisons={}
    for name in ['daily_records.csv','daily_positions.csv','trades.csv','dividend_split_events.csv','selection_audit.json','financial_queries.json']:
        if not (run/name).exists():continue
        digest=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
        assert digest(run/name)==digest(replay/name),name
        comparisons[name]=digest(run/name)
    audit=read(OUT/'INDEPENDENT_AUDIT.json');assert audit['status']=='PASSED' and audit['run_id']==args.run_id
    browser=read(OUT/'browser/ACCEPTANCE.json');assert browser['status']=='PASSED'
    daily=pd.read_csv(run/'daily_records.csv');positions=pd.read_csv(run/'daily_positions.csv');trades=pd.read_csv(run/'trades.csv')
    nav=np.r_[100000,daily.total_value.to_numpy()];dd=1-nav/np.maximum.accumulate(nav);trough=int(np.argmax(dd));peak=int(np.argmax(nav[:trough+1]))
    dates=['2019-01-01']+daily.date.str[:10].tolist();end=float(nav[-1]);annual=(end/100000)**(250/len(daily))-1
    years=[];previous=100000.
    for year,group in daily.groupby(daily.date.str[:4]):
        value=float(group.total_value.iloc[-1]);years.append({'year':year,'return_pct':100*(value/previous-1),'ending_value':value});previous=value
    funds={'511220.XSHG','518880.XSHG','513500.XSHG'}
    fund_trades={s:int((trades.iloc[:,1]==s).sum()) for s in sorted(funds)}
    last=positions[positions.date.str[:10]==dates[-1]]
    fund_value=float(last[last.code.isin(funds)].value.sum());stock_value=float(last[~last.code.isin(funds)].value.sum())
    dataset=read(run/'prepared/dataset.json');config=read(run/'effective_config.json')
    result={'run_id':args.run_id,'replay_id':args.replay_id,'url':'http://127.0.0.1:7242/?run='+args.run_id,
        'strategy_revision_id':intake['strategy']['revision_id'],'strategy_source_sha256':hashlib.sha256(source.encode()).hexdigest(),
        'start':'2019-01-01','end':'2025-12-31','initial_cash':100000,'days':len(daily),
        'ending_value':end,'profit':end-100000,'return_pct':100*(end/100000-1),'annualized_250_pct':100*annual,
        'max_drawdown_pct':100*float(dd.max()),'drawdown_range':[dates[peak],dates[trough]],
        'benchmark':'000300.XSHG','benchmark_return_pct':float(daily.benchmark_returns_pct.iloc[-1]),
        'years':years,'trades':len(trades),'total_fees':float(trades.cost.sum()),'fund_trade_counts':fund_trades,
        'ending_allocation':{'stocks':stock_value,'funds':fund_value,'cash':float(daily.cash.iloc[-1])},
        'stock_scope':dataset['stock_scope'],'securities':len(dataset['symbols']),'missing_files':dataset['missing'],
        'limitations':dataset['limitations'],'settings':config['settings'],'engine_policy':config['engine_policy'],'independent_audit':audit,
        'offline_replay':{'network_fallback':False,'identical_files':comparisons},'browser':browser,'status':'COMPLETED_DAILY_APPROXIMATION'}
    OUT.joinpath('RESULT.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    DOC.mkdir(parents=True,exist_ok=True)
    text=f'''# 小盘三正：沪深 A 股日线近似回测

这是实际运行原策略得到的日线近似结果，非真实 9:35 成交回测，也不是与聚宽历史业绩精确一致的复现。

[在 QuantRadar 查看结果]({result['url']})。任务 `{args.run_id}`，离线重放 `{args.replay_id}`。

| 指标 | 结果 |
|---|---:|
| 期间 | 2019-01-01—2025-12-31 |
| 官方交易日 | {len(daily)} |
| 初始资金 | 100,000.00 元 |
| 期末资产 | {end:,.2f} 元 |
| 净收益 | {end-100000:,.2f} 元 |
| 累计收益 | {result['return_pct']:.2f}% |
| 年化收益（250 交易日） | {annual*100:.2f}% |
| 最大收盘回撤 | {result['max_drawdown_pct']:.2f}% |
| 回撤区间 | {dates[peak]}—{dates[trough]} |
| 沪深300收益 | {result['benchmark_return_pct']:.2f}% |
| 成交笔数 | {len(trades)} |
| 佣金及印花税 | {result['total_fees']:,.2f} 元 |

| 年度 | 收益 | 年末资产 |
|---|---:|---:|
'''+''.join(f"| {r['year']} | {r['return_pct']:.2f}% | {r['ending_value']:,.2f} 元 |\n" for r in years)+f'''
原源码修订 `cc0eac953c1342e3b0e7d54da057649e` 保持不变。按用户后续要求，先从历史成分中排除北交所，再执行非 ST、前10%小市值、dropna、PB/扣非ROE/现金流比率三正、前36名与持仓优先选30只。每只1%预算、股票最低100股金额、原三只ETF逐日投入和5倍预算现金门槛保留。按股数及资金可成交情况处理，不强行补足目标仓位。

期末股票 {stock_value:,.2f} 元、ETF {fund_value:,.2f} 元、现金 {float(daily.cash.iloc[-1]):,.2f} 元。策略设100份预算并不等于100只股票；最多选择30只股票，ETF可逐日累积。

ETF成交笔数：511220为{fund_trades['511220.XSHG']}笔、518880为{fund_trades['518880.XSHG']}笔、513500为{fund_trades['513500.XSHG']}笔。511220按当时价格和100份整手计算，1%预算不足时原策略不能成交；没有为买入它而修改预算或最小单位。

数据覆盖 {len(dataset['symbols'])} 个沪深证券，恢复81只缺失本地日线证券，包括退市股票。QMT历史成分和ST变更逐日冻结，PB和市值使用历史股本及当时价格；财务报告按同报告实际公告日对齐，扣非净利润字段与四组发行人报告校准。`300114.SZ` 五类财务文件缺失，保留NaN并按原策略排除，不以零或普通ROE替代。股票行情及财务快照不含北交所证券，北交所不进入选股或交易。

'''+''.join('- '+s+'\n' for s in dataset['limitations'])+'''
- 成交与费用沿用冻结的原生 BulletTrade 配置和原源码 MarketOrderStyle 保护价格；完整参数见 effective_config.json。没有调参选择最优结果。科创板200股起、1股递增；预算不足不抬高投入、不制造100股买入，依据[上交所投教规则](https://edu.sse.com.cn/tib/qa/)。
- 现金红利沿用原生除息事件记账，股票默认预提20%红利税、基金免税；不是逐笔还原实际支付日和最终持有期税负。
- 本次费用模型为股票/基金佣金双向万三、每笔最低5元；股票卖出印花税全区间千一，基金无印花税。这是冻结模型参数，不是逐日复原历史费率。未显式设置滑点时使用原生默认（单边0.123%）及源码保护价裁剪；ETF保护价为当时观察价。

独立校验1699天选股、1%预算、现金与持仓净值；北交所成交为零；持仓期间无未建模配股事件。离线重放的交易、每日资产、每日持仓、权益事件、选股审计与查询审计逐字节一致，无联网回退。真实页面桌面/手机布局、指标与CSV、近似标识、下载及原生报告验收通过。

原始证据在 `var/quantradar2/research/small-three-positive/RESULT.json`、`INDEPENDENT_AUDIT.json`、`browser/ACCEPTANCE.json`；完整CSV、财务查询审计、选股审计、冻结输入ZIP和配置可在结果页导出。原生与应用年化约定可能不同，本页统一使用250交易日年化。
'''
    (DOC/'REPORT.md').write_text(text,encoding='utf-8');(DOC/'RESULT.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    for name in ['CACHE_REUSE_AUDIT.json','INDEPENDENT_AUDIT.json','schema_calibration.json']:(DOC/name).write_bytes((OUT/name).read_bytes())
    print(json.dumps({k:result[k] for k in ['ending_value','return_pct','annualized_250_pct','max_drawdown_pct','benchmark_return_pct','url']}))

if __name__=='__main__':main()
