"""Independent ETF raw-share accounting and frozen-signal policy audit."""
from pathlib import Path
from collections import defaultdict
import argparse,json,hashlib,math
import pandas as pd
import numpy as np
BASE=Path(__file__).resolve().parents[1]/'var/quantradar2/research/hmm-papers'

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--replay',action='store_true');parser.add_argument('--output',choices=['timing-native-v3','timing-native-v4','timing-native-v5'],default='timing-native-v5');parser.add_argument('--models',choices=['timing-models-v2','timing-models-v3'],default='timing-models-v3');args=parser.parse_args()
    root=BASE/(args.output+('-replay' if args.replay else ''));prepared=BASE/('timing-native-prepared-v3' if args.models=='timing-models-v3' else 'timing-native-prepared-v2')
    meta=json.loads((prepared/'dataset.json').read_text());quotes=np.load(prepared/'market/510300.XSHG.npz')['values']
    bars=dict(zip(meta['calendar'],quotes));actions=json.loads((prepared/'corporate-actions.json').read_text())['rows'][0]['events'];results=[]
    for mode in ['static','dynamic','oracle']:
        directory=root/mode;done=json.loads((directory/'DONE.json').read_text())
        assert done['network_fallback'] is False
        for name,identity in done['files'].items():assert hashlib.sha256((directory/name).read_bytes()).hexdigest()==identity
        decisions=json.loads((directory/'selection_audit.json').read_text());source=pd.read_csv(BASE/args.models/f'CSI300-published_six-9/{mode}-daily.csv').set_index('date')
        assert len(decisions)==733
        for row in decisions:
            assert row['signal_date']<row['execution_date']
            assert row['signal_date']==source.loc[row['execution_date'],'signal_date']
            assert row['target']==int(source.loc[row['execution_date'],'target'])
        policy={r['execution_date']:r for r in decisions}
        daily=pd.read_csv(directory/'daily_records.csv');trades=pd.read_csv(directory/'trades.csv');positions=pd.read_csv(directory/'daily_positions.csv')
        fills={d:g for d,g in trades.groupby(trades.iloc[:,0].str[:10])};snapshots={d:g for d,g in positions.groupby(positions.date.str[:10])}
        cash=100000.;amount=0;maxerror=0.;entitlements=[]
        for row in daily.itertuples():
            day=row.date[:10];quote=bars[day];before=amount
            for event in actions:
                if event['date']!=day or amount==0:continue
                ratio=1+event['stock_bonus']+event['stock_gift']
                cash+=before*event['interest'];amount=round(before*ratio)
                assert not event['allot_num'],'ETF rights require separate semantics'
                entitlements.append({'date':day,'amount_before':before,'gross_cash':before*event['interest'],'fund_tax':0.})
            assert policy[day]['held_before']==amount
            expected_side='buy' if policy[day]['target'] and not amount else 'sell' if not policy[day]['target'] and amount else None
            today=fills.get(day,pd.DataFrame())
            assert len(today)==(1 if expected_side else 0),(mode,day,'order mismatch')
            for _,fill in today.iterrows():
                v=fill.tolist();q=abs(int(v[2]));price=float(v[3]);notional=float(v[4]);buy=v[8]=='买入'
                assert v[1]=='510300.XSHG' and not bool(quote[6])
                assert abs(price-quote[0])<1e-5 and abs(notional-q*price)<1e-6
                assert abs(float(fill['cost'])-notional*.0015)<1e-5
                assert q%100==0 and buy==(expected_side=='buy')
                if buy:assert notional+float(fill['cost'])<=cash+1e-6
                else:assert q==amount and q<=before
                cash+=(-notional if buy else notional)-float(fill['cost']);amount+=q if buy else -q
            snapshot=snapshots.get(day,pd.DataFrame())
            actual_amount=int(snapshot.amount.sum()) if not snapshot.empty else 0
            assert actual_amount==amount
            if not snapshot.empty:assert all(abs(snapshot.price-quote[3])<1e-5)
            equity=cash+amount*quote[3];error=max(abs(cash-row.cash),abs(equity-row.total_value));maxerror=max(maxerror,error)
            assert error<.02,(mode,day,error)
        results.append({'mode':mode,'future_information':mode=='oracle','days':len(daily),'fills':len(trades),'ending_cny':float(daily.total_value.iloc[-1]),'max_cash_NAV_error':maxerror,'independent_fund_entitlements':entitlements})
    output={'passed':True,'strict_reproduction_accepted':False,'accounts':results,'scope':'All raw ETF opens, fees, lots, causal signal dates, full exits, frozen fund cash entitlements, daily cash/shares/NAV.'}
    (root/'independent-audit.json').write_text(json.dumps(output,indent=2)+'\n');print(json.dumps(output))

if __name__=='__main__':main()
