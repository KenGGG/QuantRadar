"""Full-date industry diagnostics with unknown-industry budget explicitly in cash.

This convention preserves source gaps and cannot qualify the paper's industry
result. No current industry, future backfill or shortened evaluation is used.
"""
from pathlib import Path
from decimal import Decimal,ROUND_HALF_UP
import sys,json,hashlib
import pandas as pd
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.hmm_accounts import fractional_book,account_metrics
from quantradar2.hmm_reproduction import select_decile
BASE=ROOT/'var/quantradar2/research/hmm-papers'

def main():
    out=BASE/'industry-accounts-v1'
    if (out/'result.json').exists():raise SystemExit('Existing result retained')
    out.mkdir(exist_ok=True)
    panel=BASE/'stock-panel-v2';models=BASE/'stock-model-v2'
    dates=json.loads((panel/'dates.json').read_text());symbols=json.loads((panel/'symbols.json').read_text())
    members=np.load(panel/'member.npy');industries=np.load(BASE/'industry-inputs-v1/industry.npy')
    prices=pd.DataFrame(np.load(panel/'economic_close.npy'),index=dates,columns=symbols).loc['2007-02-01':'2018-08-15'].copy()
    index=pd.read_csv(BASE/'intake/000905.SH.csv').set_index('date').close;prices['CSI500_INDEX']=index/index.iloc[0]
    result=json.loads((models/'result.json').read_text());summaries=[];audits=[]
    for basis in ['float','total']:
      cap=np.load(BASE/f'industry-capital-v1/{basis}_cap.npy',mmap_mode='r');targets={};held=[]
      for record in result['records']:
        day=record['date'];t=dates.index(day);factors=pd.read_csv(models/f'factors/{day}.csv').set_index('symbol')
        labels=pd.Series(industries[t],index=symbols);capital=pd.Series(cap[t],index=symbols)[members[t]]
        if not np.isfinite(capital).all() or (capital<=0).any():raise ValueError('Missing member capitalization')
        budgets=capital.groupby(labels.reindex(capital.index)).sum()/capital.sum()
        _,ranks=select_decile(factors.factor,held);ranked=ranks.sort_values(['selection_score','factor'],ascending=False,kind='stable')
        n=len(factors)//10;weights={};details=[]
        for group,budget in budgets.items():
          available=ranked.index[labels.reindex(ranked.index).eq(group)] if group!=0 else []
          count=min(len(available),max(1,int(Decimal(str(budget*n)).quantize(Decimal('1'),rounding=ROUND_HALF_UP)))) if len(available) else 0
          selected=list(available[:count])
          for symbol in selected:weights[symbol]=float(budget)/count
          details.append({'industry':int(group),'budget':float(budget),'available':len(available),'count':count,'selected':selected})
        target=pd.Series(weights,dtype=float);targets[day]=target;held=list(target.index)
        audits.append({'basis':basis,'date':day,'target_count_N':n,'cash_weight':1-float(target.sum()),'industries':details})
      for hedge in [False,True]:
        name=f'industry_{basis}_unknown_cash'+('_hedge' if hedge else '')
        schedule={d:pd.concat([w,pd.Series({'CSI500_INDEX':-1.})]) if hedge else w for d,w in targets.items()}
        ledger,trades=fractional_book(prices,schedule,cost=.002)
        directory=out/name;directory.mkdir(exist_ok=True)
        ledger.to_csv(directory/'daily.csv',index=False,float_format='%.17g',lineterminator='\n')
        trades.to_csv(directory/'trades.csv',index=False,float_format='%.17g',lineterminator='\n')
        pd.DataFrame([{'date':d,'symbol':s,'weight':float(w)} for d,v in schedule.items() for s,w in v.items()]).to_csv(directory/'targets.csv',index=False,float_format='%.17g',lineterminator='\n')
        summary={'id':name,'cost_each_side':.002,'metrics':account_metrics(ledger),'files':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in directory.iterdir()}}
        summaries.append(summary);print(json.dumps({'id':name,'metrics':summary['metrics']}),flush=True)
    (out/'allocation-audit.json').write_text(json.dumps(audits,indent=2)+'\n')
    (out/'result.json').write_text(json.dumps({'status':'INCOMPLETE_INDUSTRY_DIAGNOSTIC','strict_reproduction_accepted':False,'accounts':summaries,
      'missing_industry_member_sessions':97,'assumptions':['Unknown industry budget remains cash; no future labels backfilled.',
      'Industry with no eligible stock leaves its budget cash; no renormalization.',
      'Primary float cap and disclosed full-cap sensitivity; both costs0.2% each side.',
      'Theoretical same-close economic units; not native deliverable shares.'],
      'source_hashes':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in [panel/'manifest.json',models/'result.json',BASE/'industry-inputs-v1/manifest.json',BASE/'industry-capital-v1/manifest.json',Path(__file__)]}},indent=2,allow_nan=False)+'\n')

if __name__=='__main__':main()
