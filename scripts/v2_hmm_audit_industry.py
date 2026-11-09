"""Independent scalar industry-budget/selection reconstruction, including gaps."""
from pathlib import Path
import argparse,json,math
import numpy as np
import pandas as pd
ROOT=Path(__file__).resolve().parents[1];BASE=ROOT/'var/quantradar2/research/hmm-papers'

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--june-2007-proxy',action='store_true')
    parser.add_argument('--raw-industry-rank',action='store_true')
    parser.add_argument('--models',default='stock-model-v2')
    parser.add_argument('--output')
    args=parser.parse_args()
    proxy=args.june_2007_proxy
    if args.raw_industry_rank and not proxy:
        parser.error('--raw-industry-rank requires --june-2007-proxy')
    panel=BASE/'stock-panel-v2'
    output=args.output or ('industry-accounts-june2007-raw-v1' if args.raw_industry_rank else
                           'industry-accounts-june2007-v1' if proxy else 'industry-accounts-v1')
    if any(name=='..' or Path(name).name!=name for name in (args.models,output)):
        parser.error('Use study subdirectory names for models and output')
    out=BASE/output
    dates=json.loads((panel/'dates.json').read_text());symbols=json.loads((panel/'symbols.json').read_text())
    member=np.load(panel/'member.npy');groups=np.load(BASE/'industry-inputs-v1/industry.npy')
    records=json.loads((out/'allocation-audit.json').read_text());checked=0;unknown_dates=[];maximum=0.
    for basis in ['float','total']:
      caps=np.load(BASE/f'industry-capital-v1/{basis}_cap.npy',mmap_mode='r');held=set()
      suffix='june2007_proxy' if proxy else 'unknown_cash'
      targets=pd.read_csv(out/f'industry_{basis}_{suffix}/targets.csv')
      for record in [r for r in records if r['basis']==basis]:
        day=record['date'];t=dates.index(day)
        factors=pd.read_csv(BASE/args.models/'factors'/f'{day}.csv').set_index('symbol')
        # Reconstruct base score from audited deciles, without production selector.
        if args.raw_industry_rank:
            ranked=sorted(factors.index,key=lambda s:(-float(factors.loc[s,'factor']),s))
        else:
            ranked=sorted(factors.index,key=lambda s:(-(11-int(factors.loc[s,'decile']))*(1.15 if s in held else 1),-float(factors.loc[s,'factor']),s))
        capital={};labels={s:int(groups[t,j]) for j,s in enumerate(symbols)}
        if proxy and '2007-02-01'<=day<='2007-06-30' and member[t,symbols.index('000926.SZ')] and labels['000926.SZ']==0:
            labels['000926.SZ']=230000
        for j,s in enumerate(symbols):
            if member[t,j]:capital[labels[s]]=capital.get(labels[s],0.)+float(caps[t,j])
        total=math.fsum(capital.values());expected={};cash=0.
        for group,value in capital.items():
            budget=value/total;names=[s for s in ranked if labels[s]==group] if group else []
            count=min(len(names),max(1,math.floor(budget*(len(factors)//10)+.5))) if names else 0
            if not count:cash+=budget
            for s in names[:count]:expected[s]=budget/count
        actual=targets.loc[targets.date==day].set_index('symbol').weight.to_dict()
        assert actual.keys()==expected.keys(),(basis,day,'selection mismatch')
        error=max(abs(expected[s]-actual[s]) for s in expected);maximum=max(maximum,error)
        assert error<1e-12 and abs(record['cash_weight']-cash)<1e-12,(basis,day,'budget mismatch')
        assert abs(math.fsum(actual.values())+cash-1)<1e-12
        if 0 in capital:unknown_dates.append({'basis':basis,'date':day,'unclassified_cap_weight':capital[0]/total})
        held=set(actual);checked+=1
    result={'passed':True,'decisions_checked':checked,'max_weight_error':maximum,'unknown_industry_decisions':unknown_dates,
      'qualification':('June month-end proxy scenario; original historical classification remains unresolved.'
                       if proxy else 'Explicit unknown-industry cash diagnostic only; missing classification remains unresolved.')}
    (out/'independent-allocation-audit.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'passed':True,'decisions_checked':checked,'max_weight_error':maximum,'unknown_decisions':len(unknown_dates)}))

if __name__=='__main__':main()
