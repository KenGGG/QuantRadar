"""Offline attribution audit. Never imports a provider or refreshes data."""
import hashlib
import json
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'docs/research/hj-etf-difference-audit'
BASE = ROOT / 'docs/research/hj-seven-holding-study'
END = '2026-10-14'


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    inputs = [BASE/'current_signals.csv', BASE/'holding_events.csv',
              ROOT/'docs/research/etf-volume-event-study/calendar.csv',
              ROOT/'docs/research/hj-etf-01-phase2/ten_etf_raw.csv']
    inputs += sorted((BASE/'data-check').glob('*.json'))
    before = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs}
    signals = pd.read_csv(inputs[0])
    assert len(signals) == 112 and not signals.event_id.duplicated().any()
    cal = pd.read_csv(inputs[2]).date.tolist()
    pos = {d:i for i,d in enumerate(cal)}
    bars = {}
    gaps = []
    actions = []
    for symbol in sorted(signals.symbol.unique()):
        f = pd.DataFrame(json.loads((BASE/'data-check'/f'{symbol}-bars.json').read_text(encoding='utf-8')))
        assert not f.date.duplicated().any()
        f = f[f.date <= END].sort_values('date').set_index('date')
        bars[symbol] = f
        for day in cal:
            if max('2019-01-02', f.index.min()) <= day <= END and day not in f.index:
                gaps.append({'symbol':symbol,'date':day})
        for a in json.loads((BASE/'data-check'/f'{symbol}-actions.json').read_text(encoding='utf-8')):
            actions.append({'symbol':symbol, **{k:a.get(k) for k in ['date','cash_per_share','scale_factor','qmt_dr']}})

    def evaluate(sample, label):
        rows = []
        for e in sample.itertuples():
            f = bars[e.symbol]
            i = pos[e.signal_date]
            entry = cal[i+1] if i+1 < len(cal) else None
            exit_day = cal[i+20] if i+20 < len(cal) else None
            expected = cal[i+1:i+21]
            missing = [d for d in expected if d <= END and d not in f.index]
            status = 'complete'
            if not exit_day or exit_day > END: status = 'right_censored'
            elif missing: status = 'missing_session'
            buy = float(f.loc[entry,'open']) if entry in f.index else None
            sell = float(f.loc[exit_day,'close']) if status == 'complete' else None
            r = sell/buy-1 if sell is not None else None
            mae = min(0., float(f.loc[expected,'low'].min()/buy-1)) if status == 'complete' else None
            crossing = [a for a in actions if a['symbol']==e.symbol and entry and exit_day and entry<a['date']<=exit_day]
            rows.append(dict(scenario=label,event_id=e.event_id,symbol=e.symbol,signal_date=e.signal_date,
                             entry_date=entry,entry_open=buy,exit_date=exit_day,exit_close=sell,
                             status=status,missing_dates=';'.join(missing),event_return=r,mae=mae,
                             action_dates=';'.join(a['date'] for a in crossing)))
        return pd.DataFrame(rows)

    frozen = evaluate(signals,'step1_frozen_raw')
    old = pd.read_csv(BASE/'holding_events.csv')
    old = old[old.horizon==20]
    matched = frozen.merge(old,on='event_id',suffixes=('_audit','_archive'),validate='one_to_one')
    matched['return_difference'] = matched.event_return-matched['return']
    assert len(matched)==112
    assert matched.return_difference.dropna().abs().max()<1e-12
    assert (matched.entry_date_audit==matched.entry_date_archive).all()
    assert (matched.exit_date.fillna('')==matched.target_date.fillna('')).all()
    assert ((matched.status=='complete')==matched.complete).all()
    assert (matched.entry_open_audit-matched.entry_open_archive).abs().max()<1e-12
    matched.to_csv(OUT/'step1_archive_parity.csv',index=False,encoding='utf-8-sig')

    # Separate supplementary raw-price diagnostic; not a substitute for steps 2/3.
    candidates=[]
    rejected=[]
    for symbol,f in bars.items():
        dates=f.index.tolist()
        for i,d in enumerate(dates):
            if d<'2019-01-02' or i<20: continue
            preceding=cal[max(0,pos[d]-20):pos[d]]
            missing=[x for x in preceding if x not in f.index]
            if missing:
                rejected.append(dict(symbol=symbol,date=d,missing_dates=';'.join(missing)))
                continue
            average=float(f.loc[preceding,'amount'].mean())
            if average>0 and f.loc[d,'amount']>=2*average:
                candidates.append(dict(event_id=symbol+'-'+d,symbol=symbol,signal_date=d))
    candidate=pd.DataFrame(candidates)
    extra=evaluate(candidate,'supplement_raw_no_cooldown')
    ids=set(signals.event_id)
    strict_frozen=frozen[frozen.event_id.isin(set(candidate.event_id))].copy()
    strict_frozen['scenario']='supplement_raw_strict_cooldown_frozen_subset'
    diff=candidate.copy()
    diff['difference']=diff.event_id.map(lambda x:'shared' if x in ids else 'added_without_cooldown')
    absent=signals[~signals.event_id.isin(set(candidate.event_id))][['event_id','symbol','signal_date']].copy()
    absent['difference']='frozen_not_in_strict_rescan'
    pd.concat([diff,absent]).to_csv(OUT/'supplement_signal_date_differences.csv',index=False,encoding='utf-8-sig')
    all_events=pd.concat([frozen,strict_frozen,extra])
    all_events.to_csv(OUT/'event_details.csv',index=False,encoding='utf-8-sig')
    summaries=[]
    for label,g in all_events.groupby('scenario'):
        for symbol in ['ALL']+sorted(g.symbol.unique()):
            z=g if symbol=='ALL' else g[g.symbol==symbol]
            q=z[z.status=='complete']
            summaries.append(dict(scenario=label,symbol=symbol,signals=len(z),complete=len(q),
                                  censored=int((z.status=='right_censored').sum()),gap_blocked=int((z.status=='missing_session').sum()),
                                  mean_return=q.event_return.mean(),median_return=q.event_return.median(),
                                  win_rate=(q.event_return>0).mean(),worst_mae=q.mae.min()))
    summary=pd.DataFrame(summaries)
    summary.to_csv(OUT/'summary.csv',index=False,encoding='utf-8-sig')
    pd.DataFrame(gaps,columns=['symbol','date']).to_csv(OUT/'missing_sessions.csv',index=False)
    pd.DataFrame(rejected).to_csv(OUT/'lookback_gap_rejections.csv',index=False)
    pd.DataFrame(actions).to_csv(OUT/'archived_actions.csv',index=False)
    text=['# 宽基ETF放量2倍：离线差异归因审计','',
          '研究截止2026-10-14，起点2019-01-02；冻结七ETF112次信号，第一轮不重新选样。独立产物，不覆盖旧研究。',
          '', '## 可验证结果','',
          '|场景|信号|完整20日|尾部未成熟|缺口阻断|平均收益|中位收益|胜率|最大不利波动|',
          '|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for r in summary[summary.symbol=='ALL'].itertuples():
        text.append(f'|{r.scenario}|{r.signals}|{r.complete}|{r.censored}|{r.gap_blocked}|{r.mean_return:.4%}|{r.median_return:.4%}|{r.win_rate:.4%}|{r.worst_mae:.4%}|')
    text += ['', '收益为事件等权算术统计，未计费用、分红现金与拆分份额；最大不利波动=min(0, 持有20个官方交易日内最低价/买入开盘价−1)，含买入日。不是组合最大回撤。',
             '', '## 五步结论', '',
             '1. 同信号同原价：112行与七ETF冻结持有期表逐笔核对；入场日/价、目标退出日、完整性与收益均复现，误差小于1e-12。逐笔表含买入价、退出价、收益、MAE、权益跨越日期。完整样本与尾部事件分开，未为补足样本使用10月15—16日。',
             '2. 只换新报告前复权价格：BLOCKED。用户确认没有其他附件；正文只有汇总，缺原始前复权OHLC、因子、逐笔信号与版本。信号固定112，但有效数、均值、中位数、胜率及MAE不可识别。不能用自制复权替代新报告。',
             '3. 同新报告数据取消冷却：BLOCKED。附加原价无冷却诊断仅用于展示QuantRadar同一快照上的变化，不属于步骤2→3归因链。完整日期增减见supplement_signal_date_differences.csv；此前20个官方交易日缺任何一日即拒绝计算，不自动向前补行。',
             '附加表另列冻结集合通过严格前20日日历检查的111次子集（不是重选第一轮）。无冷却449次与该子集比较，避免把缺口拒绝效应混作冷却效应；449=111共有+338新增。被冻结但未通过严格重扫的是159915的2021-02-24，原因是前20日缺2021-02-08。该子集保留原冻结冷却锚点，不声称是严格日历下从头重扫后的冷却样本。',
             '4. 扩至2015年：BLOCKED。缺新报告行情及2015—2018官方冻结日历；现有归档日历始于2018-11-01。不得以510300行情行号替代官方日历。',
             '5. 单独加入510180：BLOCKED。新报告没有逐笔或行情附件，七ETF快照未包含510180；不与前四步混合。',
             '', '## 新旧报告共有信号逐笔比较', '',
             '无法识别新报告共有信号集合：汇总不能反推出信号日期和成交价。event_details.csv提供完整112次QuantRadar侧待匹配记录；step1_archive_parity.csv为QuantRadar内部复现证据，不能称为两份报告逐笔对账。新报告侧不能填零或假定相同。',
             '', '## 已确认差异来源与未确认项', '',
             '- 样本：新报告2015-01-05—2026-10-16、八ETF、无60根冷却；本轮2019-01-02—2026-10-14、七ETF、112冻结信号。新报告849总信号/843成熟20日事件、均值1.90%不能与112直接相减解释策略改善。',
             '- 计日：新报告使用ETF自身记录跳过缺失日；本轮用官方日历，第20日=信号日之后第20个官方交易日，缺口阻断。新报告声称缺口不影响自身序列，是与本轮要求不一致的计数口径。',
             '- 数据版本：archive_parity.json记录更新OHLC差异0，成交额7643行、成交量1527行变化；这是旧版111与新版112不可混用的证据，新增创业板2021-02-24。保存audit.json中的DAT哈希只是冻结版本身份，未证明与candle_query同源同版；本轮不接触QMT服务。',
             '- 成交额：新报告声明field19真实成交额；QuantRadar解析器标注amount为上游缩放约定，不直接认定为元。固定倍数缩放不影响2倍比例，时变缩放、版本修订或字段差异会影响信号。未取得新报告逐日amount，无法量化；本轮不增加2000万元过滤。',
             '- 前复权：只有adjustType=1声明，缺基准日、算法、因子和精度。同一持有段若仅乘共同常数收益不变；跨权益日或非纯比例算法才需逐笔解释，不能笼统认定全部差额来自复权。',
             '- 权益：archived_actions.csv保留QMT权益记录及浮点拆分因子，空返回不证明历史无权益。权益精度、公告/支付日仍有资格限制；跨权益原价收益可能失真，前复权收益也不等同现金实际到账组合收益。',
             '- 缺失日：missing_sessions.csv逐证券列官方日历内部缺口；上市前不算缺口。新报告另述2015年510500两日、2021年159915一日、2022年512100一日缺失，需底层数据才能确认各持有窗口受影响程度。',
             '', '## 与HJ-ETF-01/02资金结果的边界', '',
             'HJ-ETF-01第二阶段与HJ-ETF-02 A的510500固定20日账户年化14.95%、最大收盘回撤11.82%，来自单ETF单仓、现金/应收红利/份额/费用账本。并非七ETF事件均值。HJ-ETF-02动态退出还含8%保护和次日开盘执行，不能混为固定20日无止损。七ETF旧事件集合111，新冻结112；旧动态结果未包含新增信号。',
             '新报告B为八ETF按代码打破同日平局、单仓滚动、无费用、理想成交的模拟，20日96笔、累计177.3%、年化9.3%、回撤50.9%。它与QuantRadar510500条件账户资产池、区间、入场竞争、权益与费用口径均不同，不能把年化差额归因为价格。B也不是真实资金实绩。',
             '', '## 继续审计需要的最小证据', '',
             '新报告八ETF逐日未复权与前复权OHLC、原成交额与单位、逐日因子和基准日、849信号日期及20日逐笔交易、官方交易日历、查询参数与数据版本/哈希、分红拆分记录。缺这些证据时，步骤2—5和跨报告逐笔归因保持未完成，不重新选参数。']
    (OUT/'REPORT.md').write_text('\n'.join(text)+'\n',encoding='utf-8')
    after={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs}
    assert before==after
    (OUT/'verification.json').write_text(json.dumps({'frozen_signals':112,'parity_rows':len(matched),'max_return_error':matched.return_difference.abs().max(),'source_hashes_unchanged':before==after,'input_sha256':before},indent=2),encoding='utf-8')
    print(summary[summary.symbol=='ALL'].to_string(index=False))
    print('Saved:', OUT)


if __name__=='__main__':
    main()
