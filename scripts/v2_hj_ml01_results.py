"""Diagnostic OOT events, native-account ledger reconciliation and scorecards."""
import json,math,sys
from pathlib import Path
import numpy as np
import pandas as pd
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'backend'),str(ROOT/'scripts')]
from v2_hj_ml01 import OUT,PARENT,config,frames,unit_path,weights,write,DYNAMIC,cutoff_for,train_subset
from v2_hj_ml01_backtest import CASES

def diagnostics():
    c=config();fs,actions=frames();entries=pd.read_csv(OUT/'training_entries.csv');pa=pd.read_csv(OUT/'predictions_A.csv')
    b=pd.read_csv(OUT/'predictions_B.csv.gz',low_memory=False);b=b.set_index(['event_id','decision_date'])
    days=json.loads((PARENT/'data-check/calendar.json').read_text(encoding='utf-8'));pos={d:i for i,d in enumerate(days)}
    results=[]
    for event in entries[entries.event_id.isin(pa.event_id)].itertuples():
        z=unit_path(fs[event.symbol],actions[event.symbol],event.entry_date);chosen=int(pa.loc[pa.event_id==event.event_id,'selected_horizon'].iloc[0]);start=pos[event.entry_date]
        for case in CASES:
            exitday=None;price=None;reason=None;signalday=None;peak=1.;last=start
            for day,r in z.iterrows():
                t=pos[day];age=t-start+1;wealth=float(r.wealth)
                if wealth>peak:last=t
                peak=max(peak,wealth)
                trigger='initial_stop' if case!='fixed20' and wealth<=.92 else None
                cap=20 if case=='fixed20' else 60 if case=='fixed60' else chosen if case=='ML_A' else None
                expiry=cap is not None and age>=cap
                if expiry:trigger='known_expiry'
                elif case=='nohigh10' and t-last>=10:trigger=trigger or 'no_new_high'
                elif case=='trail5' and wealth<=peak*.95:trigger=trigger or 'trailing5'
                elif case=='ML_B':
                    row=b.loc[(event.event_id,day)]
                    if row.B_model_available:
                        if row.p_y_up_10<c['risk']['min_predicted_win']:trigger=trigger or 'ML_low_up_probability'
                        elif row.p_y_down_10>c['risk']['max_predicted_down_probability']:trigger=trigger or 'ML_down_risk'
                    elif t-last>=10:trigger=trigger or 'fallback_nohigh10'
                if trigger:
                    signalday=day;reason=trigger
                    if expiry:exitday=day;price=float(r.close)-.001
                    elif t+1<len(days) and days[t+1] in z.index:exitday=days[t+1];price=float(z.loc[exitday,'open'])-.001
                    break
            ret=None
            if exitday:
                r=z.loc[exitday];ret=float((r.qty*price*(1-.0003)+r.income)/((float(z.iloc[0].open)+.001)*(1+.0003))-1)
            end=exitday or z.index[-1];potential=float(((z.iloc[1:].qty*z.iloc[1:].high+z.iloc[1:].income)/(float(z.iloc[0].open)+.001)-1).max())
            owned=z.loc[:end].wealth.to_numpy();vals=np.r_[1.,owned];mdd=float((vals/np.maximum.accumulate(vals)-1).min())
            results.append({'event_id':event.event_id,'symbol':event.symbol,'fold':int(event.entry_date[:4]),'case':case,'entry_date':event.entry_date,
                'exit_signal_date':signalday,'exit_date':exitday,'exit_model_price':price,'reason':reason or 'still_holding','status':'closed' if ret is not None else 'open_at_cutoff',
                'net_proxy_return':ret,'holding_sessions':pos[end]-start+1,'mark_return_at_cutoff':float(z.iloc[-1].net) if ret is None else None,
                'unit_close_mdd':mdd,'counterfactual_peak_after_T1':potential,'capture_full_observed_peak':ret/potential if ret is not None and potential>0 else None,'scope':'diagnostic_fractional_unit_not_account'})
    r=pd.DataFrame(results);r.to_csv(OUT/'event_exits.csv',index=False)
    matched=set(r.groupby('event_id').filter(lambda g:g.net_proxy_return.notna().all()).event_id)
    summaries=[]
    for (s,case),g in r.groupby(['symbol','case']):
        g=g[g.event_id.isin(matched)]
        summaries.append({'symbol':s,'case':case,'common_closed_n':len(g),'mean_net_proxy':g.net_proxy_return.mean(),'median_net_proxy':g.net_proxy_return.median(),'win_rate':(g.net_proxy_return>0).mean(),'mean_holding':g.holding_sessions.mean()})
    pd.DataFrame(summaries).to_csv(OUT/'event_summary.csv',index=False)
    # Calibration is descriptive; no probability recalibration using these tests.
    valid=b.reset_index();scores=[];calibration=[]
    training=pd.read_csv(OUT/'training_states.csv.gz',low_memory=False).fillna({'label_end_10':''})
    training['label_end']=training.label_end_10
    priors={}
    for year in c['test_entry_years']:
        tr=train_subset(training,cutoff_for(year,days,c['embargo_sessions']),year).dropna(subset=DYNAMIC+['y_up_5','y_up_10','y_down_10'])
        w=weights(tr,True)
        for target in ['y_up_5','y_up_10','y_down_10']:priors[(year,target)]=float(np.average(tr[target],weights=w))
    for target in ['y_up_5','y_up_10','y_down_10']:
        for (s,y),g in valid.groupby(['symbol','fold']):
            z=g.dropna(subset=[target,'p_'+target]).copy()
            if not len(z):continue
            w=weights(z,True);pr=z['p_'+target].to_numpy();actual=z[target].to_numpy()
            scores.append({'symbol':s,'fold':y,'target':target,'n_rows':len(z),'n_events':z.event_id.nunique(),'weighted_brier':float(np.average((pr-actual)**2,weights=w)),
                'weighted_mean_probability':float(np.average(pr,weights=w)),'weighted_realized_frequency':float(np.average(actual,weights=w)),
                'training_prior_probability':priors[(int(y),target)],'training_prior_brier':float(np.average((priors[(int(y),target)]-actual)**2,weights=w))})
        z=valid.dropna(subset=[target,'p_'+target]).copy();z['bin']=pd.cut(z['p_'+target],bins=np.linspace(0,1,6),include_lowest=True).astype(str)
        for bucket,g in z.groupby('bin'):
            w=weights(g,True);calibration.append({'target':target,'bin':bucket,'rows':len(g),'events':g.event_id.nunique(),'mean_probability':float(np.average(g['p_'+target],weights=w)),'realized_frequency':float(np.average(g[target],weights=w))})
    pd.DataFrame(scores).to_csv(OUT/'probability_scores.csv',index=False);pd.DataFrame(calibration).to_csv(OUT/'calibration.csv',index=False)
    # A forecasts include expected return, MAE and probability for every horizon.
    forecasts=[]
    for row in pa.itertuples():
        e=entries[entries.event_id==row.event_id].iloc[0]
        for op in json.loads(row.options):
            h=op['horizon'];forecasts.append({'event_id':row.event_id,'symbol':row.symbol,'fold':row.fold,**op,'actual_net':e[f'y_net_{h}'],'actual_mae':e[f'y_mae_{h}'],'selected':h==row.selected_horizon})
    pd.DataFrame(forecasts).to_csv(OUT/'forecasts_A.csv',index=False)

def accounts():
    from quantradar2.prepared import load_snapshot,decode_frame
    parent=ROOT/'docs/research/hj-etf-02-exit-discovery';dataset,_=load_snapshot(parent/'prepared')
    raw=decode_frame(dataset['prices']['510500.XSHG']['raw']);raw.index=pd.DatetimeIndex(raw.index).strftime('%Y-%m-%d')
    summary=[];rounds=[];checks=[];annual=[];predictions=[];curves={};skipped=[]
    for case in CASES:
        target=OUT/'runs'/case
        if not (target/'DONE.json').exists():raise RuntimeError('Incomplete native '+case)
        daily=pd.read_csv(target/'daily_records.csv');daily['day']=daily.date.str[:10];daily=daily.set_index('day')
        trades=pd.read_csv(target/'trades.csv');trades['day']=trades.iloc[:,0].str[:10]
        events=json.loads((target/'corporate_events.json').read_text(encoding='utf-8'))
        delta=pd.DataFrame(0.,index=daily.index,columns=['cash','receivable','shares'])
        for _,t in trades.iterrows():
            qty=float(t.iloc[2]);price=float(t.iloc[3]);fee=float(t.cost)
            assert abs(float(t.commission)-max(5,abs(qty)*price*.0003))<1e-8 and t.tax==0
            delta.loc[t.day,'cash']-=qty*price+fee;delta.loc[t.day,'shares']+=qty
        for e in events:
            day=str(e['strategy_time'])[:10]
            if e['event_type']=='现金分红':
                assert e['cash_available_on_ex_date'] is False
                delta.loc[day,'receivable']+=float(e['cash_in'])
            elif e['event_type']=='dividend_payment':
                delta.loc[day,'receivable']-=float(e['amount']);delta.loc[day,'cash']+=float(e['amount'])
            elif e.get('old_amount') is not None:
                assert int(e['new_amount'])==math.ceil(float(e['old_amount'])*float(e['official_split_ratio'])-1e-10)
                delta.loc[day,'shares']+=float(e['new_amount'])-float(e['old_amount'])
        ledger=delta.cumsum();ledger.cash+=500000
        ledger['nav']=ledger.cash+ledger.receivable+ledger.shares*raw.reindex(ledger.index).close
        np.testing.assert_allclose(ledger.cash,daily.cash,atol=1e-6,rtol=0)
        np.testing.assert_allclose(ledger.receivable,daily.dividend_receivable,atol=1e-6,rtol=0)
        np.testing.assert_allclose(ledger.nav,daily.total_value,atol=1e-6,rtol=0)
        assert ledger.cash.min()>=-1e-6 and ledger.shares.min()>=0
        exits=[]
        for line in (target/'backtest.log').read_text(encoding='utf-8').splitlines():
            if 'ML_EXIT {' in line:exits.append(json.loads(line.split('ML_EXIT ',1)[1]))
            if 'ML_PRED {' in line:predictions.append(dict(case=case,**json.loads(line.split('ML_PRED ',1)[1])))
        buys=trades[trades.iloc[:,2]>0].reset_index(drop=True);sells=trades[trades.iloc[:,2]<0].reset_index(drop=True)
        assert len(buys) in [len(sells),len(sells)+1]
        candidate=json.loads((target/'request.json').read_text(encoding='utf-8'))['entries']
        for day,event in candidate.items():
            if day not in set(buys.day):skipped.append({'case':case,'event_id':event['event_id'],'entry_date':day,'reason':'occupied or native order not filled; full cash never reused'})
        sessions=list(daily.index);exposure=set()
        for j,b in buys.iterrows():
            sell=sells.iloc[j] if j<len(sells) else None;entry=b.day;end=sell.day if sell is not None else daily.index[-1]
            if sell is not None:assert end>entry
            exposure.update(d for d in daily.index if entry<=d<=end)
            reason=next((e['reason'] for e in exits if entry<=e['date']<=end),'open_at_cutoff')
            net=float(sell.realized_pnl_net) if sell is not None else None
            initial=float(b.iloc[2])*float(b.iloc[3]);ret=net/(initial+float(b.cost)) if net is not None else None
            # Economic price-space ceiling includes saved exact corporate actions.
            params=json.loads((target/'request.json').read_text(encoding='utf-8'));qty=float(b.iloc[2]);income=0.;peak=0.;ownedpeak=0.
            for day,bar in raw.loc[entry:].iterrows():
                if day>entry:
                    for a in params['actions']:
                        if a['date']==day:
                            income+=qty*float(a.get('cash_per_share',0));qty=math.ceil(qty*float(a.get('scale_factor',1))-1e-10)
                    peak=max(peak,(qty*float(bar.high)+income)/initial-1)
                if day<end or day==end and (sell is None or '15:00' in str(sell.iloc[0])):ownedpeak=max(ownedpeak,(qty*float(bar.close)+income)/initial-1)
            rounds.append({'case':case,'symbol':'510500.XSHG','entry_date':entry,'entry_price':float(b.iloc[3]),'exit_date':end if sell is not None else None,'exit_price':float(sell.iloc[3]) if sell is not None else None,'net_pnl':net,'net_return':ret,'reason':reason,
                'status':'closed' if sell is not None else 'open_at_cutoff','holding_sessions':sessions.index(end)-sessions.index(entry)+1,'peak_capture':ret/peak if ret is not None and peak>0 else None,'giveback_owned_peak_pp':ownedpeak-ret if ret is not None else None})
        nav=np.r_[500000.,daily.total_value.to_numpy()];dd=nav/np.maximum.accumulate(nav)-1;dr=nav[1:]/nav[:-1]-1
        total=nav[-1]/500000-1;ann=(1+total)**(250/len(daily))-1;mdd=float(dd.min());closed=[r for r in rounds if r['case']==case and r['status']=='closed'];rr=[r['net_return'] for r in closed]
        wins=[r for r in rr if r>0];loss=[r for r in rr if r<=0]
        if ledger.shares.iloc[-1]==0:assert abs(sum(r['net_pnl'] for r in closed)-(nav[-1]-500000))<1e-5
        summary.append({'symbol':'510500.XSHG','case':case,'scope':'CONDITIONAL','end_value':nav[-1],'total_return':total,'annual_return':ann,'max_drawdown':mdd,'calmar':ann/abs(mdd) if mdd else None,'sharpe_rf0':float(np.mean(dr)/np.std(dr,ddof=1)*np.sqrt(250)) if np.std(dr)>0 else None,
            'win_rate':len(wins)/len(rr) if rr else None,'mean_win':float(np.mean(wins)) if wins else None,'mean_loss':float(np.mean(loss)) if loss else None,'payoff_ratio':float(np.mean(wins)/abs(np.mean(loss))) if wins and loss and np.mean(loss)!=0 else None,
            'closed_trades':len(closed),'buy_fills':len(buys),'skipped_signals':len(candidate)-len(buys),'mean_holding_sessions':float(np.mean([r['holding_sessions'] for r in rounds if r['case']==case])) if len(buys) else None,
            'holding_fraction':len(exposure)/len(daily),'mean_invested_fraction':float((ledger.shares*raw.reindex(ledger.index).close/ledger.nav).mean()),'fees':float(trades.cost.sum()),
            'win_floor_met':len(wins)/len(rr)>=config()['risk']['validation_win_floor'] if rr else False,'drawdown_ceiling_met':abs(mdd)<=config()['risk']['validation_drawdown_ceiling'],'open_terminal_shares':float(ledger.shares.iloc[-1])})
        for year,g in daily.groupby(pd.to_datetime(daily.date).dt.year.to_numpy()):
            first=daily.index.get_loc(g.index[0]);base=float(daily.iloc[first-1].total_value) if first else 500000.;v=np.r_[base,g.total_value.to_numpy()]
            annual.append({'case':case,'year':int(year),'return':v[-1]/base-1,'within_year_mdd':float((v/np.maximum.accumulate(v)-1).min())})
        checks.append({'case':case,'daily_rows':len(daily),'cash_receivable_shares_nav_fees_verified':True,'nonnegative_cash':True,'no_T0_roundtrip':True})
        curves[case]=(pd.to_datetime(daily.date),daily.total_value.to_numpy(),dd[1:])
    pd.DataFrame(summary).to_csv(OUT/'portfolio_summary.csv',index=False);pd.DataFrame(rounds).to_csv(OUT/'portfolio_round_trips.csv',index=False)
    pd.DataFrame(annual).to_csv(OUT/'portfolio_years.csv',index=False);pd.DataFrame(predictions).to_csv(OUT/'actual_account_predictions.csv',index=False)
    pd.DataFrame(skipped,columns=['case','event_id','entry_date','reason']).to_csv(OUT/'portfolio_skipped_signals.csv',index=False)
    # Explicitly represent all 42 requested combinations; blocked is never zero.
    scope=[]
    for s in config()['symbols']:
        for case in CASES:scope.append({'symbol':s,'case':case,'initial_cash':500000,'status':'CONDITIONAL' if s=='510500.XSHG' else 'BLOCKED','money_output':s=='510500.XSHG','reason':'saved issuer facts + execution assumptions' if s=='510500.XSHG' else 'corporate action qualification incomplete; not simulated as a formal account'})
    pd.DataFrame(scope).to_csv(OUT/'account_scope.csv',index=False)
    write(OUT/'ledger_verification.json',{'cases':checks,'strict_qualified':False})
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    for n,name,title in [(1,'portfolio_equity.png','510500 conditional OOT-entry accounts, 2022-2026'),(2,'portfolio_drawdown.png','510500 conditional closing drawdown')]:
        fig,ax=plt.subplots(figsize=(11,5),constrained_layout=True)
        for case in CASES:ax.plot(curves[case][0],curves[case][n],label=case,linewidth=1.2)
        ax.set_title(title);ax.grid(alpha=.2);ax.legend();fig.savefig(OUT/name,dpi=150);plt.close(fig)
    print(pd.DataFrame(summary)[['case','end_value','annual_return','max_drawdown','win_rate']].to_string(index=False))

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('action',choices=['diagnostics','accounts']);a=p.parse_args()
    {'diagnostics':diagnostics,'accounts':accounts}[a.action]()
