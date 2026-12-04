"""Freeze state/pool timelines from already-audited forecasts, without refitting."""
from pathlib import Path
import sys,json,hashlib
import pandas as pd
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.hmm_timing import virtual_state_wealth,state_pool_signals
BASE=ROOT/'var/quantradar2/research/hmm-papers'

def main():
    output=BASE/'STATE_DIAGNOSTICS_BR.json'
    if output.exists():raise SystemExit('Existing state diagnostics retained')
    rows=[];sources={}
    for market,n,start,split in [('CSI300',9,'2005-01-01','2013-12-31'),('SP500',4,'2000-01-01','2006-12-31')]:
        source=BASE/f'timing-models-v3/{market}-published_six-{n}/states.csv';frame=pd.read_csv(BASE/f'timing-inputs-v1/{market}.csv',index_col='date').loc[start:]
        states=pd.read_csv(source);assert states.date.tolist()==frame.index.tolist()
        ntrain=int((frame.index<=split).sum());nav,low,high=virtual_state_wealth(frame.open,frame.close,states.forecast,n)
        signals,pools=state_pool_signals(states.forecast,nav,low,high,ntrain-1,mode='dynamic')
        points=[{'date':d,'state':int(states.forecast.iloc[i]),'pool_size':int(pools[i].sum()),'signal':int(signals[i]),'index_close':float(frame.close.iloc[i])} for i,d in enumerate(frame.index) if i>=ntrain]
        rows.append({'market':market,'states':n,'points':points,'mode':'causal dynamic; decision at close, execute next open'})
        sources[str(source.relative_to(ROOT))]=hashlib.sha256(source.read_bytes()).hexdigest()
    output.write_text(json.dumps({'series':rows,'sources':sources,'code_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()},indent=2)+'\n')
    print(json.dumps({'series':len(rows),'points':sum(len(r['points']) for r in rows)}))

if __name__=='__main__':main()
