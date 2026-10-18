"""Offline no-cooldown comparison; separate report-sequence diagnostic."""
import json
import hashlib
from pathlib import Path
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'docs/research/hj-seven-holding-study'
OUT=ROOT/'docs/research/hj-etf-no-cooldown-check'
REPORTED={'510300':(116,114,.0034,.46),'510050':(107,106,-.0053,.42),
          '510500':(126,126,.0213,.56),'159915':(82,81,.0489,.57),
          '159949':(108,108,.0326,.53),'588000':(34,33,.0637,.61),
          '512100':(165,164,.0324,.57)}


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    files=sorted((BASE/'data-check').glob('*-bars.json'))
    hashes={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    rows=[]
    for path in files:
        symbol=path.name.split('-')[0]
        data=pd.DataFrame(json.loads(path.read_text(encoding='utf-8'))).sort_values('date')
        # Match report's truncated input and record-index counting, only as a diagnostic.
        for start,end,label in [('2019-01-02','2026-10-14','2019_record_diagnostic'),
                                ('2015-01-05','2026-10-16','2015_report_record_diagnostic')]:
            f=data[(data.date>=start)&(data.date<=end)].reset_index(drop=True)
            # Original study includes pre-start warmup; report starts rolling after 20 input rows.
            source=data[data.date<=end].reset_index(drop=True) if start.startswith('2019') else f
            ratio=source.amount/source.amount.shift(1).rolling(20).mean()
            for i in range(20,len(source)):
                if source.iloc[i].date<start or ratio.iloc[i]<2:continue
                complete=i+20<len(source)
                buy=float(source.iloc[i+1].open) if i+1<len(source) else None
                sell=float(source.iloc[i+20].close) if complete else None
                rows.append(dict(scenario=label,symbol=symbol,signal_date=source.iloc[i].date,
                                 entry_date=source.iloc[i+1].date if buy else None,entry_open=buy,
                                 exit_date=source.iloc[i+20].date if complete else None,exit_close=sell,
                                 event_return=sell/buy-1 if complete else None,
                                 mae=min(0.,float(source.iloc[i+1:i+21].low.min()/buy-1)) if complete else None))
    events=pd.DataFrame(rows)
    events.to_csv(OUT/'record_diagnostic_events.csv',index=False,encoding='utf-8-sig')
    sums=[]
    for scenario,g in events.groupby('scenario'):
        for symbol in ['ALL']+sorted(g.symbol.unique()):
            z=g if symbol=='ALL' else g[g.symbol==symbol]
            q=z.dropna(subset=['event_return'])
            r=dict(scenario=scenario,symbol=symbol,signals=len(z),complete=len(q),mean=q.event_return.mean(),
                   median=q.event_return.median(),win_rate=(q.event_return>0).mean(),worst_mae=q.mae.min())
            if symbol!='ALL' and scenario.startswith('2015'):
                a,b,c,d=REPORTED[symbol[:6]]
                r.update(report_signals=a,report_complete=b,report_mean=c,report_win_rate=d,
                         signal_count_difference=len(z)-a,complete_count_difference=len(q)-b,mean_difference=r['mean']-c)
            sums.append(r)
    summary=pd.DataFrame(sums)
    summary.to_csv(OUT/'summary.csv',index=False,encoding='utf-8-sig')
    suspicious=events[(events.symbol=='510500.XSHG') & events.scenario.str.startswith('2015')].sort_values('event_return',ascending=False).head(8)
    suspicious.to_csv(OUT/'510500_extreme_events.csv',index=False,encoding='utf-8-sig')
    original=pd.read_csv(ROOT/'docs/research/hj-etf-difference-audit/summary.csv')
    main=original[(original.symbol=='ALL') & original.scenario.isin(['step1_frozen_raw','supplement_raw_no_cooldown'])]
    table=summary[(summary.scenario.str.startswith('2015')) & (summary.symbol!='ALL')]
    lines=['# 取消60根冷却：与新报告的复现比较','',
           '本轮只取消冷却，不优化阈值或持有期。主结论使用官方归档日历；为接近新报告，另列2015—2026-10-16的自身记录序列诊断，明确不作为官方日历合格回测。原始快照不变，不查询QMT、不训练、不提交Git。','',
           '## 原研究区间：官方日历主结果','',
           '|规则|信号数|成熟20日事件|平均收益|中位收益|胜率|最差MAE|',
           '|---|---:|---:|---:|---:|---:|---:|']
    for r in main.itertuples():
        lines.append(f'|{r.scenario}|{r.signals}|{r.complete}|{r.mean_return:.4%}|{r.median_return:.4%}|{r.win_rate:.4%}|{r.worst_mae:.4%}|')
    lines += ['', '固定112信号对照中，2021-02-24的159915信号此前20个官方交易日缺2021-02-08。无冷却主结果449次包含111个冻结共有信号及338个新增，排除该1次有前窗缺口的冻结信号。因此112→449不全是冷却效应。对严格合格冻结子集111次/110成熟（均值5.1074%、中位2.5841%、胜率65.4545%），无冷却增加338次；成熟均值下降1.3017个百分点。子集保留原冷却锚点，不是重新挑选策略参数。',
              '如果严格沿用原先按交易记录计算前20日、不加新的前窗完整性过滤，仅删除冷却，则2019七ETF共有451信号、450成熟事件，均值3.7605%、中位0.9504%、胜率54.8889%、最差MAE−25.8402%。与严格日历449次相差2次159915信号，均由缺口后的前窗处理产生。该数字单列为原记录算法诊断，不替代官方日历主结果。',
              '', '## 接近新报告区间：七ETF逐证券对照','',
              '以下完全沿用新报告的自身记录计数法：2015-01-05开始截取，再等待20根记录；信号后第1根开盘买，第20根收盘卖，无冷却、无费用。仍使用QuantRadar未复权价；报告使用前复权，故收益不要求逐位相等。缺失日会被跳过，本表仅诊断报告口径。', '',
              '|ETF|本次/报告信号|本次/报告成熟|本次平均|报告平均|差值百分点|本次/报告胜率|',
              '|---|---:|---:|---:|---:|---:|---:|']
    for r in table.itertuples():
        lines.append(f'|{r.symbol[:6]}|{r.signals}/{int(r.report_signals)}|{r.complete}/{int(r.report_complete)}|{r.mean:.4%}|{r.report_mean:.2%}|{r.mean_difference*100:+.4f}|{r.win_rate:.2%}/{r.report_win_rate:.0%}|')
    report7=(114*.0034+106*(-.0053)+126*.0213+81*.0489+108*.0326+33*.0637+164*.0324)/732
    own=summary[(summary.scenario.str.startswith('2015')) & (summary.symbol=='ALL')].iloc[0]
    lines += ['',f'新报告剔除510180后七ETF成熟事件732次，用已四舍五入的单ETF均值加权约{report7:.4%}；本次七ETF成熟{int(own.complete)}次、均值{own["mean"]:.4%}、中位{own["median"]:.4%}、胜率{own.win_rate:.4%}。报告未提供七ETF合并中位数，不能从单ETF均值恢复。',
              '', '## 结论及510500异常', '',
              '取消冷却后，七只共有ETF的总信号数与成熟数全部逐ETF匹配新报告；四只ETF（510050、159915、159949、588000）的平均收益按报告两位小数精度也相同。因此信号算法与大部分逐笔收益统计大致复现，但不是全池收益已精确对齐。',
              '510500原价快照存在明显跨段价格断点：2015-04-10买入2.165，记录序列20日退出2015-05-11收盘8.714，产生+302.4942%事件收益；2015-04-15开盘8.100，相比此前保存记录收盘跳升261.1235%，中间4月13—14日缺失。该302.49%超过新报告全池最大单笔77.31%。这说明未复权历史跨价格断点不能直接作为可实现收益；具体合并、折算或数据拼接口径缺权益证据，不能断言是哪种原因。本轮不自造因子修正、不删除该事件优化结果。该事件本身对510500原价平均值贡献2.4007个百分点，足以显著影响总均值。',
              '510300均值差−0.1965个百分点，512100差−0.1744个百分点；存在价格/权益口径差异的可能，但缺新报告日线和因子，不能确认逐笔原因。七ETF均值2.6683%与报告七ETF加权约2.3780%相差约0.2902个百分点，不应只据此认定完全一致。',
              '', '新报告全部八ETF20日843成熟事件，平均1.90%、中位0.21%、胜率50.9%；其中510180的111次均值−1.22%。不能将原2019七ETF无冷却均值直接与1.90%作同口径比较。',
              '', '所有收益均为事件收益，允许重叠机会；不代表资金组合收益。此处没有复现报告B的单仓资金曲线。MAE为持有期最低价相对买入开盘价的最差跌幅，非组合回撤。前复权因子及510180离线行情仍缺；信号日期只能在QuantRadar内比较，跨报告不能逐笔验证。',
              '', '产物：summary.csv逐ETF指标，record_diagnostic_events.csv完整自身序列诊断明细；官方日历主结果与逐笔证据见../hj-etf-difference-audit。']
    (OUT/'REPORT.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    assert all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==h for p,h in hashes.items())
    (OUT/'verification.json').write_text(json.dumps(dict(input_hashes_unchanged=True,sha256=hashes),indent=2),encoding='utf-8')
    print(summary.to_string(index=False))
    print('Report seven ETF approximate mean:',report7)


if __name__=='__main__':main()
