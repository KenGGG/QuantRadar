"""170 complete raw paths and hindsight diagnostics; not a qualified portfolio."""
import hashlib
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from v2_hj_exit_discovery import OUT,rules,write


def raw_exit(rule,entry,op,hi,lo,cl,ma,ratio,hard_stop=True):
    """Causal daily-close signal, next observed open; fixed expiry at close."""
    import numpy as np
    n=len(cl);buy=op[entry];family,value=rule.split('_');value=float(value)
    history=cl[entry:]
    previous=np.maximum.accumulate(np.r_[buy,history[:-1]])
    condition=history/buy<=.92 if hard_stop else np.zeros(len(history),dtype=bool)
    if family=='profit':condition|=history/buy>=1+value
    if family=='trail':condition|=history<=previous*(1-value)
    if family=='ma':condition|=history<ma[int(value)][entry:]
    if family=='nohigh':
        high_index=entry
        for offset,current in enumerate(history):
            i=entry+offset
            if current>previous[offset]:high_index=i
            if i-high_index>=int(value) and current<=previous[offset]:condition[offset]=True
    if family=='stall':condition|=(ratio[entry:]>=1.5)&(history<=np.r_[cl[entry-1],history[:-1]])
    hits=np.flatnonzero(condition)
    signal=entry+int(hits[0]) if len(hits) else None
    deadline=entry+int(value)-1 if family=='hold' else None
    if deadline is not None and deadline<n and (signal is None or deadline<=signal):
        return deadline,float(cl[deadline]),'expiry_close',deadline
    if signal is not None and signal+1<n:return signal+1,float(op[signal+1]),'next_open',signal
    return None,None,'pending_no_next_open' if signal is not None else 'open_at_end',signal


def pre_peak_risk(frame,entry,peak,buy):
    import numpy as np
    # Peak is an intraday high. Its day's close/low may occur after the peak.
    before=frame.iloc[entry:peak]
    close_path=np.r_[buy,before.close.to_numpy()]
    return {'pre_peak_close_mdd':float((close_path/np.maximum.accumulate(close_path)-1).min()),
        'pre_peak_mae_complete_days':float(min(0,before.low.min()/buy-1)) if len(before) else 0.,
        'peak_day_low_relative_entry':float(frame.iloc[peak].low/buy-1)}


def enrich_master():
    import pandas as pd
    reference=OUT/'runs/hold20_no_stop/trades.csv'
    if not reference.exists():return
    detail=pd.read_csv(OUT/'event_details.csv')
    trades=pd.read_csv(reference);trades=trades[trades.iloc[:,2]>0]
    lookup={str(r.iloc[0])[:10]:r for _,r in trades.iterrows()}
    for column,field in [('reference_model_entry_fill_510500',3),('reference_model_entry_fee_yuan_510500','cost')]:
        detail[column]=[float(lookup[r.entry_date].iloc[field] if isinstance(field,int) else lookup[r.entry_date][field])
            if r.symbol=='510500.XSHG' and r.entry_date in lookup else None for _,r in detail.iterrows()]
    detail['reference_model_entry_scope']='Only 510500 hold20_no_stop reference portfolio; other exit rules change sizing/fees; other ETFs not qualified'
    detail.to_csv(OUT/'event_details.csv',index=False)


def build():
    import numpy as np
    import pandas as pd
    if (OUT/'event_details.csv').exists():raise RuntimeError('Preserve completed path study')
    original=ROOT/'docs/research/hj-etf-01-peak-study/events.csv'
    source=ROOT/'docs/research/hj-etf-01-phase2/ten_etf_raw.csv'
    calendar=pd.read_csv(ROOT/'docs/research/etf-volume-event-study/calendar.csv').date.tolist()
    sessions={d:i for i,d in enumerate(calendar)}
    events=pd.read_csv(original).fillna('');data=pd.read_csv(source)
    frames={s:g.sort_values('date').reset_index(drop=True) for s,g in data.groupby('symbol')}
    full=[];details=[];comparisons=[];aligned=[];check=[]
    rlist=rules()+['hold20_no_stop']
    for symbol,frame in frames.items():
        op=frame.open.to_numpy();hi=frame.high.to_numpy();lo=frame.low.to_numpy();cl=frame.close.to_numpy()
        mas={w:frame.close.rolling(w).mean().to_numpy() for w in [10,20,30]}
        ratio=(frame.amount/frame.amount.shift(1).rolling(20).mean()).to_numpy()
        ret5=frame.close.pct_change(5).to_numpy();ret20=frame.close.pct_change(20).to_numpy()
        for _,event in events[events.symbol==symbol].iterrows():
            entry=int(frame.index[frame.date==event.entry_date][0]);buy=float(op[entry]);identifier=symbol+'-'+event.signal_date
            item=dict(event);item['event_id']=identifier
            for label,date_field,price_field in [('unlimited','unlimited_peak_date','unlimited_peak_price'),
                ('stop_lower','peak_before_stop_lower_date','peak_before_stop_lower_price'),
                ('stop_upper','peak_before_stop_upper_date','peak_before_stop_upper_price')]:
                peak=int(frame.index[frame.date==event[date_field]][0])
                item[label+'_elapsed_official_sessions']=sessions[event[date_field]]-sessions[event.entry_date]
                item[label+'_holding_session_number']=item[label+'_elapsed_official_sessions']+1
                item[label+'_calendar_days']=(pd.Timestamp(event[date_field])-pd.Timestamp(event.entry_date)).days
                item[label+'_observed_records_to_peak']=peak-entry+1
                item[label+'_calendar_gap']=peak-entry!=item[label+'_elapsed_official_sessions']
                risk=pre_peak_risk(frame,entry,peak,buy)
                for k,v in risk.items():item[label+'_'+k]=v
                after=frame.iloc[peak+1:]
                item[label+'_worst_following_day_low_drawdown']=float(after.low.min()/event[price_field]-1) if len(after) else None
                item[label+'_terminal_drawdown']=float(cl[-1]/event[price_field]-1)
                for h in [5,10,20,60]:
                    target=sessions[event[date_field]]+h
                    day=calendar[target] if target<len(calendar) else None
                    row=frame[frame.date==day] if day else frame.iloc[:0]
                    item[label+f'_post_peak_{h}session_close_return']=float(row.iloc[0].close/event[price_field]-1) if len(row) else None
            item['raw_potential_not_total_return']=True
            item['entry_cost_status']='raw open only; not a verified executable cost for all ten ETFs'
            item['right_censored']=not bool(event.stop_date)
            item['unlimited_peak_may_change_with_future']=True
            details.append(item)
            peak_idx=int(frame.index[frame.date==event.unlimited_peak_date][0])
            peak_session=sessions[event.unlimited_peak_date]
            running=buy
            for i in range(entry,len(frame)):
                day=str(frame.iloc[i].date);running=max(running,float(cl[i]))
                full.append({'event_id':identifier,'symbol':symbol,'signal_date':event.signal_date,'date':day,
                    'elapsed_official_sessions':sessions[day]-sessions[event.entry_date],
                    'open':op[i],'high':hi[i],'low':lo[i],'close':cl[i],'amount':float(frame.iloc[i].amount),
                    'close_return':cl[i]/buy-1,'high_return':hi[i]/buy-1,'drawdown_from_running_close':cl[i]/running-1,
                    'amount_ratio20':ratio[i],'close_over_ma10':cl[i]/mas[10][i]-1,
                    'close_over_ma20':cl[i]/mas[20][i]-1,'close_over_ma30':cl[i]/mas[30][i]-1,
                    'past5_return':ret5[i],'past20_return':ret20[i]})
                offset=sessions[day]-peak_session
                if -20<=offset<=20:
                    aligned.append({'event_id':identifier,'symbol':symbol,'peak_date':event.unlimited_peak_date,'offset':offset,
                        'close_relative_peak_high':cl[i]/event.unlimited_peak_price-1,'amount_ratio20':ratio[i],
                        'close_over_ma10':cl[i]/mas[10][i]-1,'close_over_ma20':cl[i]/mas[20][i]-1,
                        'past5_return':ret5[i],'past20_return':ret20[i],
                        'action_coverage':event.action_coverage})
            for rule in rlist:
                spec='hold_20' if rule=='hold20_no_stop' else rule
                exit_index,price,status,signal=raw_exit(spec,entry,op,hi,lo,cl,mas,ratio,rule!='hold20_no_stop')
                end=exit_index if exit_index is not None else len(frame)-1
                ret=price/buy-1 if price is not None else None
                mtm=ret if ret is not None else cl[-1]/buy-1
                potential=float(event.unlimited_peak_return)
                stop_potential=float(event.peak_before_stop_lower_return)
                pathcl=np.r_[buy,cl[entry:end+(0 if status=='next_open' else 1)],price if price is not None else cl[-1]]
                comparisons.append({'event_id':identifier,'symbol':symbol,'signal_date':event.signal_date,'rule':rule,
                    'entry_date':event.entry_date,'entry_open':buy,'exit_signal_date':str(frame.iloc[signal].date) if signal is not None else None,
                    'exit_date':str(frame.iloc[exit_index].date) if exit_index is not None else None,
                    'exit_model_price':price,'status':status,'gross_exit_return':ret,'observed_end_mark_return':mtm,
                    'official_holding_sessions':sessions[str(frame.iloc[end].date)]-sessions[event.entry_date]+1,
                    'unlimited_potential':potential,'stop_lower_potential':stop_potential,
                    'capture_unlimited':ret/potential if ret is not None and potential>0 else None,
                    'capture_stop_reference':ret/stop_potential if ret is not None and stop_potential>0 else None,
                    'observed_end_capture_unlimited':mtm/potential if potential>0 else None,
                    'giveback_from_full_future_peak_pp':potential-ret if ret is not None else None,
                    'holding_close_mdd':float((pathcl/np.maximum.accumulate(pathcl)-1).min()),
                    'action_coverage':event.action_coverage,'qualified_money_result':False,
                    'future_gap':any(sessions[str(frame.iloc[j].date)]-sessions[str(frame.iloc[j-1].date)]!=1 for j in range(entry+1,end+1))})
            check.append({'event_id':identifier,'input_open_matches':abs(buy-float(event.entry_open))<1e-10})
    detail=pd.DataFrame(details);detail.to_csv(OUT/'event_details.csv',index=False)
    paths=pd.DataFrame(full);paths.to_csv(OUT/'paths.csv.gz',index=False,compression='gzip',float_format='%.12g')
    comp=pd.DataFrame(comparisons);comp.to_csv(OUT/'event_exit_comparison.csv',index=False,float_format='%.12g')
    alignment=pd.DataFrame(aligned);alignment.to_csv(OUT/'peak_aligned_paths.csv',index=False)
    unique=alignment.drop_duplicates(['symbol','peak_date','offset'])
    metrics=['close_relative_peak_high','amount_ratio20','close_over_ma10','close_over_ma20','past5_return','past20_return']
    pattern=unique.groupby('offset')[metrics].median();pattern['unique_symbol_peak_rows']=unique.groupby('offset').size()
    pattern.to_csv(OUT/'peak_feature_medians.csv')
    rows=[];common=set(comp.event_id)
    for _,group in comp.groupby('rule'):
        common &= set(group[group.gross_exit_return.notna()].event_id)
    for rule,group in comp.groupby('rule',sort=False):
        closed=group[group.gross_exit_return.notna()];paired=closed[closed.event_id.isin(common)]
        rows.append({'rule':rule,'events':len(group),'closed':len(closed),'pending_or_open':len(group)-len(closed),
            'mean_gross_closed_return':closed.gross_exit_return.mean(),'median_gross_closed_return':closed.gross_exit_return.median(),
            'mean_capture_unlimited_closed':closed.capture_unlimited.mean(),'median_capture_unlimited_closed':closed.capture_unlimited.median(),
            'median_observed_end_capture_including_marks':group.observed_end_capture_unlimited.median(),
            'nonpositive_potential_events':int((group.unlimited_potential<=0).sum()),
            'mean_holding_sessions':group.official_holding_sessions.mean(),'closed_loss_fraction':float((closed.gross_exit_return<0).mean()),
            'mean_holding_close_mdd':group.holding_close_mdd.mean(),'common_completed_n':len(paired),
            'worst_observed_event_close_mdd':group.holding_close_mdd.min(),
            'common_completed_mean_return':paired.gross_exit_return.mean(),'common_completed_median_capture':paired.capture_unlimited.median(),
            'closed_positive_potential_n':int((closed.unlimited_potential>0).sum()),
            'common_completed_positive_potential_n':int((paired.unlimited_potential>0).sum()),
            'qualified_portfolio_end_value':None,'money_gate':'BLOCKED for all-ten strict portfolio; raw diagnostic only'})
    pd.DataFrame(rows).to_csv(OUT/'event_rule_summary.csv',index=False)
    stages=[]
    for h in [20,60,120,250]:
        for symbol,g in detail.groupby('symbol'):
            samples=[]
            for _,event in g.iterrows():
                path=paths[paths.event_id==event.event_id]
                end_session=h-1
                window=path[(path.elapsed_official_sessions>=1)&(path.elapsed_official_sessions<=end_session)]
                endrow=path[path.elapsed_official_sessions==end_session]
                samples.append({'event_id':event.event_id,'horizon':h,'complete':bool(len(endrow)),
                    'highest_return':window.high_return.max(),'end_close_return':float(endrow.iloc[0].close_return) if len(endrow) else None})
            stages.extend(dict(s,symbol=symbol) for s in samples)
    pd.DataFrame(stages).to_csv(OUT/'horizon_observations.csv',index=False)
    summary={'events':len(detail),'distinct_signal_dates':detail.signal_date.nunique(),'event_rule_rows':len(comp),
        'path_rows':len(paths),'unique_symbol_peak_pairs':len(unique[['symbol','peak_date']].drop_duplicates()),
        'median_stop_peak_return':float(detail.peak_before_stop_lower_return.median()),
        'median_stop_peak_calendar_days':float(detail.stop_lower_calendar_days.median()),
        'median_stop_peak_elapsed_sessions':float(detail.stop_lower_elapsed_official_sessions.median()),
        'stop_peak_within30_calendar_days':int((detail.stop_lower_calendar_days<=30).sum()),
        'stop_peak_after365_calendar_days':int((detail.stop_lower_calendar_days>365).sum()),
        'original_stops':int(detail.stop_date.astype(bool).sum()),
        'higher_unlimited_peak_after_stop':int(((detail.unlimited_peak_price>detail.peak_before_stop_upper_price)&detail.stop_date.astype(bool)).sum()),
        'common_completed_events':len(common),'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),
        'raw_analysis_not_total_return':True,'snapshot_right_censoring':True,'entry_checks':all(c['input_open_matches'] for c in check)}
    write(OUT/'path_verification.json',summary);enrich_master();print(json.dumps(summary,indent=2))


if __name__=='__main__':build()
