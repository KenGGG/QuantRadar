"""Independent frozen selection and exported-ledger reconciliation."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'var/quantradar2/research/small-three-positive'

def read(p):return json.loads(p.read_text(encoding='utf-8'))
def main():
    ap=argparse.ArgumentParser();ap.add_argument('run_id');args=ap.parse_args()
    run=ROOT/'var/quantradar2/runs'/args.run_id
    data=read(run/'prepared/dataset.json');history=read(run/'prepared/history.json')
    features=np.load(run/'prepared/financial.npy',mmap_mode='r')
    symbols=data['symbols'];si={s:i for i,s in enumerate(symbols)}
    dates=pd.DatetimeIndex(data['financial_calendar'])
    selection=read(run/'selection_audit.json');queries=read(run/'financial_queries.json')
    assert len(selection)==len(queries)==1699
    membership=set();events=history['indexes']['399317.XSHE'];cursor=0
    differences=[];missing_financial=[]
    def jq(s):return s.replace('.SH','.XSHG').replace('.SZ','.XSHE').replace('.BJ','.XBJE')
    for day,query in zip(selection,queries):
        compact=day['date'].replace('-','')
        while cursor<len(events) and events[cursor][0]<=compact:
            _,symbol,action=events[cursor]
            if action==1:membership.add(symbol)
            else:membership.discard(symbol)
            cursor+=1
        universe=[]
        for symbol in sorted(membership):
            status=0
            for effective,flag in history['st'].get(symbol,[]):
                if effective>compact:break
                status=flag
            allowed=(symbol.endswith('.SH') and symbol.startswith('6')) or (symbol.endswith('.SZ') and symbol.startswith(('0','30')))
            if status==0 and allowed:universe.append(jq(symbol))
        i=dates.searchsorted(pd.Timestamp(query['asof']),side='right')-1
        rows=[(s,features[si[s],i,:4]) for s in universe]
        # Independent Python sorting: unavailable market cap sorts last.
        rows.sort(key=lambda r:(not np.isfinite(r[1][0]),r[1][0] if np.isfinite(r[1][0]) else 0))
        small=rows[:int(.1*len(universe))]
        assert [s for s,_ in small]==query['codes'],day['date']
        good=[s for s,v in small if np.isfinite(v).all() and all(v[1:]>0)][:36]
        held=set(day['holdings_before_trade'])
        expected=([s for s in good if s in held]+[s for s in good if s not in held])[:30]
        if expected!=day['selected']:differences.append(day['date'])
        assert abs(day['position_size']-.01*day['sizing_equity'])<1e-8
        missing_financial.append(sum(not np.isfinite(v).all() for _,v in small))
    assert not differences,differences[:10]
    daily=pd.read_csv(run/'daily_records.csv');daily['day']=daily['date'].str[:10]
    positions=pd.read_csv(run/'daily_positions.csv');positions['day']=positions['date'].str[:10]
    trades=pd.read_csv(run/'trades.csv');trades['day']=trades.iloc[:,0].str[:10]
    assert not any(s.endswith(('.XBJE','.BJ')) for s in trades.iloc[:,1])
    market={};calendar={d:i for i,d in enumerate(data['calendar'])};quote_error=0.;fill_violations=[]
    def bars(symbol):
        if symbol not in market:market[symbol]=np.load(run/'prepared/market'/(symbol+'.npz'))['values']
        return market[symbol]
    for _,position in positions.iterrows():
        close=bars(position.code)[calendar[position.day],3]
        quote_error=max(quote_error,abs(float(position.price)-close))
    assert quote_error<.00001,('Daily valuation differs from frozen close',quote_error)
    for _,trade in trades.iterrows():
        values=trade.tolist();symbol=values[1];price=float(values[3]);bar=bars(symbol)[calendar[trade.day]]
        if symbol.startswith(('688','689')) and int(values[2])>0:assert int(values[2])>=200
        if bool(bar[6]) or not .989<=price/bar[0]<=1.011:fill_violations.append((trade.day,symbol,price,float(bar[0])))
    eventpath=run/'dividend_split_events.csv'
    corp=pd.read_csv(eventpath) if eventpath.exists() else pd.DataFrame()
    by_trade={d:g for d,g in trades.groupby('day',sort=False)}
    by_position={d:g for d,g in positions.groupby('day',sort=False)}
    by_event={d:g for d,g in corp.groupby(corp.strategy_time.str[:10],sort=False)} if not corp.empty else {}
    cash=100000.;amounts=defaultdict(int);cash_errors=[];amount_errors=[];value_errors=[]
    sizing={d['date']:d for d in selection};funds={'511220.XSHG','518880.XSHG','513500.XSHG'};budget_checks=0
    for _,record in daily.iterrows():
        d=record.day
        for _,event in by_event.get(d,pd.DataFrame()).iterrows():
            if pd.notna(event.get('new_amount')):amounts[event.code]=int(event.new_amount)
            if pd.notna(event.get('cash_in')):cash+=float(event.cash_in)
        for _,trade in by_trade.get(d,pd.DataFrame()).iterrows():
            values=trade.tolist();symbol=values[1];amount=abs(int(values[2]));turnover=float(values[4])
            direction=str(values[8]);buy=direction in {'买入','buy','BUY','Buy'}
            if buy:
                budget=sizing[d]['position_size'];opening=float(bars(symbol)[calendar[d],0])
                if symbol in funds:
                    assert symbol in sizing[d]['funds'] and cash+1e-6>=5*budget,(d,symbol,'fund cash threshold')
                    maximum=int((budget/opening+1e-8)/100)*100
                else:
                    assert symbol in sizing[d]['selected'] and symbol not in sizing[d]['holdings_before_trade'],(d,symbol,'stock selection')
                    assert cash+1e-6>=budget,(d,symbol,'stock cash threshold')
                    value=max(budget,100*opening)
                    maximum=int(value/opening+1e-8) if symbol.startswith(('688','689')) else int((value/opening+1e-8)/100)*100
                assert amount<=maximum,(d,symbol,amount,maximum)
                budget_checks+=1
            fee=float(trade['cost']);cash+=(-turnover if buy else turnover)-fee
            amounts[symbol]+=amount if buy else -amount
        snapshot=by_position.get(d,pd.DataFrame())
        actual={r.code:int(r.amount) for _,r in snapshot.iterrows()}
        expected={s:a for s,a in amounts.items() if a}
        if actual!=expected:amount_errors.append(d)
        cash_errors.append(abs(cash-record.cash))
        valuation=sum(float(r.amount)*float(r.price) for _,r in snapshot.iterrows())
        value_errors.append(abs(valuation+cash-record.total_value))
    assert max(cash_errors,default=0)<.02,max(cash_errors)
    assert not amount_errors,amount_errors[:10]
    assert max(value_errors,default=0)<.02,max(value_errors)
    held_actions=[]
    holdings={(r.day,r.code) for _,r in positions.iterrows()}|{(d['date'],s) for d in selection for s in d['holdings_before_trade']}
    for asset in read(run/'prepared/corporate-actions.json')['rows']:
        for event in asset['events']:
            if event['allot_num'] and (event['date'],jq(asset['symbol'])) in holdings:held_actions.append((asset['symbol'],event['date']))
    assert not held_actions,('Unmodelled held rights issues',held_actions)
    assert not fill_violations,fill_violations[:10]
    result={'run_id':args.run_id,'days':len(daily),'selection_days_passed':len(selection),
        'position_size_rule_passed':True,'cash_max_error':max(cash_errors),'nav_max_error':max(value_errors),
        'frozen_close_max_error':quote_error,'daily_open_fill_checks':len(trades),'beijing_trades':0,
        'buy_budget_and_cash_threshold_checks':budget_checks,
        'holdings_days_passed':len(daily),'held_rights_issues':held_actions,
        'smallest_decile_missing_facts_per_day':{'min':min(missing_financial),'max':max(missing_financial),'mean':float(np.mean(missing_financial))},
        'trades':len(trades),'events':len(corp),'status':'PASSED'}
    OUT.mkdir(exist_ok=True);(OUT/'INDEPENDENT_AUDIT.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False))

if __name__=='__main__':main()
