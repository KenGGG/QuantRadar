"""Independent raw-open/fee/cash/unit reconstruction of paper2 account exports."""
from pathlib import Path
import argparse,json,hashlib,math
import pandas as pd
BASE=Path(__file__).resolve().parents[1]/'var/quantradar2/research/hmm-papers'

def audit(directory,bars):
    ledger=pd.read_csv(directory/'daily.csv' if (directory/'daily.csv').exists() else directory/'ledger.csv')
    trades=pd.read_csv(directory/'trades.csv');byday={d:g for d,g in trades.groupby('date')}
    cash=100000.;units=0.;position=0;entry=None;maxerror=0.;checks=0
    for row in ledger.itertuples():
        prior=bars.index[bars.index<row.date][-1]
        assert row.signal_date==prior,(directory,row.date,'noncausal signal date')
        opening=float(bars.loc[row.date,'open']);closing=float(bars.loc[row.date,'close']);target=int(row.target)
        fills=byday.get(row.date);expected=[];fee=0.
        if target and not position:
            entry=cash;units=cash/(opening*1.0015);fee=units*opening*.0015;cash=0.;expected=[('buy',units,fee,None)]
        elif position and not target:
            fee=units*opening*.0015;cash=units*opening-fee;expected=[('sell',-units,fee,cash-entry)];units=0.;entry=None
        assert (0 if fills is None else len(fills))==len(expected)
        for fill,(side,change,cost,profit) in zip([] if fills is None else fills.itertuples(),expected):
            assert fill.side==side and fill.signal_date==prior and math.isclose(fill.price,opening,rel_tol=1e-12)
            assert math.isclose(fill.unit_change,change,rel_tol=1e-11,abs_tol=1e-9)
            assert math.isclose(fill.fee,cost,rel_tol=1e-11,abs_tol=1e-8)
            if profit is not None:assert math.isclose(fill.realized_profit,profit,rel_tol=1e-10,abs_tol=1e-7)
        equity=cash+units*closing
        for actual,expected_value in [(row.cash_cny,cash),(row.units,units),(row.equity_cny,equity),(row.fee_cny,fee),(row.nav,equity/100000.)]:
            err=abs(actual-expected_value);maxerror=max(maxerror,err)
            assert math.isclose(actual,expected_value,rel_tol=1e-10,abs_tol=1e-7),(directory,row.date,actual,expected_value)
        position=target;checks+=1
    return {'directory':directory.name,'days':checks,'fills':len(trades),'max_absolute_error':maxerror}

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',default='timing-models-v3');args=parser.parse_args()
    root=BASE/args.output;result=json.loads((root/'result.json').read_text());evidence=[];failed=[]
    bars={m:pd.read_csv(BASE/f'timing-inputs-v1/{m}.csv',index_col='date') for m in ['CSI300','SP500']}
    for record in result['records']:
        if record.get('status')=='FAILED_NONFINITE_FIT':failed.append(record['id']);continue
        directory=root/record['id']
        for name,identity in record['files'].items():
            p=root/name if args.output in ('timing-controls-v1','timing-controls-v2') else directory/name
            assert hashlib.sha256(p.read_bytes()).hexdigest()==identity,('file changed',p)
        if 'variants' in record:
            for mode in record['variants']:
                # Avoid copying exports: pass explicit variant paths to audit.
                evidence.append(audit_variant(directory,mode,bars[record['market']]))
        else:
            account=audit(directory,bars[record['market']])
            if args.output in ('timing-append-only-v1','timing-append-only-v2'):
                for name,identity in record['sources'].items():
                    assert hashlib.sha256((BASE/name).read_bytes()).hexdigest()==identity
                states=pd.read_csv(directory/'states.csv').set_index('date')
                ledger=pd.read_csv(directory/'daily.csv')
                assert states.index.is_unique and states.index.is_monotonic_increasing
                expected=states.signal.shift().reindex(ledger.date)
                assert expected.notna().all() and expected.tolist()==ledger.target.tolist()
                assert (states.pool_size.diff().loc[ledger.date]>=0).all()
                assert states.pool_size.loc[ledger.signal_date.iloc[0]]==len(record['initial_pool'])
                assert states.pool_size.iloc[-1]==len(record['terminal_pool'])
                account['prior_signal_targets_checked']=len(ledger)
            evidence.append(account)
    report={'passed':True,'accounts':len(evidence),'failed_models':failed,'evidence':evidence,
        'scope':'Independent next-open raw prices, strict previous-session signal dates, fills, fees, realized profits, cash/units/NAV; model methodology separate.'}
    (root/'independent-account-audit.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'passed':True,'accounts':len(evidence),'failed_models':failed}))

def audit_variant(directory,mode,bars):
    # Path facade keeps the scalar audit identical for both export layouts.
    class Variant:
        name=directory.name+'-'+mode
        def __truediv__(self,name):
            return directory/(mode+'-'+name)
    return audit(Variant(),bars)

if __name__=='__main__':main()
