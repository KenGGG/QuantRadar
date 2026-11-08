"""Independent source/identity/decision/cash audit of the same-data comparison."""
import hashlib
import json
from pathlib import Path
import sys
import math

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
import numpy as np
import pandas as pd
from quantradar2.kronos_canonical import sample_identity,hashed,PREDICTED

OUT=ROOT/'var/china-etf-policy/kronos-same-data-v1'


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def read(path):return json.loads(path.read_text(encoding='utf-8'))


def scalar_accounts(bars, decisions, start, cost):
    """Cash/unit accounting without vectorized weights or research helpers."""
    lookup={r.signal_date:r for r in decisions.itertuples()}
    ma_state=0
    targets=[]
    prices=bars.close.to_numpy()
    for i,price in enumerate(prices):
        if i>=19:
            mean=sum(float(v) for v in prices[i-19:i+1])/20
            if price>mean:ma_state=1
            elif price<mean:ma_state=0
        targets.append(ma_state)
    output={}
    for name in ['KRONOS','MA20','BUY_HOLD']:
        cash=100000.;units=0.;pending=False;exit_at=None;previous_target=0
        equity=[];cash_values=[];market=[];fees=[]
        for i in range(start,len(bars)):
            price=float(prices[i]);fee=0.
            if name=='KRONOS':
                if units and i==exit_at:
                    proceeds=units*price;fee=proceeds*cost/10000
                    cash=proceeds-fee;units=0.
                if pending:
                    assert not units
                    fee=cash*cost/10000
                    units=(cash-fee)/price;cash=0.;pending=False
            else:
                target=0 if i==start else (targets[i-1] if name=='MA20' else 1)
                if target!=previous_target:
                    if target:
                        fee=cash*cost/10000;units=(cash-fee)/price;cash=0.
                    else:
                        proceeds=units*price;fee=proceeds*cost/10000;cash=proceeds-fee;units=0.
                previous_target=target
            value=cash+units*price
            equity.append(value);cash_values.append(cash);market.append(units*price);fees.append(fee)
            if name=='KRONOS' and not units and i+5<len(bars):
                decision=lookup[bars.date.iloc[i]]
                assert decision.index==i
                pending=bool(decision.enter)
                if pending:exit_at=i+5
        values=np.array(equity);nav=values/100000
        ret=np.diff(np.r_[1.,nav])/np.r_[1.,nav[:-1]]
        annual=float(nav[-1]**(250/len(nav))-1)
        vol=float(np.std(ret,ddof=1)*math.sqrt(250))
        output[name]=dict(equity=values,cash=np.array(cash_values),market=np.array(market),fees=np.array(fees),
            total_return=float(nav[-1]-1),annual_return=annual,volatility=vol,
            sharpe=annual/vol if vol else None,max_drawdown=float(np.max(1-nav/np.maximum.accumulate(np.r_[1.,nav])[1:])))
    return output


def main():
    protocol=read(OUT/'protocol.json');results=[];checks=[]
    for kind in protocol['models']:
        root=OUT/'models'/kind;identity=read(root/'identity.json')
        for item in protocol['inputs']:
            symbol=item['symbol'];directory=root/symbol
            assert (directory/'complete.json').is_file(),f'Incomplete: {kind}/{symbol}'
            assert digest(directory/'result.json')==read(directory/'complete.json')['result_sha256']
            path=OUT/'inputs'/(symbol+'.csv');assert digest(path)==item['sha256']
            assert path.read_bytes()==Path(item['source']).read_bytes()
            bars=pd.read_csv(path);result=read(directory/'result.json')
            predictions=pd.read_csv(directory/'predictions.csv',dtype={'seed':'int64'},float_precision='round_trip')
            decisions=pd.read_csv(directory/'decisions.csv')
            assert len(predictions)==len(decisions)*5
            assert not predictions.duplicated(['signal_date','horizon']).any()
            for signal,group in predictions.groupby('signal_date',sort=False):
                index=int(decisions.loc[decisions.signal_date==signal,'index'].iloc[0])
                identity_value,sample_id,seed=sample_identity(bars,index,protocol['configuration'],
                    identity['weights'],protocol['experiment_seed'],symbol=symbol)
                assert set(group.sample_id)=={sample_id} and set(group.seed)=={seed}
                assert set(group.input_sha256)=={identity_value['input_sha256']}
                assert set(group.input_end)=={signal}
                cache_id=hashed(dict(sample_id=sample_id,runtime=identity['runtime']))
                cached=read(directory/'cache'/cache_id[:2]/(cache_id+'.json'))
                assert cached['identity']==identity_value and cached['runtime']==identity['runtime']
                assert cached['rows_sha256']==hashed(cached['rows'])
                assert np.array_equal(group.sort_values('horizon')[PREDICTED].to_numpy(),
                    pd.DataFrame(cached['rows']).sort_values('horizon')[PREDICTED].to_numpy())
                fifth=group[group.horizon==5].iloc[0]
                decision=decisions[decisions.signal_date==signal].iloc[0]
                expected=float(fifth.predicted_close)/float(bars.close.iloc[index])-1
                assert abs(expected-decision.predicted_return)<1e-12
                assert bool(decision.enter)==(expected>protocol['threshold'])
            for cost in protocol['costs_each_side_bps']:
                expected=scalar_accounts(bars,decisions,249,cost)
                for name,values in expected.items():
                    ledger=pd.read_csv(directory/f'{name}-{cost}bp.csv')
                    errors=[np.max(np.abs(ledger[column].to_numpy()-values[key]))/100000
                        for column,key in [('equity_cny','equity'),('cash_cny','cash'),
                                           ('market_value_cny','market'),('fee_cny','fees')]]
                    error=float(max(errors));assert error<1e-8,(kind,symbol,name,cost,error)
                    summary=next(r for r in result['accounts'] if r['strategy']==name and r['cost_bps']==cost)
                    for field in ['total_return','annual_return','volatility','max_drawdown']:
                        assert abs(summary[field]-values[field])<1e-8
                    assert ledger.date.tolist()==bars.date.iloc[249:].tolist()
                    checks.append(dict(model=kind,symbol=symbol,strategy=name,cost_bps=cost,
                                       max_normalized_error=error))
            results.append(result)
    # Common controls must agree between the two weight versions.
    for item in protocol['inputs']:
        symbol=item['symbol']
        for strategy in ['MA20','BUY_HOLD']:
            for cost in protocol['costs_each_side_bps']:
                name=f'{strategy}-{cost}bp.csv'
                assert (OUT/'models/trained'/symbol/name).read_bytes()==(OUT/'models/base'/symbol/name).read_bytes()
    summary=dict(passed=True,models=2,symbols=7,accounts=len(checks),checks=checks,
        auditor_sha256=digest(Path(__file__)),no_orders=True,retrospective_only=True,
        weights_were_not_available_at_simulated_dates=True,etf_qualified=False)
    (OUT/'independent-audit.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    (OUT/'all-results.json').write_text(json.dumps(dict(protocol=protocol,results=results,audit=summary),
        ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(dict(passed=True,accounts=len(checks),symbols=7,models=2)))


if __name__=='__main__':main()
