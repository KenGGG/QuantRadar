"""Run QuantRadar's existing next-open Kronos account on identical predictions.

Separate execution sensitivity; no neural calls, training or parameter search.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
import numpy as np
import pandas as pd
from quantradar2.kronos_research import backtest
from quantradar2.policy_flow import default_price_signals

OUT=ROOT/'var/china-etf-policy/kronos-same-data-v1'


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def summarize(ledger,cost,strategy):
    nav=ledger.equity_cny.to_numpy()/100000
    returns=np.diff(np.r_[1.,nav])/np.r_[1.,nav[:-1]]
    annual=float(nav[-1]**(250/len(nav))-1)
    vol=float(np.std(returns,ddof=1)*np.sqrt(250))
    return dict(strategy=strategy,initial_cash=100000,final_equity=float(ledger.equity_cny.iloc[-1]),
        profit_cny=float(ledger.equity_cny.iloc[-1]-100000),total_return=float(nav[-1]-1),
        annual_return=annual,max_drawdown=float(np.max(1-nav/np.maximum.accumulate(np.r_[1.,nav])[1:])),
        volatility=vol,sharpe=annual/vol if vol else None,cost_bps=cost,
        start=ledger.date.iloc[0],end=ledger.date.iloc[-1],execution='next-open',
        integer_lots=False,minimum_commission_applied=False)


def open_control(bars,signals,cost):
    cash=100000.;units=0.;prior=0.;rows=[]
    for i in range(249,len(bars)):
        target=0 if i==249 else float(signals.iloc[i-1])
        fee=0.
        if target!=prior:
            if target:
                units=cash/(float(bars.open.iloc[i])*(1+cost/10000))
                fee=units*float(bars.open.iloc[i])*cost/10000;cash=0.
            else:
                amount=units*float(bars.open.iloc[i]);fee=amount*cost/10000
                cash=amount-fee;units=0.
        prior=target
        rows.append(dict(date=bars.date.iloc[i],equity_cny=cash+units*float(bars.close.iloc[i]),
                         cash_cny=cash,units=units,fee_cny=fee))
    return pd.DataFrame(rows)


def audit_native_closed_trades(bars,account,cost):
    """Independent closed-form trade products and in-position daily valuation."""
    expected=pd.Series(1.,index=bars.date.iloc[249:])
    capital=1.;previous_end=None
    for trade in account['trades']:
        start,end=trade['entry_date'],trade['exit_date']
        assert start<=end
        if previous_end is not None:assert start>previous_end
        entry_open=float(bars.loc[bars.date==start,'open'].iloc[0])
        exit_close=float(bars.loc[bars.date==end,'close'].iloc[0])
        units=capital/(entry_open*(1+cost/10000))
        mask=(bars.date>=start)&(bars.date<end)
        for row in bars.loc[mask].itertuples():expected.loc[row.date]=units*row.close
        capital*=exit_close/entry_open*(1-cost/10000)/(1+cost/10000)
        expected.loc[end:]=capital
        previous_end=end
    actual=pd.DataFrame(account['daily']).set_index('date').nav
    assert not account['summary']['open_position']
    error=float(np.max(np.abs(actual-expected)))
    assert error<1e-8,error
    return error


def audit_open_control(bars,signals,ledger,cost):
    """Independent vectorized close-to-close/open-switch return identity."""
    target=signals.shift(1).iloc[249:].copy();target.iloc[0]=0
    prior=target.shift(1,fill_value=0)
    close=bars.close.iloc[249:];opening=bars.open.iloc[249:]
    prev_close=bars.close.shift(1).iloc[249:]
    same=prior*(close/prev_close-1)
    enter=close/opening/(1+cost/10000)-1
    exit_return=opening/prev_close*(1-cost/10000)-1
    returns=np.where(target==prior,same,np.where(target==1,enter,exit_return))
    expected=np.cumprod(1+returns)
    error=float(np.max(np.abs(expected-ledger.equity_cny.to_numpy()/100000)))
    assert error<1e-8,error
    return error


def prepare():
    protocol=dict(parent_protocol_sha256=digest(OUT/'protocol.json'),
        source='same exact frozen input CSVs and same forecast files',
        kronos_ledger='existing quantradar2.kronos_research.backtest',
        entry='next session open',exit='fifth held session close',threshold=.005,
        initial_cash=100000,costs_bps=[0,20],controls='MA20 and hold: previous-close signal, next-open execution',
        evidence_kind='retrospective existing-weight diagnostic; not point-in-time ETF performance',
        primary_presentation='native next-open, trained model, 20bp; matched next-close also retained',
        code_sha256={str(p.relative_to(ROOT)):digest(p) for p in [Path(__file__).resolve(),
            ROOT/'backend/quantradar2/kronos_research.py',ROOT/'backend/quantradar2/policy_flow.py']})
    path=OUT/'native-protocol.json'
    if path.exists() and json.loads(path.read_text())!=protocol:raise ValueError('Native protocol identity differs')
    path.write_text(json.dumps(protocol,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


def main():
    protocol=json.loads((OUT/'protocol.json').read_text(encoding='utf-8'))
    native=json.loads((OUT/'native-protocol.json').read_text(encoding='utf-8'))
    for path,sha in native['code_sha256'].items():assert digest(ROOT/path)==sha
    results=[];checks=[]
    for item in protocol['inputs']:
        symbol=item['symbol'];bars=pd.read_csv(OUT/'inputs'/(symbol+'.csv'))
        for cost in [0,20]:
            directory=OUT/'native'/symbol;directory.mkdir(parents=True,exist_ok=True)
            for name,signals in dict(MA20=default_price_signals(bars.close).MA,
                                     BUY_HOLD=pd.Series(1.,index=bars.index)).items():
                ledger=open_control(bars,signals,cost)
                ledger.to_csv(directory/f'{name}-{cost}bp.csv',index=False,float_format='%.17g')
                result=summarize(ledger,cost,name);result.update(symbol=symbol,model='control')
                # Independent return identity plus cash/units and no borrowing.
                close=bars.set_index('date').close.loc[ledger.date].to_numpy()
                error=float(np.max(np.abs(ledger.cash_cny+ledger.units*close-ledger.equity_cny))/100000)
                assert error<1e-10 and ledger.cash_cny.min()>=0 and ledger.units.min()>=0
                error=max(error,audit_open_control(bars,signals,ledger,cost))
                results.append(result);checks.append(dict(symbol=symbol,strategy=name,cost_bps=cost,error=error))
            for kind in protocol['models']:
                source=OUT/'models'/kind/symbol
                assert (source/'complete.json').is_file()
                predictions=pd.read_csv(source/'predictions.csv',dtype={'seed':'int64'})
                account=backtest(bars,predictions,start=item['common_start'],end=item['end'],cost_bps=cost)
                error=audit_native_closed_trades(bars,account,cost)
                expected_entries=pd.read_csv(source/'decisions.csv')
                expected_entries=expected_entries[expected_entries.enter]
                assert [t['entry_date'] for t in account['trades']]==expected_entries.entry_date.tolist()
                assert [t['exit_date'] for t in account['trades']]==expected_entries.exit_date.tolist()
                ledger=pd.DataFrame(account['daily'])
                ledger['equity_cny']=ledger.nav*100000;ledger['cash_cny']=ledger.cash*100000
                ledger['units']=ledger.units*100000
                ledger.to_csv(directory/f'{kind}-KRONOS-{cost}bp.csv',index=False,float_format='%.17g')
                result=summarize(ledger,cost,'KRONOS');result.update(symbol=symbol,model=kind,
                    exposure=account['summary']['exposure'],closed_trades=account['summary']['closed_trades'])
                results.append(result);checks.append(dict(symbol=symbol,model=kind,cost_bps=cost,error=error))
    assert len(results)==56
    package=dict(protocol=native,accounts=results,audit=dict(passed=True,checks=checks),
                 retrospective_only=True,etf_qualified=False)
    (OUT/'native-results.json').write_text(json.dumps(package,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(dict(passed=True,accounts=len(results))))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--prepare',action='store_true');args=p.parse_args()
    if args.prepare:prepare()
    else:main()
