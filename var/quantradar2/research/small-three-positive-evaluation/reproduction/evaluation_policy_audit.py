"""Independent checks of declared delay, budget and execution-cost rules."""
import json
from collections import defaultdict
from pathlib import Path
import numpy as np
import pandas as pd
from .small_three_evaluation import BASE_ROOT,FUNDS

def validate_signals(selections,signals,calendar,lag):
    selected={s['date']:s for s in selections};sessions={d:i for i,d in enumerate(calendar)}
    if lag:
        assert len(signals)==len(selections)-lag
        assert [s['origin'] for s in signals]==[s['date'] for s in selections[:-lag]]
        assert [s['execution'] for s in signals]==[s['date'] for s in selections[lag:]]
    else:assert not signals
    for signal in signals:
        assert sessions[signal['execution']]-sessions[signal['origin']]==lag and lag>0
        origin=selected[signal['origin']]
        assert signal['stocks']==origin['selected'] and signal['funds']==origin['funds']
        assert signal['position_size']==origin['position_size']
    return len(signals)

def audit_policy(directory,case,frames=None):
    root=Path(directory);frames=frames if frames is not None else {}
    data=json.loads((BASE_ROOT/'prepared/dataset.json').read_text(encoding='utf-8'))
    dates=data['calendar'];calendar={d:i for i,d in enumerate(dates)}
    selections=json.loads((root/'selection_audit.json').read_text(encoding='utf-8'))
    signals=json.loads((root/'delay_audit.json').read_text(encoding='utf-8'))
    checked=validate_signals(selections,signals,dates,case.get('delay_days',0))
    signal_by_day={s['execution']:s for s in signals} if case.get('delay_days') else {s['date']:s for s in selections}
    records=pd.read_csv(root/'daily_records.csv');trades=pd.read_csv(root/'trades.csv');trades['day']=trades.iloc[:,0].str[:10]
    ep=root/'dividend_split_events.csv';events=pd.read_csv(ep) if ep.exists() else pd.DataFrame()
    by_events={d:g for d,g in events.groupby(events.strategy_time.str[:10])} if not events.empty else {}
    by_trades={d:g for d,g in trades.groupby('day')};cash=100000.;held=defaultdict(int);buy_checks=fee_checks=0
    def bar(symbol,day):
        if symbol not in frames:frames[symbol]=np.load(BASE_ROOT/'prepared/market'/(symbol+'.npz'))['values']
        return frames[symbol][calendar[day]]
    for _,record in records.iterrows():
        day=record.date[:10]
        for _,event in by_events.get(day,pd.DataFrame()).iterrows():
            if pd.notna(event.get('new_amount')):held[event.code]=int(event.new_amount)
            if pd.notna(event.get('cash_in')):cash+=float(event.cash_in)
        for _,trade in by_trades.get(day,pd.DataFrame()).iterrows():
            symbol=trade.iloc[1];quantity=int(trade.iloc[2]);notional=float(trade.iloc[4]);opening=float(bar(symbol,day)[0]);buy=quantity>0
            assert not bool(bar(symbol,day)[6]) and opening>0
            assert .989<=float(trade.iloc[3])/opening<=1.011,(case['id'],day,symbol,'protective bound')
            multiplier=case.get('commission_multiplier',1);extra=case.get('extra_cost_bp',0)/10000
            assert abs(trade.commission-max(notional*.0003*multiplier,5*multiplier))<1e-6
            base_tax=0 if buy or symbol in FUNDS else .001
            assert abs(trade.tax-notional*(base_tax+extra))<1e-6
            fee_checks+=1
            if case.get('mode')=='equal_hold':
                assert buy and symbol in FUNDS and day==records.date.iloc[0][:10]
                maximum=int((100000/3/opening+1e-8)/100)*100
                assert quantity<=maximum
            else:
                signal=signal_by_day[day];stocks=signal.get('stocks',signal.get('selected',[]));funds=signal['funds'];budget=signal['position_size']
                if buy:
                    if symbol in FUNDS:
                        assert symbol in funds and cash+1e-6>=5*budget
                        maximum=int((budget/opening+1e-8)/100)*100
                    else:
                        assert symbol in stocks and held[symbol]==0 and cash+1e-6>=budget
                        target=max(budget,100*opening)
                        maximum=int(target/opening+1e-8) if symbol.startswith(('688','689')) else int((target/opening+1e-8)/100)*100
                    assert quantity<=maximum,(case['id'],day,symbol,quantity,maximum)
                    buy_checks+=1
                else:assert symbol not in stocks+funds
            held[symbol]+=quantity;cash+=(-notional if buy else notional)-float(trade.cost)
        assert abs(cash-record.cash)<.00001
    return {'status':'PASSED','delay_source_checks':checked,'buy_budget_checks':buy_checks,'commission_tax_cost_checks':fee_checks,'open_price_and_pause_checks':len(trades)}
