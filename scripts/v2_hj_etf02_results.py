"""Reconcile cash/receivables/shares and compare fixed exits without selecting parameters."""
import json
from pathlib import Path
import sys
import math

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
OUT=ROOT/'docs/research/hj-etf-02'


def results():
    import numpy as np
    import pandas as pd
    from quantradar2.prepared import load_snapshot,decode_frame
    from v2_hj_etf02 import load_design
    design=load_design()
    data,_=load_snapshot(OUT/'prepared');raw=decode_frame(data['prices']['510500.XSHG']['raw'])
    actions=design['actions']
    # Explicit total-return analytical series for lagged state labels only.
    tr=[];level=1.;previous=None
    for day,bar in raw.iterrows():
        a=next((x for x in actions if x['date']==str(day.date())),None)
        if previous is not None:
            scale=a['scale_factor'] if a else 1.
            cash=a.get('cash_per_share',0) if a else 0.
            level*= (float(bar.close)*scale+cash)/previous
        tr.append(level);previous=float(bar.close)
    state=pd.DataFrame({'date':raw.index,'total_return_index':tr}).set_index('date')
    state['past5']=state.total_return_index.pct_change(5)
    state['past20']=state.total_return_index.pct_change(20)
    state['vol20']=state.total_return_index.pct_change().rolling(20).std()*np.sqrt(250)
    state['ma20']=state.total_return_index.rolling(20).mean()
    def label(r):
        if r.past5<=-.05:return 'acute_drop'
        if r.past20<=-.05:return 'slow_decline'
        if r.past20>0 and r.total_return_index>=r.ma20:return 'uptrend'
        return 'other'
    state['state']=state.apply(label,axis=1)
    state.to_csv(OUT/'market_states.csv',index_label='date')
    rows=[];trips=[];checks=[];periods=[];curves={};skipped=[]
    for case in design['cases']:
        key=case['key'];directory=OUT/'runs'/key
        if not (directory/'DONE.json').exists():raise RuntimeError('Incomplete '+key)
        daily=pd.read_csv(directory/'daily_records.csv');trade=pd.read_csv(directory/'trades.csv')
        ev=json.loads((directory/'corporate_events.json').read_text(encoding='utf-8'))
        available=500000.;receivable=0.;shares=0.;applied=set();paid=set()
        trade['day']=trade.iloc[:,0].str[:10]
        for _,day in daily.iterrows():
            d=str(day.date)[:10]
            for e in ev:
                token=json.dumps(e,sort_keys=True)
                if str(e['strategy_time'])[:10]!=d or token in applied:continue
                if e['event_type']=='现金分红':
                    receivable+=e['cash_in'];assert not e['cash_available_on_ex_date']
                elif e['event_type']=='dividend_payment':
                    assert d>=e['payment_date'];receivable-=e['amount'];available+=e['amount']
                elif e['event_type']=='拆分/送转':
                    expected=math.ceil(e['old_amount']*e['official_split_ratio']-1e-10)
                    assert e['new_amount']==expected;shares+=e['new_amount']-e['old_amount']
                applied.add(token)
            for _,fill in trade[trade.day==d].iterrows():
                qty=float(fill.iloc[2]);price=float(fill.iloc[3]);shares+=qty
                available-=qty*price+float(fill['cost'])
                assert abs(fill.commission-max(5*case.get('cost_multiplier',1),abs(qty)*price*.0003*case.get('cost_multiplier',1)))<1e-8
                assert fill.tax==0
            assert abs(available-day.cash)<1e-5,(key,d,'cash',available,day.cash)
            assert abs(receivable-day.dividend_receivable)<1e-5,(key,d,'receivable')
            assert abs(day.total_value-day.cash-day.positions_value-day.dividend_receivable)<1e-5
            assert abs(shares*float(raw.loc[d].close)-day.positions_value)<1e-5,(key,d,'position mark')
            assert available>=-1e-5 and receivable>=-1e-5 and shares>=0
        values=np.r_[500000.,daily.total_value.to_numpy()];drawdown=values/np.maximum.accumulate(values)-1
        total=values[-1]/500000.-1;annual=(1+total)**(250/len(daily))-1;mdd=float(drawdown.min())
        buys=trade[trade.iloc[:,2]>0].reset_index(drop=True);sells=trade[trade.iloc[:,2]<0].reset_index(drop=True)
        entered=buys.iloc[:,0].str[:10].tolist()
        assert all(d in design['entry_dates'] for d in entered)
        for entry in design['entry_dates']:
            if entry not in entered:skipped.append({'case':key,'candidate_entry_date':entry,'reason':'occupied or no fill; inspect native orders'})
        exposure=set()
        for j,buy in buys.iterrows():
            sell=sells.iloc[j] if j<len(sells) else None
            entry=str(buy.iloc[0])[:10];exit=str(sell.iloc[0])[:10] if sell is not None else str(daily.iloc[-1].date)[:10]
            if sell is not None:assert exit>entry
            exposure.update(d for d in daily.date.str[:10] if entry<=d<=exit)
            qty=float(buy.iloc[2]);initial_qty=qty;initial=qty*float(buy.iloc[3]);income=0.;peak_close=0.;peak_high=0.
            for day,bar in raw.loc[entry:exit].iterrows():
                text=str(day.date())
                if text>entry:
                    for a in actions:
                        if a['date']==text:
                            income+=qty*a.get('cash_per_share',0)
                            if a['scale_factor']!=1:qty=math.ceil(qty*a['scale_factor']-1e-10)
                # At an opening exit, later daily OHLC is unseen/unowned.
                if sell is not None and text==exit and '09:30' in str(sell.iloc[0]):break
                peak_close=max(peak_close,(qty*float(bar.close)+income)/initial-1)
                peak_high=max(peak_high,(qty*float(bar.high)+income)/initial-1)
            if sell is not None:
                exit_wealth=(-float(sell.iloc[2])*float(sell.iloc[3])+income)/initial-1
                peak_close=max(peak_close,exit_wealth);peak_high=max(peak_high,exit_wealth)
            net=float(sell.realized_pnl_net) if sell is not None else None
            netret=net/(initial+float(buy.cost)) if net is not None else None
            signal_index=design['sessions'].index(entry)-1
            signal_day=design['sessions'][signal_index]
            state_row=state.loc[pd.Timestamp(signal_day)]
            trips.append({'case':key,'version':case['version'],'signal_date':signal_day,'entry_date':entry,'entry_price':float(buy.iloc[3]),
                'exit_date':exit if sell is not None else None,'exit_price':float(sell.iloc[3]) if sell is not None else None,
                'status':'closed' if sell is not None else 'open_at_end','entry_notional':initial,
                'net_pnl':net,'net_return':netret,'peak_close_wealth_return':peak_close,'peak_intraday_wealth_return':peak_high,
                'giveback_pp':peak_close-netret if netret is not None else None,
                'profit_retention':netret/peak_close if netret is not None and peak_close>0 else None,
                'market_state':state_row['state'],'past5':state_row.past5,'past20':state_row.past20,'vol20':state_row.vol20,
                'holding_sessions':len(raw.loc[entry:exit]),'max_high_is_diagnostic_only':True})
        closed=[t for t in trips if t['case']==key and t['status']=='closed']
        pnl=sum(t['net_pnl'] for t in closed)
        if shares==0:assert abs(pnl-(values[-1]-500000))<1e-5,(key,pnl,values[-1])
        weighted_peak=sum(t['peak_close_wealth_return']*t['entry_notional'] for t in closed if t['peak_close_wealth_return']>0)
        weighted_net=sum(t['net_pnl'] for t in closed if t['peak_close_wealth_return']>0)
        rows.append({'case':key,'version':case['version'],'total_return':total,'annual_return':annual,'max_drawdown':mdd,
            'calmar':annual/abs(mdd) if mdd<0 else None,'end_value':values[-1],'buy_fills':len(buys),'sell_fills':len(sells),
            'candidate_signals':len(design['entry_dates']),'skipped_signals':len(design['entry_dates'])-len(buys),
            'holding_fraction':len(exposure)/len(daily),'mean_capital_fraction':float((daily.positions_value/daily.total_value).mean()),
            'worst_trade_return':min(t['net_return'] for t in closed) if closed else None,
            'mean_giveback_pp':np.mean([t['giveback_pp'] for t in closed]),
            'weighted_profit_retention':weighted_net/weighted_peak if weighted_peak>0 else None,
            'terminal_shares':shares,'terminal_receivable':receivable,'fees':float(trade.cost.sum())})
        dates=pd.to_datetime(daily.date)
        for year in sorted(dates.dt.year.unique()):
            indices=np.flatnonzero((dates.dt.year==year).to_numpy());first=int(indices[0]);last=int(indices[-1])
            base=float(daily.iloc[first-1].total_value) if first else 500000.
            local=np.r_[base,daily.iloc[indices].total_value.to_numpy()]
            periods.append({'case':key,'year':int(year),'period_return':local[-1]/base-1,
                'within_period_drawdown':float((local/np.maximum.accumulate(local)-1).min()),'sessions':len(indices)})
        checks.append({'case':key,'daily_rows':len(daily),'cash_and_receivables_reconciled':True,'shares_reconciled':True,
            'fees_recomputed':True,'no_leverage':True,'closed_pnl_reconciled':shares==0})
        curves[key]=(dates,daily.total_value.to_numpy()/500000.-1,drawdown[1:])
    summary=pd.DataFrame(rows);summary.to_csv(OUT/'summary.csv',index=False)
    trades=pd.DataFrame(trips);trades.to_csv(OUT/'round_trips.csv',index=False)
    pd.DataFrame(periods).to_csv(OUT/'annual_stages.csv',index=False)
    pd.DataFrame(skipped,columns=['case','candidate_entry_date','reason']).to_csv(OUT/'skipped_signals.csv',index=False)
    distributions=[]
    for (key,state_name),group in trades[trades.status=='closed'].groupby(['case','market_state']):
        distributions.append({'case':key,'group':'state:'+state_name,'n':len(group),'mean_exit':group.net_return.mean(),
            'median_exit':group.net_return.median(),'worst_exit':group.net_return.min(),'winrate':float((group.net_return>0).mean())})
    for key,group in trades[trades.status=='closed'].groupby('case'):
        for field in ['peak_close_wealth_return','peak_intraday_wealth_return']:
            for threshold in [.05,.10,.20]:
                g=group[group[field]>=threshold]
                distributions.append({'case':key,'group':field+'>='+str(threshold),'n':len(g),'mean_exit':g.net_return.mean(),
                    'median_exit':g.net_return.median(),'worst_exit':g.net_return.min(),'winrate':float((g.net_return>0).mean()) if len(g) else None})
    pd.DataFrame(distributions).to_csv(OUT/'state_and_profit_distributions.csv',index=False)
    a=summary.set_index('case').loc['A'];d=summary.set_index('case').loc['D']
    decision={'criterion':'D annual > A and absolute closing drawdown deterioration <=2pp',
        'D_annual_minus_A':float(d.annual_return-a.annual_return),
        'D_drawdown_deterioration':float(abs(d.max_drawdown)-abs(a.max_drawdown)),
        'passed':bool(d.annual_return>a.annual_return and abs(d.max_drawdown)-abs(a.max_drawdown)<=.02),
        'independent_validation':False,'strict_execution_qualification':'not passed: daily matching/estimated limits/broker credit time',
        'cross_ETF_expansion':'held: additional ETF action qualifications not passed'}
    (OUT/'verification.json').write_text(json.dumps({'ledgers':checks,'decision':decision},indent=2),encoding='utf-8')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.ticker import PercentFormatter
    for index,name,title in [(1,'equity.png','HJ-ETF-02: same candidate signals, different exits'),(2,'drawdown.png','HJ-ETF-02: closing portfolio drawdown')]:
        fig,ax=plt.subplots(figsize=(11,5),constrained_layout=True)
        for key in 'ABCDE':ax.plot(curves[key][0],curves[key][index],label=key,linewidth=1.3)
        ax.yaxis.set_major_formatter(PercentFormatter(1));ax.grid(alpha=.2);ax.legend();ax.set_title(title)
        fig.savefig(OUT/name,dpi=160);plt.close(fig)
    print(summary.to_string(index=False));print(json.dumps(decision,indent=2))


if __name__=='__main__':results()
