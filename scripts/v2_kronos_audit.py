"""Independently reconcile persisted Kronos forecasts, selection and ledgers."""
import hashlib
import json
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.stats import spearmanr
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'var/kronos/reproduction'


def main():
    result=json.loads((OUT/'result.json').read_text(encoding='utf-8'))
    bars=pd.read_csv(OUT/'bars.csv').set_index('date')
    assert hashlib.sha256((OUT/'bars.csv').read_bytes()).hexdigest()==result['data']['bars_sha256']
    dates=bars.index.tolist();indices={day:i for i,day in enumerate(dates)}
    selections=json.loads((OUT/'rolling-selection.json').read_text(encoding='utf-8'))
    assert len(selections)==9
    checked=0
    for selection in selections:
        assert len(selection['grid'])==48
        prior=str(pd.Period(selection['month'],'M')-1)
        for candidate in selection['grid']:
            data=pd.read_csv(OUT/'predictions'/(candidate['key']+'.csv'))
            block=data[(data.horizon==5)&data.signal_date.str.startswith(prior)&(data.target_date<selection['cutoff'])]
            assert len(block)==candidate['observations']
            actual=block.target_date.map(bars.close)
            computed=spearmanr(block.predicted_close,actual).statistic
            if candidate['score'] is None:assert not np.isfinite(computed)
            else:assert abs(computed-candidate['score'])<1e-12
            checked+=1
        best=sorted([r for r in selection['grid'] if r['score'] is not None],key=lambda row:(-row['score'],row['key']))[0]
        assert selection['winner']==best
        assert selection['validation_max_target']<selection['cutoff']
        chosen=pd.read_csv(OUT/'predictions'/('rolling-'+selection['month']+'.csv'))
        for field in ['T','top_p','lookback']:
            assert np.allclose(chosen[field],best['config'][field])
    ledgers=0
    for variant in result['variants']:
        name=variant['id']
        forecasts=pd.read_csv(OUT/'predictions'/(name+'.csv'))
        assert not forecasts.duplicated(['signal_date','horizon']).any()
        assert len(forecasts)==184*5
        for row in forecasts.itertuples():
            assert row.input_end==row.signal_date
            assert indices[row.target_date]-indices[row.signal_date]==row.horizon
        for account in variant['accounts']:
            bps=account['summary']['cost_bps_each_side'];cost=bps/10000
            cash=1.;units=0.;fills=account['fills'];daily=account['daily']
            for day in daily:
                for fill in [f for f in fills if f['date']==day['date']]:
                    price=bars.loc[day['date'],'open' if fill['phase']=='open' else 'close']
                    assert fill['price']==price
                    assert abs(fill['fee']-fill['units']*price*cost)<1e-12
                    if fill['side']=='buy':
                        assert indices[fill['date']]==indices[fill['signal_date']]+1
                        predicted=forecasts[(forecasts.signal_date==fill['signal_date'])&(forecasts.horizon==5)].iloc[0].predicted_close
                        assert predicted/bars.loc[fill['signal_date'],'close']-1>.005
                        cash-=fill['units']*price+fill['fee'];units+=fill['units']
                    else:
                        cash+=fill['units']*price-fill['fee'];units-=fill['units']
                assert abs(cash-day['cash'])<1e-10
                assert abs(units-day['units'])<1e-12
                assert abs(cash+units*bars.loc[day['date'],'close']-day['nav'])<1e-10
            for trade in account['trades']:
                assert indices[trade['exit_date']]-indices[trade['entry_date']]==4
            path=np.r_[1.,[day['nav'] for day in daily]]
            assert abs(path[-1]-1-account['summary']['total_return'])<1e-12
            drawdown=-np.min(path/np.maximum.accumulate(path)-1)
            assert abs(drawdown-account['summary']['max_drawdown'])<1e-12
            ledgers+=1
    value=dict(passed=True,checked_monthly_candidates=checked,reconciled_accounts=ledgers,
               forecasts_per_variant=184*5,cutoff_and_target_alignment=True,
               exact_cost_and_cash_reconstruction=True,full_report_reproduction=False)
    (OUT/'independent-audit.json').write_text(json.dumps(value,indent=2),encoding='utf-8')
    print(json.dumps(value))


if __name__=='__main__':main()
