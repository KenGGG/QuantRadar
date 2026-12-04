"""Independently reconcile HMM native selections, raw fills, shares/cash and NAV."""
from pathlib import Path
from collections import defaultdict
import argparse
import hashlib
import json
import math

import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'var/quantradar2/research/hmm-papers'


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--smoke',action='store_true');parser.add_argument('--replay',action='store_true');parser.add_argument('--output');args=parser.parse_args()
    run=BASE/(args.output or ('native-smoke-v1' if args.smoke else 'native-run-v1'))
    if args.replay:run=run.with_name(run.name+'-replay')
    done=json.loads((run/'DONE.json').read_text(encoding='utf-8'))
    request=json.loads((run/'request.json').read_text(encoding='utf-8'))
    models=BASE/request.get('models','stock-model-v1')
    for name,identity in done['files'].items():
        assert hashlib.sha256((run/name).read_bytes()).hexdigest()==identity
    prepared=BASE/request.get('prepared','native-prepared-v1')
    data=json.loads((prepared/'dataset.json').read_text(encoding='utf-8'))
    calendar={d:i for i,d in enumerate(data['calendar'])}
    selection=json.loads((run/'selection_audit.json').read_text(encoding='utf-8'))
    price_cache={}
    def bar(symbol,day):
        if symbol not in price_cache:
            price_cache[symbol]=np.load(prepared/'market'/(symbol+'.npz'))['values']
        return price_cache[symbol][calendar[day]]
    for decision in selection:
        execution,signal=decision['execution_date'],decision['signal_date']
        assert signal<execution
        signal_pos=calendar[signal]
        assert data['calendar'][signal_pos+1]==execution
        factors=pd.read_csv(models/'factors'/(signal+'.csv')).set_index('symbol').factor
        factors.index=factors.index.str.replace('.SH','.XSHG',regex=False).str.replace('.SZ','.XSHE',regex=False)
        order=sorted(factors.index,key=lambda s:(-factors[s],s))
        decile={s:i+1 for i,g in enumerate(np.array_split(np.asarray(order),10)) for s in g}
        held=set(decision['holdings_before'])
        adjusted={s:(11-decile[s])*(1.15 if s in held else 1) for s in order}
        chosen=sorted(order,key=lambda s:(-adjusted[s],-factors[s],s))[:len(order)//10]
        assert set(chosen)==set(decision['weights'])
        assert all(abs(w-1/len(chosen))<1e-14 for w in decision['weights'].values())
    sizing={r['execution_date']:r for r in selection}
    daily=pd.read_csv(run/'daily_records.csv');daily['day']=daily.date.str[:10]
    positions=pd.read_csv(run/'daily_positions.csv');positions['day']=positions.date.str[:10]
    trades=pd.read_csv(run/'trades.csv');trades['day']=trades.iloc[:,0].str[:10]
    corporate=pd.read_csv(run/'dividend_split_events.csv') if (run/'dividend_split_events.csv').exists() else pd.DataFrame()
    by_event={d:g for d,g in corporate.groupby(corporate.strategy_time.str[:10],sort=False)} if not corporate.empty else {}
    by_trade={d:g for d,g in trades.groupby('day',sort=False)}
    by_position={d:g for d,g in positions.groupby('day',sort=False)}
    raw=json.loads((prepared/'corporate-actions.json').read_text(encoding='utf-8'))
    actions={r['symbol'].replace('.SH','.XSHG').replace('.SZ','.XSHE'):r['events'] for r in raw['rows']}
    marks={};suspended_valuations=[];max_raw_difference=0.
    effective_policy='corporate_policy' in request
    source_entitlement_checks=0
    cash=100000.;amounts=defaultdict(int);max_cash=0.;max_nav=0.;max_quote=0.;max_open=0.;budget_checks=0
    held_pairs=set()
    rights_issues=()
    if 'rights_policy' in request:
        from v2_hmm_rights_diagnostic import ISSUES
        rights_issues=ISSUES
        reported_rights=json.loads((run/'rights.json').read_text(encoding='utf-8'))
    rights_entitlements={}
    pending_rights={}
    rights_events=[]
    pending_marks=[]
    for record in daily.itertuples():
        day=record.day
        if effective_policy:
            expected_cash=0.;expected_splits={}
            for symbol,quantity in amounts.items():
                if not quantity:continue
                for event in actions.get(symbol,[]):
                    if event['date']!=day:continue
                    scale=1+event['stock_bonus']+event['stock_gift']
                    if abs(scale-1)>1e-9:expected_splits[symbol]=round(quantity*scale)
                    expected_cash+=quantity*event['interest']*.8
            reported_cash=sum(float(e.cash_in) for e in by_event.get(day,pd.DataFrame()).itertuples() if pd.notna(getattr(e,'cash_in',np.nan)))
            reported_splits={e.code:int(e.new_amount) for e in by_event.get(day,pd.DataFrame()).itertuples() if pd.notna(getattr(e,'new_amount',np.nan))}
            assert abs(expected_cash-reported_cash)<.00001,(day,'independent source dividend cash',expected_cash,reported_cash)
            assert expected_splits==reported_splits,(day,'independent source split entitlement',expected_splits,reported_splits)
            source_entitlement_checks+=len(expected_splits)+(expected_cash>0)
        for symbol in list(marks):
            for event in actions.get(symbol,[]):
                if event['date']==day:
                    # Native split bookkeeping preserves position market value;
                    # a suspended row is a carried stale quote, not a new close.
                    marks[symbol]=(marks[symbol]-(event['interest'] if effective_policy and bool(bar(symbol,day)[6]) else 0.))/(1+event['stock_bonus']+event['stock_gift'])
        for event in by_event.get(day,pd.DataFrame()).itertuples():
            if pd.notna(getattr(event,'new_amount',np.nan)):amounts[event.code]=int(event.new_amount)
            if pd.notna(getattr(event,'cash_in',np.nan)):cash+=float(event.cash_in)
        pending_value=0.
        for symbol, record_date, payment, _, ex_date, listing, percent, cents in rights_issues:
            if day==payment:
                quantity, remainder=divmod(rights_entitlements[symbol]*percent,100)
                cost=quantity*cents/100
                assert not remainder and cash>=cost-1e-8
                pending_rights[symbol]=quantity
                cash-=cost
                rights_events.append(dict(date=day,symbol=symbol,event='subscribe',shares=quantity,cash=-cost))
            if payment<=day<listing:
                quantity=pending_rights[symbol]
                value=quantity*cents/100 if day<ex_date else quantity*float(bar(symbol,day)[3])
                pending_value+=value
                pending_marks.append(dict(date=day,symbol=symbol,shares=quantity,value=value))
            if day==listing:
                quantity=pending_rights.pop(symbol)
                amounts[symbol]+=quantity
                rights_events.append(dict(date=day,symbol=symbol,event='list',shares=quantity,cash=0.))
        available=dict(amounts)
        for _,fill in by_trade.get(day,pd.DataFrame()).iterrows():
            values=fill.tolist();symbol=values[1];amount=abs(int(values[2]));price=float(values[3]);turnover=float(values[4]);buy=values[8]=='买入'
            assert symbol.endswith(('.XSHG','.XSHE'))
            quote=bar(symbol,day)
            assert not bool(quote[6]),(day,symbol,'paused execution')
            max_open=max(max_open,abs(price-float(quote[0])))
            assert abs(price-float(quote[0]))<.00001,(day,symbol,'not opening quote')
            assert abs(turnover-amount*price)<1e-5
            assert abs(float(fill['cost'])-turnover*.002)<1e-5
            if buy:
                assert symbol in sizing[day]['weights']
                budget=sizing[day]['weights'][symbol]*sizing[day]['sizing_equity']
                assert turnover<=budget+1e-5,(day,symbol,'budget raised',turnover,budget)
                budget_checks+=1
            else:
                assert amount<=available.get(symbol,0),(day,symbol,'T+1 violation')
                available[symbol]=available.get(symbol,0)-amount
            cash+=(-turnover if buy else turnover)-float(fill['cost'])
            if rights_issues:
                assert cash>=-1e-8,(day,symbol,'cash shortfall')
            amounts[symbol]+=amount if buy else -amount
        snapshot=by_position.get(day,pd.DataFrame())
        actual={r.code:int(r.amount) for r in snapshot.itertuples()}
        expected={s:q for s,q in amounts.items() if q}
        assert actual==expected,(day,'share reconciliation')
        for r in snapshot.itertuples():
            frozen=bar(r.code,day);quoted=float(frozen[3]);paused=bool(frozen[6])
            expected_mark=marks[r.code] if paused else quoted
            difference=abs(float(r.price)-expected_mark);max_quote=max(max_quote,difference)
            max_raw_difference=max(max_raw_difference,abs(float(r.price)-quoted))
            if paused and abs(expected_mark-quoted)>=.00001:
                suspended_valuations.append({'date':day,'symbol':r.code,'native_mark':expected_mark,'stale_carried_raw':quoted})
            if difference>=.00001:
                failure={'date':day,'symbol':r.code,'position_price':float(r.price),'independent_expected_mark':expected_mark,'frozen_raw_close':quoted,'raw_bar':frozen.tolist()}
                (run/'AUDIT_FAILURE.json').write_text(json.dumps(failure,indent=2)+'\n',encoding='utf-8')
                raise AssertionError(failure)
            marks[r.code]=expected_mark
            held_pairs.add((day,r.code))
        nav=cash+pending_value+math.fsum(float(r.amount)*float(r.price) for r in snapshot.itertuples())
        for symbol, record_date, *_ in rights_issues:
            if day==record_date:
                rights_entitlements[symbol]=amounts[symbol]
        max_cash=max(max_cash,abs(cash-record.cash));max_nav=max(max_nav,abs(nav-record.total_value))
        assert abs(cash-record.cash)<.02 and abs(nav-record.total_value)<.02,(day,'cash/NAV reconciliation')
    assert max_quote<.00001
    if rights_issues:
        assert not pending_rights
        assert reported_rights==dict(events=rights_events,pending_marks=pending_marks)
    rights=[]
    before={(r['execution_date'],s) for r in selection for s in r['holdings_before']}
    for asset in raw['rows']:
        s=asset['symbol'].replace('.SH','.XSHG').replace('.SZ','.XSHE')
        for event in asset['events']:
            if any(s==issue[0] and event['date']==issue[4] for issue in rights_issues):
                continue
            if event['allot_num'] and ((event['date'],s) in held_pairs or (event['date'],s) in before):
                rights.append({'date':event['date'],'symbol':s,'allot_num':event['allot_num']})
    result={'arithmetic_and_causality_passed':True,'days':len(daily),'decisions':len(selection),
        'fills':len(trades),'buy_budget_checks':budget_checks,'max_cash_error_cny':max_cash,'max_NAV_error_cny':max_nav,
        'max_independent_mark_error':max_quote,'max_raw_or_stale_close_difference':max_raw_difference,'suspended_split_adjusted_marks':suspended_valuations,'max_opening_fill_error':max_open,
        'independent_source_entitlement_checks':source_entitlement_checks,
        'independent_rights_lifecycle_checks':len(rights_events)+len(pending_marks),
        'held_rights_issues_not_modeled_by_native_event_adapter':rights,
        'strict_reproduction_accepted':False,'live_trades':False,
        'qualification':'native next-open daily approximation; industry, historical-vintage and author-convention gaps remain'}
    (run/'INDEPENDENT_AUDIT.json').write_text(json.dumps(result,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print(json.dumps(result))


if __name__=='__main__':main()
