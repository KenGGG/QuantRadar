"""Seven-ETF matched-event holding analysis on preserved research snapshot."""
import json,hashlib
from pathlib import Path
import pandas as pd
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'docs/research/hj-seven-holding-study'
OLD=ROOT/'docs/research/hj-etf-02-exit-discovery'
POOL={'510050.XSHG':'上证50','510300.XSHG':'沪深300','510500.XSHG':'中证500','512100.XSHG':'中证1000','588000.XSHG':'科创50','159915.XSHE':'创业板','159949.XSHE':'创业板50'}
H=[10,20,40,60,120]

def main():
    OUT.mkdir(parents=True,exist_ok=True)
    events=pd.read_csv(OLD/'event_details.csv');events=events[events.symbol.isin(POOL)].copy()
    assert len(events)==111
    raw=pd.concat([pd.DataFrame(json.loads((OUT/'data-check'/(symbol+'-bars.json')).read_text(encoding='utf-8'))).assign(symbol=symbol) for symbol in POOL],ignore_index=True)
    raw=raw[raw.date<='2026-10-14']
    oldraw=pd.read_csv(ROOT/'docs/research/hj-etf-01-phase2/ten_etf_raw.csv')
    overlap=raw.merge(oldraw,on=['symbol','date'],suffixes=('_new','_old'))
    parity={k:int(((overlap[k+'_new']-overlap[k+'_old']).abs()>1e-8).sum()) for k in ['open','high','low','close','amount','volume']}
    (OUT/'data-check'/'archive_parity.json').write_text(json.dumps(parity,indent=2),encoding='utf-8')
    calendar=pd.read_csv(ROOT/'docs/research/etf-volume-event-study/calendar.csv').date.tolist();position={d:i for i,d in enumerate(calendar)}
    additions=[]
    for symbol in POOL:
        f=raw[(raw.symbol==symbol)&(raw.date>='2018-11-01')].sort_values('date').reset_index(drop=True)
        ratio=f.amount/f.amount.shift(1).rolling(20).mean();last=-99999
        for i in range(20,len(f)):
            if f.iloc[i].date<'2019-01-01':continue
            if ratio.iloc[i]>=2 and i-last>60:
                last=i
                if i+1<len(f) and not ((events.symbol==symbol)&(events.signal_date==f.iloc[i].date)).any():
                    additions.append({'symbol':symbol,'signal_date':f.iloc[i].date,'entry_date':f.iloc[i+1].date,'entry_open':f.iloc[i+1].open,'event_id':symbol+'-'+f.iloc[i].date})
    events=pd.concat([events,pd.DataFrame(additions)],ignore_index=True)
    events[['event_id','symbol','signal_date','entry_date','entry_open']].to_csv(OUT/'current_signals.csv',index=False,encoding='utf-8-sig')
    detail=[];peaks=[]
    for e in events.itertuples():
        f=raw[raw.symbol==e.symbol].set_index('date').sort_index();start=position[e.entry_date]
        for h in sorted(set(H+[250])):
            end=start+h-1;day=calendar[end] if end<len(calendar) else None
            expected=calendar[start:end+1] if day else []
            complete=bool(day and all(d in f.index for d in expected))
            r={'event_id':e.event_id,'symbol':e.symbol,'signal_date':e.signal_date,'entry_date':e.entry_date,'entry_open':e.entry_open,'horizon':h,'target_date':day,'complete':complete,'return':float(f.loc[day,'close']/e.entry_open-1) if complete else None}
            detail.append(r)
            if h in [20,60,120,250]:
                eligible=f.loc[[d for d in expected[1:] if d in f.index]] if expected else f.iloc[:0]
                peak=eligible.high.idxmax() if len(eligible) else None
                peaks.append({**r,'peak_date':peak,'peak_price':float(eligible.loc[peak,'high']) if peak else None,'peak_return':float(eligible.loc[peak,'high']/e.entry_open-1) if peak else None,'peak_holding_day':position[peak]-start+1 if peak else None})
    d=pd.DataFrame(detail);p=pd.DataFrame(peaks)
    matched=set(d[(d.horizon.isin(H)) & d.complete].groupby('event_id').filter(lambda x:len(x)==5).event_id)
    d['common_five_horizons']=d.event_id.isin(matched)
    summaries=[]
    for symbol in POOL:
        for cohort in ['common_five_horizons','all_complete']:
            for h in H:
                z=d[(d.symbol==symbol)&(d.horizon==h)&d.complete]
                if cohort=='common_five_horizons':z=z[z.common_five_horizons]
                summaries.append({'symbol':symbol,'cohort':cohort,'horizon':h,'signals':int((events.symbol==symbol).sum()),'n':len(z),'mean_return':z['return'].mean(),'median_return':z['return'].median(),'win_rate':(z['return']>0).mean()})
    s=pd.DataFrame(summaries)
    for name,frame in [('holding_events',d),('holding_summary',s),('window_peaks',p)]:frame.to_csv(OUT/(name+'.csv'),index=False,encoding='utf-8-sig')
    ps=p[p.complete].groupby(['symbol','horizon']).agg(n=('event_id','size'),median_peak_holding_day=('peak_holding_day','median'),median_peak_return=('peak_return','median')).reset_index()
    ps.to_csv(OUT/'peak_summary.csv',index=False,encoding='utf-8-sig')
    dyn=pd.read_csv(OLD/'event_exit_comparison.csv');dyn=dyn[dyn.symbol.isin(POOL)&dyn.rule.isin(['nohigh_10','trail_0.05','hold_10','hold_20','hold_40','hold_60','hold_120'])]
    dyn.to_csv(OUT/'dynamic_events.csv',index=False,encoding='utf-8-sig')
    ds=[]
    for symbol in POOL:
        z=dyn[dyn.symbol==symbol];ids=set(z.groupby('event_id').filter(lambda g:len(g)==7 and g.gross_exit_return.notna().all() and not g.future_gap.any()).event_id)
        for rule,g in z[z.event_id.isin(ids)].groupby('rule'):
            ds.append({'symbol':symbol,'rule':rule,'n':len(g),'mean_return':g.gross_exit_return.mean(),'median_return':g.gross_exit_return.median(),'win_rate':(g.gross_exit_return>0).mean(),'mean_holding_sessions':g.official_holding_sessions.mean()})
    ds=pd.DataFrame(ds);ds.to_csv(OUT/'dynamic_summary.csv',index=False,encoding='utf-8-sig')
    pct=lambda x:f'{x:+.2%}'
    lines=['# 七只ETF放量后的持有期比较','', '本报告延续已冻结111次机会，行情观察截至2026-10-14；最新数据覆盖审计另见[data-check/audit.json](data-check/audit.json)。不将新增两日行情混入原样本，也不把111次信号视作111次独立满仓交易。','', '主表不设止损：次交易日开盘买入，以买入日为第1个交易日，第N个官方交易日收盘卖出；期间日线必须齐全。收益为未复权价格毛收益，未计分红、拆分、费用；跨权益区间可能失真，不能直接认定最佳真实收益期限。','', '## 同一批完整事件：平均收益主表','', '|ETF|信号数|共同有效样本|10日|20日|40日|60日|120日|样本内最高均值期限|','|---|---:|---:|---:|---:|---:|---:|---:|---|']
    for symbol,name in POOL.items():
        g=s[(s.symbol==symbol)&(s.cohort=='common_five_horizons')].set_index('horizon')
        best=int(g.mean_return.idxmax())
        lines.append('|'+ '|'.join([name+' '+symbol[:6],str(int(g.signals.iloc[0])),str(int(g.n.iloc[0]))]+[pct(g.loc[h,'mean_return']) for h in H]+[str(best)+'日'])+'|')
    lines+=['','111次为信号总数，各期限完整样本可能更少。共同样本要求10/20/40/60/120日全部具备完整路径，使横向比较不受样本更换影响；它仍偏向较早入场事件。科创50上市较晚，各ETF历史区间不同。最高均值仅在指定五档内比较，不是未来最优，也不是年化或组合收益。','', '## 每个期限的有效数、中位数、胜率','', '|ETF|期限|各自有效数|各自均值|各自中位数|各自胜率|共同数|共同中位数|共同胜率|','|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for symbol,name in POOL.items():
        for h in H:
            a=s[(s.symbol==symbol)&(s.horizon==h)&(s.cohort=='all_complete')].iloc[0];c=s[(s.symbol==symbol)&(s.horizon==h)&(s.cohort=='common_five_horizons')].iloc[0]
            lines.append(f'|{name}|{h}|{a.n}|{pct(a.mean_return)}|{pct(a.median_return)}|{a.win_rate:.1%}|{c.n}|{pct(c.median_return)}|{c.win_rate:.1%}|')
    lines+=['','## 限定窗口内，最高价一般在第几日','', '不设止损，窗口第2日起寻找最高盘中价（排除买入当日T+1不可卖高点）。下表为达峰交易日序号中位数，买入日=第1日。不同窗口分别使用完整样本；逐事件日期、价格、涨幅见[window_peaks.csv](window_peaks.csv)。窗口最高价只能事后识别，不能当作可成交收益。','', '|ETF|20日窗口：样本/达峰日|60日窗口：样本/达峰日|120日窗口：样本/达峰日|250日窗口：样本/达峰日|','|---|---:|---:|---:|---:|']
    for symbol,name in POOL.items():
        g=ps[ps.symbol==symbol].set_index('horizon');lines.append('|'+name+'|'+'|'.join(f'{int(g.loc[h,"n"])}/{g.loc[h,"median_peak_holding_day"]:g}' for h in [20,60,120,250])+'|')
    lines+=['','## 动态卖出与固定持有：相同8%保护的事件诊断','', '以下使用上一轮逐日因果退出结果，每只ETF仅保留七种规则均已退出且无路径缺口的共同事件。所有规则带成本价下跌8%收盘确认、次日开盘退出；移动5%按此前最高收盘价计算；连续10日不创新高不是固定持有10日。固定到期在第N日收盘退出。原价未计权益/费用，仅回答事件层面差异，完整七ETF资金组合仍需核验。','', '|ETF|共同数|固定10日|20日|40日|60日|120日|10日不创新高|回撤5%|','|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for symbol,name in POOL.items():
        g=ds[ds.symbol==symbol].set_index('rule');keys=['hold_10','hold_20','hold_40','hold_60','hold_120','nohigh_10','trail_0.05'];lines.append('|'+name+'|'+str(int(g.n.iloc[0]))+'|'+'|'.join(pct(g.loc[k,'mean_return']) for k in keys)+'|')
    lines+=['','## 真实资金组合能否更高','', '现有510500单仓50万元条件组合：固定20日无止损终值142.96万元、年化14.95%、最大收盘回撤11.82%；固定120日带8%保护终值163.44万元、年化17.01%、回撤20.23%；10日不创新高终值205.57万元、年化20.62%、回撤13.08%；最高收盘价回撤5%终值170.79万元、年化17.69%、回撤12.34%。固定60日带8%保护年化18.38%、回撤17.64%，说明动态退出也并非全面占优。该比较含费用、权益和资金占用处理，详见[原报告](../hj-etf-02-exit-discovery/REPORT.md)，仍受历史成交与到账时点假设限制。','', '七只基金是否都能获得更高组合收益，当前不能用事件平均值回答。更新行情和原生权益接口已经可用；接口空权益返回不自动视为已证明全历史无权益，分红支付日/公告时点、拆分精度和缺口需逐项核验。这里不再将数据不足笼统等同于不能计算持有期。','', '来源：原event_details.csv信号、phase2/ten_etf_raw.csv行情、第一阶段calendar.csv官方归档日历；动态事件与510500组合来自原退出研究。仅本地保存，不提交、不推送GitHub。']
    report='\n'.join(lines)+'\n'
    report=report.replace('本报告延续已冻结111次机会','本报告用当前已更新离线日线重新扫描：共112次机会（原111次另保留）').replace('111次为信号总数','112次为当前信号总数').replace('不将新增两日行情混入原样本，也不把111次信号视作111次独立满仓交易','保持2026-10-14截止以比较数据版本，不混入新增两日；不把112次信号视作112次独立满仓交易')
    report=report.replace('## 同一批完整事件：平均收益主表','更新后创业板新增2021-02-24信号，原14次变15次；其他六只数量不变。重合OHLC一致，量额发生变化，详见[data-check/archive_parity.json](data-check/archive_parity.json)与[verification.json](verification.json)。下方动态对照沿用旧111次事件诊断子集，不包含新增事件，不能与新112次固定期限主表混为同一批。\n\n## 同一批完整事件：平均收益主表')
    report=report.replace('原event_details.csv信号、phase2/ten_etf_raw.csv行情','当前data-check/*-bars.json重新扫描信号与行情；原event_details.csv用于版本对照')
    (OUT/'REPORT.md').write_text(report,encoding='utf-8')
    manifest={'signals':len(events),'common_events':len(matched),'fixed_rows':len(d),'peak_rows':len(p),'sources':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in [OLD/'event_details.csv',ROOT/'docs/research/hj-etf-01-phase2/ten_etf_raw.csv',ROOT/'docs/research/etf-volume-event-study/calendar.csv',OLD/'event_exit_comparison.csv']}}
    manifest['updated_bar_sources']={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (OUT/'data-check').glob('*-bars.json')}
    (OUT/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    print('\n'.join(lines[6:19]))

if __name__=='__main__':main()
