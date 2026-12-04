"""Unclipped historical float/total capitalization for paper1 industry budgets."""
from pathlib import Path
import hashlib
import json
import sys

import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.qmt_files import StreamReader
BASE=ROOT/'var/quantradar2/research/hmm-papers';OUT=BASE/'industry-capital-v1'


def main():
    if (OUT/'manifest.json').exists():raise SystemExit('Existing immutable capitalization panel retained')
    OUT.mkdir(parents=True,exist_ok=True)
    panel=BASE/'stock-panel-v2';native=BASE/'native-prepared-v2'
    symbols=json.loads((panel/'symbols.json').read_text(encoding='utf-8'))
    days=json.loads((panel/'dates.json').read_text(encoding='utf-8'))
    native_data=json.loads((native/'dataset.json').read_text(encoding='utf-8'))
    native_positions=pd.Index(native_data['calendar']).get_indexer(days)
    if (native_positions<0).any():raise ValueError('Native/calendar disagreement')
    alias=json.loads((BASE/'alias-intake-v1/manifest.json').read_text(encoding='utf-8'))
    aliases={r['historical']:r for r in alias['aliases']}
    float_cap=np.full((len(days),len(symbols)),np.nan);total_cap=np.full_like(float_cap,np.nan)
    member=np.load(panel/'member.npy',mmap_mode='r');missing=[];sources=[]
    with StreamReader() as reader:
        for j,symbol in enumerate(symbols):
            code=symbol[:6]
            source=BASE/'alias-intake-v1'/aliases[symbol]['capital_file'] if symbol in aliases else BASE/'intake/raw/capital'/(symbol+'.DAT')
            if not source.is_file():raise ValueError('Missing capital source '+symbol)
            target=OUT/'parser-input'/symbol/(source.name if symbol in aliases else code+'_7004.DAT')
            target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(source.read_bytes())
            digest=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
            if digest(source)!=digest(target):raise ValueError('Capital capture mismatch')
            rows=reader.read(target,'finance')
            records=sorted((max(r['report_date'][:10],r['announce_date'][:10]),r['report_date'][:10],r['data']) for r in rows)
            close=np.load(native/'market'/(symbol.replace('.SH','.XSHG').replace('.SZ','.XSHE')+'.npz'))['values'][native_positions,3]
            for field,destination in [('flow_share',float_cap),('total_share',total_cap)]:
                events={d:float(data[field]) for d,period,data in records if data[field]>0}
                series=pd.Series(events,dtype=float).sort_index()
                expanded=series.reindex(sorted(set(series.index)|set(days))).ffill().reindex(days)
                destination[:,j]=close*expanded.to_numpy()
            for name,values in [('float',float_cap),('total',total_cap)]:
                bad=member[:,j]&(np.asarray(days)>='2007-02-01')&~np.isfinite(values[:,j])
                if bad.any():missing.append({'symbol':symbol,'capitalization':name,'dates':np.asarray(days)[bad].tolist()})
            sources.append({'symbol':symbol,'source':str(source),'sha256':digest(source)})
            if (j+1)%200==0:print(json.dumps({'done':j+1,'total':len(symbols)}),flush=True)
    np.save(OUT/'float_cap.npy',float_cap,allow_pickle=False);np.save(OUT/'total_cap.npy',total_cap,allow_pickle=False)
    manifest={'symbols':len(symbols),'calendar':len(days),'missing_active_member_capitalization':missing,
        'source_files':sources,'units':'CNY; raw closing price times actual historical share count',
        'availability':'max(represented report/effective date, publication date), forward-fill only',
        'primary_weighting':'float capitalization, consistent with paper1 featurecap; full-cap alternative is a declared convention diagnostic',
        'model_features':'unclipped, unstandardized; never infer industry budgets from z-scores',
        'panel_sha256':hashlib.sha256((panel/'manifest.json').read_bytes()).hexdigest(),
        'native_sha256':hashlib.sha256((native/'manifest.json').read_bytes()).hexdigest(),
        'files':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in OUT.glob('*.npy')},
        'code_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    (OUT/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print(json.dumps({'stage':'complete','missing_active_member_cases':len(missing)}),flush=True)


if __name__=='__main__':main()
