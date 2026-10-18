"""Independent vector-ledger audit and actual single-position portfolio comparison."""
import json
import math
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'backend'),str(ROOT/'scripts')]
from v2_hj_exit_discovery import OUT,write,load_design


def calculate():
    import numpy as np
    import pandas as pd
    from quantradar2.prepared import load_snapshot,decode_frame
    d=load_design();dataset,_=load_snapshot(OUT/'prepared')
    raw=decode_frame(dataset['prices']['510500.XSHG']['raw']);actions=d['actions']
    summaries=[];rounds=[];checks=[];skipped=[];yearly=[];curves={}
    for case in d['cases']:
        key=case['key'];path=OUT/'runs'/key
        if not (path/'DONE.json').exists():raise RuntimeError('Incomplete '+key)
        daily=pd.read_csv(path/'daily_records.csv');daily['day']=daily.date.str[:10];daily=daily.set_index('day')
        t=pd.read_csv(path/'trades.csv');t['day']=t.iloc[:,0].str[:10]
        events=json.loads((path/'corporate_events.json').read_text(encoding='utf-8'))
        delta=pd.DataFrame(0.,index=daily.index,columns=['cash','receivable','shares'])
        for _,fill in t.iterrows():
            day=fill.day;qty=float(fill.iloc[2]);price=float(fill.iloc[3]);fee=float(fill.cost)
            delta.loc[day,'cash']-=qty*price+fee;delta.loc[day,'shares']+=qty
            m=case.get('cost_multiplier',1)
            assert abs(fill.commission-max(5*m,abs(qty)*price*.0003*m))<1e-8 and fill.tax==0
        for e in events:
            day=str(e['strategy_time'])[:10]
            if e['event_type']=='现金分红':
                assert e['cash_available_on_ex_date'] is False
                delta.loc[day,'receivable']+=float(e['cash_in'])
            if e['event_type']=='dividend_payment':
                assert day>=e['payment_date']
                delta.loc[day,'cash']+=float(e['amount']);delta.loc[day,'receivable']-=float(e['amount'])
            if e['event_type']=='拆分/送转':
                assert e['new_amount']==math.ceil(e['old_amount']*e['official_split_ratio']-1e-10)
                delta.loc[day,'shares']+=e['new_amount']-e['old_amount']
        ledger=delta.cumsum();ledger.cash+=500000.
        assert np.max(abs(ledger.cash-daily.cash))<1e-5,(key,'cash')
        assert np.max(abs(ledger.receivable-daily.dividend_receivable))<1e-5,(key,'receivable')
        marks=ledger.shares.to_numpy()*raw.loc[daily.index].close.to_numpy()
        assert np.max(abs(marks-daily.positions_value.to_numpy()))<1e-5,(key,'shares/mark')
        assert np.max(abs(daily.cash+daily.positions_value+daily.dividend_receivable-daily.total_value))<1e-5
        assert ledger.cash.min()>=-1e-5 and ledger.shares.min()>=0
        buys=t[t.iloc[:,2]>0].reset_index(drop=True);sells=t[t.iloc[:,2]<0].reset_index(drop=True)
        assert len(buys) in [len(sells),len(sells)+1]
        exposure=set();entered=buys.iloc[:,0].str[:10].tolist()
        for entry in d['entry_dates']:
            if entry not in entered:skipped.append({'case':key,'candidate_entry_date':entry,'reason':'not entered; portfolio occupied or no fill'})
        for j,buy in buys.iterrows():
            sell=sells.iloc[j] if j<len(sells) else None
            entry=str(buy.iloc[0])[:10];end=str(sell.iloc[0])[:10] if sell is not None else daily.index[-1]
            if sell is not None:assert end>entry
            exposure.update(day for day in daily.index if entry<=day<=end)
            initial=float(buy.iloc[2])*float(buy.iloc[3]);qty=float(buy.iloc[2]);income=0.;futurepeak=-float('inf');actualpeak=0.
            for day,bar in raw.loc[entry:].iterrows():
                text=str(day.date())
                if text>entry:
                    for action in actions:
                        if action['date']==text:
                            income+=qty*action.get('cash_per_share',0)
                            if action['scale_factor']!=1:qty=math.ceil(qty*action['scale_factor']-1e-10)
                    futurepeak=max(futurepeak,(qty*float(bar.high)+income)/initial-1)
                before_exit=text<end or (text==end and (sell is None or '15:00' in str(sell.iloc[0])))
                if before_exit:actualpeak=max(actualpeak,(qty*float(bar.close)+income)/initial-1)
            # Recompute actual exit income/shares using only the owned interval.
            owned_qty=float(buy.iloc[2]);owned_income=0.
            for action in actions:
                if entry<action['date']<=end:
                    owned_income+=owned_qty*action.get('cash_per_share',0)
                    if action['scale_factor']!=1:owned_qty=math.ceil(owned_qty*action['scale_factor']-1e-10)
            net=float(sell.realized_pnl_net) if sell is not None else None
            ret=net/(initial+float(buy.cost)) if net is not None else None
            mtm=((owned_qty*float(raw.loc[end].close)+owned_income)-initial-float(buy.cost))/(initial+float(buy.cost))
            if sell is not None:
                actualpeak=max(actualpeak,(-float(sell.iloc[2])*float(sell.iloc[3])+owned_income)/initial-1)
            rounds.append({'case':key,'entry_date':entry,'entry_price':float(buy.iloc[3]),'exit_date':end if sell is not None else None,
                'exit_price':float(sell.iloc[3]) if sell is not None else None,'status':'closed' if sell is not None else 'open_at_end',
                'entry_notional':initial,'net_pnl':net,'net_return':ret,'open_position_mark_return':mtm if sell is None else None,
                'official_holding_sessions':d['sessions'].index(end)-d['sessions'].index(entry)+1,
                'counterfactual_full_future_economic_peak':futurepeak,'actual_owned_close_peak':actualpeak,
                'capture_full_future':ret/futurepeak if ret is not None and futurepeak>0 else None,
                'giveback_owned_peak_pp':actualpeak-ret if ret is not None else None})
        values=np.r_[500000.,daily.total_value.to_numpy()];dd=values/np.maximum.accumulate(values)-1
        total=values[-1]/500000-1;annual=(1+total)**(250/len(daily))-1;mdd=float(dd.min())
        own=[r for r in rounds if r['case']==key];closed=[r for r in own if r['status']=='closed']
        if ledger.shares.iloc[-1]==0:assert abs(sum(r['net_pnl'] for r in closed)-(values[-1]-500000))<1e-5
        summaries.append({'case':key,'rule':case['rule'],'hard_stop':case['hard_stop'],'annual_return':annual,
            'max_drawdown':mdd,'calmar':annual/abs(mdd) if mdd<0 else None,'end_value':values[-1],
            'buy_fills':len(buys),'sell_fills':len(sells),'skipped_signals':len(d['entry_dates'])-len(buys),
            'holding_fraction':len(exposure)/len(daily),'mean_holding_sessions':np.mean([r['official_holding_sessions'] for r in own]),
            'worst_closed_trade':min([r['net_return'] for r in closed],default=None),
            'median_full_future_capture_closed':np.median([r['capture_full_future'] for r in closed if r['capture_full_future'] is not None]) if closed else None,
            'mean_owned_giveback_pp':np.mean([r['giveback_owned_peak_pp'] for r in closed]) if closed else None,
            'terminal_shares':float(ledger.shares.iloc[-1]),'terminal_receivable':float(ledger.receivable.iloc[-1]),
            'fees':float(t.cost.sum())})
        for year,group in daily.groupby(pd.to_datetime(daily.date).dt.year.to_numpy()):
            first=daily.index.get_loc(group.index[0]);base=float(daily.iloc[first-1].total_value) if first else 500000.
            pathvalues=np.r_[base,group.total_value.to_numpy()]
            yearly.append({'case':key,'year':int(year),'return':pathvalues[-1]/base-1,
                'within_year_drawdown':float((pathvalues/np.maximum.accumulate(pathvalues)-1).min())})
        checks.append({'case':key,'daily_rows':len(daily),'cash_receivable_shares_nav_fees_reconciled':True,
            'closed_pnl_reconciled':ledger.shares.iloc[-1]==0,'open_position':ledger.shares.iloc[-1]>0})
        curves[key]=(pd.to_datetime(daily.date),daily.total_value.to_numpy()/500000.-1,dd[1:])
    pd.DataFrame(summaries).to_csv(OUT/'portfolio_summary_510500.csv',index=False)
    pd.DataFrame(rounds).to_csv(OUT/'portfolio_round_trips.csv',index=False)
    pd.DataFrame(skipped,columns=['case','candidate_entry_date','reason']).to_csv(OUT/'portfolio_skipped_signals.csv',index=False)
    pd.DataFrame(yearly).to_csv(OUT/'portfolio_annual.csv',index=False)
    write(OUT/'portfolio_verification.json',{'cases':checks,'scope':'510500 only; not all170 events','costs_included':True})
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.ticker import PercentFormatter
    for index,name,title in [(1,'portfolio_equity.png','510500 conditional single-position portfolios'),(2,'portfolio_drawdown.png','510500 conditional closing portfolio drawdown')]:
        fig,ax=plt.subplots(figsize=(11,5),constrained_layout=True)
        for key in ['hold20_no_stop','hold_20','trail_0.05','trail_0.08','trail_0.1','ma_20','nohigh_10','stall_1.5']:
            ax.plot(curves[key][0],curves[key][index],label=key,linewidth=1.1)
        ax.yaxis.set_major_formatter(PercentFormatter(1));ax.grid(alpha=.2);ax.legend(fontsize=8);ax.set_title(title)
        fig.savefig(OUT/name,dpi=160);plt.close(fig)
    print(pd.DataFrame(summaries).to_string(index=False))


if __name__=='__main__':calculate()
