"""Attach incomplete-industry diagnostics without treating them as paper matches."""
from pathlib import Path
import argparse,sys,json
import pandas as pd
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.hmm_accounts import account_metrics
BASE=ROOT/'var/quantradar2/research/hmm-papers'

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--june-2007-proxy',action='store_true')
    parser.add_argument('--accounts')
    parser.add_argument('--comparison',default='PAPER1_COMPARISON_V2.json')
    parser.add_argument('--output')
    args=parser.parse_args()
    proxy=args.june_2007_proxy
    accounts_name=args.accounts or ('industry-accounts-june2007-v1' if proxy else 'industry-accounts-v1')
    filename=args.output or ('PAPER1_COMPARISON_JUNE2007_PROXY.json' if proxy else 'PAPER1_COMPARISON_WITH_INDUSTRY.json')
    if any(name=='..' or Path(name).name!=name for name in (accounts_name,args.comparison,filename)):
        parser.error('Use study-local names for accounts, comparison and output')
    if args.output and (BASE/filename).exists():
        raise SystemExit('Existing comparison retained')
    directory=BASE/accounts_name
    result=json.loads((BASE/args.comparison).read_text(encoding='utf-8'))
    accounts=json.loads((directory/'result.json').read_text())['accounts'];stats={};yearly={}
    for account in accounts:
        name=account['id'];ledger=pd.read_csv(directory/name/'daily.csv');nav=ledger.set_index('date').nav
        days=pd.read_csv(directory/name/'targets.csv').date.unique().tolist()
        intervals=[(d,days[i+1] if i+1<len(days) else nav.index[-1]) for i,d in enumerate(days)]
        def wins(year=None):
            values=[nav.loc[b]/nav.loc[a]-1 for a,b in intervals if a<b and (year is None or a.startswith(year))]
            return 100*sum(v>0 for v in values)/len(values) if values else None
        m=dict(account['metrics']);m['win_pct']=wins();m['turnover_pct']=float(ledger.set_index('date').loc[days].turnover_one_way_sum.iloc[1:].mean()*50);stats[name]=m
        for year in map(str,range(2007,2019)):
            mask=ledger.date.str.startswith(year);part=ledger.loc[mask].copy();i=np.flatnonzero(mask)[0]
            part['nav']/=float(ledger.nav.iloc[i-1]) if i else 1
            y=account_metrics(part)
            if '2008'<=year<='2017':
                y['annual_pct']=y['return_pct']
            y['win_pct']=wins(year);yearly[name,year]=y
    for row in result['targets']:
        table,label,key=row['table'],row['row'],row['metric']
        if not (table in ['table5','table6'] or table=='table7' and label=='industry_neutral'):continue
        if table=='table5' and label=='中证500':
            base=next(r for r in result['targets'] if r['table']=='table3' and r['row']==label and r['metric']==key)
            for field in ['local_value','difference_display_units','numerical_match','status','reason']:row[field]=base[field]
            continue
        values={}
        for basis in ['float','total']:
            suffix='june2007_proxy' if proxy else 'unknown_cash'
            name=f'industry_{basis}_{suffix}'+('' if table=='table5' and label=='多头' else '_hedge')
            values[basis]=(yearly[name,label] if table=='table6' else stats[name]).get(key)
        row['diagnostic_local_value']=values['float'];row['diagnostic_total_cap_value']=values['total']
        row['diagnostic_difference']=values['float']-row['displayed_value'] if values['float'] is not None else None
        row['status']='diagnostic_not_comparable';row['numerical_match']=None
        row['reason']=('June month-end proxy assigns the July 2 archive classification to 97 missing member-sessions. Historical taxonomy/vintage and cap convention remain unresolved.'
                       if proxy else 'Official history leaves97 member-sessions unclassified; unknown and empty eligible-industry budgets remain cash. Historical taxonomy/vintage and cap convention differ or are undisclosed. These are full-date diagnostic values, not completed original industry reproduction.')
    result['counts']={s:sum(r['status']==s for r in result['targets']) for s in ['unavailable','diagnostic_not_comparable','matched_display_precision','different']}
    result['industry_diagnostic_metrics']=stats
    (BASE/filename).write_text(json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf-8')
    print(json.dumps(result['counts']))

if __name__=='__main__':main()
