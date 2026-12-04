"""Theoretical close-time paper1 controls, distinctly labeled from native fills."""
from pathlib import Path
import json
import sys
import hashlib
import argparse

import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.hmm_accounts import fractional_book,account_metrics
BASE=ROOT/'var/quantradar2/research/hmm-papers'


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--models',default='stock-model-v1');parser.add_argument('--output',default='stock-accounts-v1');parser.add_argument('--panel',default='stock-panel-v1');args=parser.parse_args()
    if any(Path(v).name!=v for v in [args.models,args.output]):raise ValueError('Use study subdirectory names')
    models=BASE/args.models;panel=BASE/args.panel;out=BASE/args.output
    if not (models/'result.json').exists():raise ValueError('Full factor-stage result required')
    if (out/'result.json').exists():raise SystemExit('Existing account result retained')
    result=json.loads((models/'result.json').read_text(encoding='utf-8'))
    if not result['full_requested_dates'] or result['decisions']!=562:raise ValueError('Partial factor stage cannot support full-date comparison')
    out.mkdir(parents=True,exist_ok=True)
    dates=json.loads((panel/'dates.json').read_text(encoding='utf-8'))
    symbols=json.loads((panel/'symbols.json').read_text(encoding='utf-8'))
    member=np.load(panel/'member.npy',mmap_mode='r');eligible=np.load(panel/'eligible.npy',mmap_mode='r')
    frame=pd.DataFrame(np.load(panel/'economic_close.npy',mmap_mode='r'),index=dates,columns=symbols).loc['2007-02-01':'2018-08-15'].copy()
    benchmark=pd.read_csv(BASE/'intake/000905.SH.csv').set_index('date').close
    frame['CSI500_INDEX']=benchmark/benchmark.iloc[0]
    targets={name:{} for name in [*[f'decile{i}' for i in range(1,11)],'long_short','buffered_long','buffered_index_hedge',
                                   'equal_eligible_universe','CSI500_INDEX']}
    for record in result['records']:
        date=record['date'];t=dates.index(date)
        factors=pd.read_csv(models/'factors'/(date+'.csv')).set_index('symbol')
        groupweights={}
        for i in range(1,11):
            group=factors.index[factors.decile==i]
            weights=pd.Series(1/len(group),index=group)
            groupweights[i]=weights;targets[f'decile{i}'][date]=weights
        targets['long_short'][date]=pd.concat([groupweights[1],-groupweights[10]])
        buffered=factors.loc[factors.selected,'weight']
        targets['buffered_long'][date]=buffered
        targets['buffered_index_hedge'][date]=pd.concat([buffered,pd.Series({'CSI500_INDEX':-1.})])
        universe=np.flatnonzero(member[t]&eligible[t]&np.isfinite(frame.loc[date,symbols].to_numpy()))
        targets['equal_eligible_universe'][date]=pd.Series(1/len(universe),index=np.asarray(symbols)[universe])
    targets['CSI500_INDEX'][frame.index[0]]=pd.Series({'CSI500_INDEX':1.})
    summaries=[]
    for name,tgt in targets.items():
        cost=.002 if name in ['buffered_long','buffered_index_hedge'] else 0.
        ledger,trades=fractional_book(frame,tgt,cost=cost)
        directory=out/name;directory.mkdir(exist_ok=True)
        ledger.to_csv(directory/'daily.csv',index=False,float_format='%.17g',lineterminator='\n')
        trades.to_csv(directory/'trades.csv',index=False,float_format='%.17g',lineterminator='\n')
        targetrows=[{'date':day,'symbol':s,'weight':float(w)} for day,v in tgt.items() for s,w in v.items()]
        pd.DataFrame(targetrows).to_csv(directory/'targets.csv',index=False,float_format='%.17g',lineterminator='\n')
        metrics=account_metrics(ledger)
        summary={'id':name,'cost_each_side':cost,'metrics':metrics,
                 'files':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in directory.iterdir()}}
        (directory/'summary.json').write_text(json.dumps(summary,indent=2,allow_nan=False)+'\n',encoding='utf-8')
        summaries.append(summary)
        print(json.dumps({'id':name,'return_pct':metrics['return_pct'],'drawdown_pct':metrics['drawdown_pct']}),flush=True)
    output={'status':'THEORETICAL_DIAGNOSTIC_NOT_NATIVE_EXECUTION','strict_reproduction_accepted':False,
        'accounts':summaries,'factor_result_sha256':hashlib.sha256((models/'result.json').read_bytes()).hexdigest(),
        'first':'2007-02-01','last':'2018-08-15','initial_cash':100000.,
        'assumptions':['Full theoretical gross1 long and gross2/net0 long-short books; no short borrow fee or margin interest.',
            'Close signal and close rebalance on same date is a paper-style diagnostic; not an executable next-open account.',
            'Economic normalized price units include QMT theoretical ex-reference ratios, not raw deliverable shares.',
            'Index hedge uses actual QMT CSI500 index; an equal-eligible-universe control is separate because paper figures say500equal-weight.',
            'Commission0.2% on both purchases and sales for buffered books; this side convention is not disclosed by author.',
            'Old suspended holdings can be theoretically unwound at last economic valuation; native execution eligibility is unproven.'],
        'missing_branches':[{'id':'industry_neutral','status':'unavailable','reason':'Historical SW1 classification and two old-code capital/action histories unresolved.'}]}
    (out/'result.json').write_text(json.dumps(output,indent=2,allow_nan=False)+'\n',encoding='utf-8')


if __name__=='__main__':main()
