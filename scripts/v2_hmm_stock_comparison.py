"""Map every paper1 displayed target to this declared diagnostic, or a data gap."""
from pathlib import Path
import json
import sys
import argparse
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.hmm_accounts import account_metrics
BASE=ROOT/'var/quantradar2/research/hmm-papers'


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--accounts',default='stock-accounts-v1');parser.add_argument('--models',default='stock-model-v1');parser.add_argument('--output',default='PAPER1_COMPARISON.json');args=parser.parse_args()
    accounts=BASE/args.accounts
    targetdoc=json.loads((ROOT/'docs/research/hmm-papers/targets.json').read_text(encoding='utf-8'))
    factor=json.loads((BASE/args.models/'result.json').read_text(encoding='utf-8'))
    accountresult=json.loads((accounts/'result.json').read_text(encoding='utf-8'))
    ledgers={r['id']:pd.read_csv(accounts/r['id']/'daily.csv') for r in accountresult['accounts']}
    schedules={name:pd.read_csv(accounts/name/'targets.csv').date.unique().tolist() for name in ledgers}
    metrics={r['id']:dict(r['metrics']) for r in accountresult['accounts']}
    decision_dates=[record['date'] for record in factor['records']]

    def wins(name,year=None):
        nav=ledgers[name].set_index('date').nav
        # The buy-and-hold index has only an opening order. Measure benchmark
        # wins on the same decision grid as the active strategy accounts.
        days=decision_dates if name=='CSI500_INDEX' else schedules[name]
        periods=[]
        for i,start in enumerate(days):
            end=days[i+1] if i+1<len(days) else nav.index[-1]
            if start>=end or year is not None and not start.startswith(str(year)):continue
            periods.append(float(nav.loc[end]/nav.loc[start]-1))
        return 100*sum(r>0 for r in periods)/len(periods) if periods else None

    for name,m in metrics.items():
        m['win_pct']=wins(name)
        rebalances=ledgers[name].set_index('date').loc[schedules[name]]
        m['turnover_pct']=float(rebalances.turnover_one_way_sum.iloc[1:].mean()*50) if len(rebalances)>1 else None
    yearly={}
    for name in ['long_short','buffered_index_hedge']:
        ledger=ledgers[name]
        for year in range(2007,2019):
            mask=ledger.date.str.startswith(str(year));part=ledger.loc[mask].copy()
            first=int(np.flatnonzero(mask)[0]);base=float(ledger.nav.iloc[first-1]) if first else 1.
            part['nav']=part.nav/base
            vals=account_metrics(part)
            if 2008<=year<=2017:
                vals['annual_pct']=vals['return_pct']
            vals['win_pct']=wins(name,year)
            yearly[name,str(year)]=vals
    mapped={
        ('table1','多空'):'long_short',('table1','多头'):'decile1',('table1','中证500'):'CSI500_INDEX',
        ('table3','指数对冲'):'buffered_index_hedge',('table3','多头'):'buffered_long',('table3','中证500'):'CSI500_INDEX',
        ('table7','long_short'):'long_short',('table7','index_hedge'):'buffered_index_hedge'}
    comparisons=[]
    for target in targetdoc['targets']:
        if target['paper']!=1:continue
        table,row,key=target['table'],target['row'],target['metric'];value=None;reason=None
        if (table,row) in mapped:value=metrics[mapped[table,row]].get(key)
        elif table in ['table2','table4']:value=yearly['long_short' if table=='table2' else 'buffered_index_hedge',row].get(key)
        elif table in ['table5','table6'] or table=='table7' and row=='industry_neutral':
            reason='Historical SW1 industry labels/weights and two old-code capital/action histories unavailable; no current-industry substitution.'
        elif table=='figure12':value=metrics['decile'+row]['return_pct']
        elif table=='section4.2.1':value=factor['mean_IC' if key=='mean' else 'std_IC_ddof1']
        if value is None and reason is None:reason='Statistic undefined under declared diagnostic convention'
        difference=value-target['displayed_value'] if value is not None else None
        match=abs(difference)<=target['tolerance_display_units']+1e-12 if difference is not None else None
        comparisons.append(target|{'local_value':value,'difference_display_units':difference,
            'numerical_match':match,'status':'unavailable' if value is None else 'matched_display_precision' if match else 'different',
            'reason':reason,'strict_reproduction_accepted':False})
    output={'paper':1,'status':'PARTIAL_METHOD_DIAGNOSTIC_NOT_STRICT_REPRODUCTION','targets':comparisons,
        'counts':{s:sum(r['status']==s for r in comparisons) for s in ['unavailable','matched_display_precision','different']},
        'metric_conventions':{'annualization':'250 sessions compound',
            'win_rate':'positive signal-close to next-signal-close post-fee NAV intervals; index uses model decision dates; terminal partial interval included',
            'turnover':'half of gross absolute traded notional divided by pretrade equity, excluding first allocation',
            'yearly':'year-end NAV divided by previous year-end; full calendar years use realized return as annual return; partial years use 250-session annualization',
            'benchmark':'actual QMT CSI500 index; paper figures also label500equal-weight, whose exact convention is unresolved'},
        'strict_reproduction_accepted':False}
    (BASE/args.output).write_text(json.dumps(output,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print(json.dumps(output['counts']))


if __name__=='__main__':main()
