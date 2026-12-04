"""Independent scalar cash/unit reconstruction of paper1 theoretical accounts."""
from pathlib import Path
import hashlib
import json
import math
import argparse

import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'var/quantradar2/research/hmm-papers'


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',default='stock-accounts-v1');parser.add_argument('--panel',default='stock-panel-v1');args=parser.parse_args()
    source=BASE/args.output;panel=BASE/args.panel
    results=json.loads((source/'result.json').read_text(encoding='utf-8'))
    dates=json.loads((panel/'dates.json').read_text(encoding='utf-8'))
    symbols=json.loads((panel/'symbols.json').read_text(encoding='utf-8'))
    prices=pd.DataFrame(np.load(panel/'economic_close.npy',mmap_mode='r'),index=dates,columns=symbols)
    benchmark=pd.read_csv(BASE/'intake/000905.SH.csv').set_index('date').close
    prices['CSI500_INDEX']=benchmark/benchmark.iloc[0]
    evidence=[]
    for account in results['accounts']:
        directory=source/account['id']
        for name,identity in account['files'].items():
            assert hashlib.sha256((directory/name).read_bytes()).hexdigest()==identity
        ledger=pd.read_csv(directory/'daily.csv')
        trades=pd.read_csv(directory/'trades.csv')
        targets=pd.read_csv(directory/'targets.csv')
        byday={d:g for d,g in trades.groupby('date',sort=False)}
        targets_byday={d:g for d,g in targets.groupby('date',sort=False)}
        cash=100000.;positions={};fees=0.;max_nav_error=0.;max_cash_error=0.;max_weight_error=0.
        for row in ledger.itertuples():
            daily=byday.get(row.date)
            if daily is not None:
                for fill in daily.itertuples():
                    assert abs(fill.notional-fill.unit_change*fill.price)<max(1e-6,abs(fill.notional)*1e-12)
                    assert abs(fill.fee-abs(fill.notional)*account['cost_each_side'])<max(1e-6,abs(fill.fee)*1e-12)
                    cash-=fill.notional+fill.fee;fees+=fill.fee
                    positions[fill.symbol]=positions.get(fill.symbol,0)+fill.unit_change
                positions={s:q for s,q in positions.items() if abs(q)>1e-10}
            value=math.fsum(q*float(prices.loc[row.date,s]) for s,q in positions.items())
            equity=cash+value
            max_nav_error=max(max_nav_error,abs(equity-row.equity_cny))
            max_cash_error=max(max_cash_error,abs(cash-row.cash_cny))
            assert abs(equity-row.equity_cny)<max(1e-4,abs(equity)*1e-10)
            assert abs(cash-row.cash_cny)<max(1e-4,abs(cash)*1e-10)
            assert abs(fees-row.cumulative_fee_cny)<max(1e-5,fees*1e-10)
            if row.date in targets_byday:
                target=targets_byday[row.date].set_index('symbol').weight
                for symbol in set(target.index)|set(positions):
                    actual=positions.get(symbol,0)*float(prices.loc[row.date,symbol])/equity
                    expected=float(target.get(symbol,0))
                    max_weight_error=max(max_weight_error,abs(actual-expected))
                    assert abs(actual-expected)<1e-9
        evidence.append({'id':account['id'],'days':len(ledger),'fills':len(trades),
            'max_NAV_error_cny':max_nav_error,'max_cash_error_cny':max_cash_error,
            'max_target_weight_error':max_weight_error,'passed':True})
    result={'passed':all(r['passed'] for r in evidence),'accounts':evidence,
        'scope':'arithmetic and target exposure of fractional theoretical books only; no native execution or strict-paper acceptance'}
    (source/'independent-account-audit.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'passed':result['passed'],'accounts':len(evidence),
        'days':sum(r['days'] for r in evidence),'fills':sum(r['fills'] for r in evidence)}))


if __name__=='__main__':main()
