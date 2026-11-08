"""Two-symbol frozen QMT ETF execution snapshot; isolated action DB only."""
from pathlib import Path
import sys,json,hashlib,subprocess
import pandas as pd
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.qmt_files import read_file,executable
BASE=ROOT/'var/quantradar2/research/hmm-papers';OUT=BASE/'timing-native-prepared-v2'

def main():
    if (OUT/'manifest.json').exists():raise SystemExit('Existing ETF snapshot retained')
    OUT.mkdir(exist_ok=True);(OUT/'market').mkdir(exist_ok=True)
    calendar=pd.read_csv(BASE/'intake/000300.SH.csv').date.tolist()
    days=[d for d in calendar if '2013-09-01'<=d<='2017-02-01'];metadata={};sources={}
    for symbol in ['000300.SH','510300.SH']:
        source=BASE/f'intake/raw/prices/{symbol}.DAT';sources[str(source)]=hashlib.sha256(source.read_bytes()).hexdigest()
        frame=pd.DataFrame(read_file(source)).set_index('date');first=frame.index[0]
        frame['money']=frame.amount*100
        if symbol=='510300.SH':frame['volume']*=100
        frame['paused']=(frame.volume<=0)|(frame.close<=0);frame=frame.reindex(days)
        frame['paused']=frame.paused.astype('boolean').fillna(True);frame['close']=frame.close.where(frame.close>0).ffill()
        for field in ['open','high','low']:frame[field]=frame[field].where(frame[field]>0).fillna(frame.close)
        frame['volume']=frame.volume.fillna(0);frame['money']=frame.money.fillna(0);frame['pre_close']=frame.close.shift()
        security=symbol.replace('.SH','.XSHG');np.savez_compressed(OUT/f'market/{security}.npz',values=frame[['open','high','low','close','volume','money','paused','pre_close']].to_numpy(dtype=float))
        metadata[security]={'first':first,'kind':'fund' if symbol.startswith('510') else 'index'}
    snapshot=json.loads((BASE/'intake/dividend-snapshot.json').read_text(encoding='utf-8'))
    request={'operation':'dividend_snapshot','path':snapshot['copy'],'symbols':['510300.SH']}
    process=subprocess.run([str(executable())],input=json.dumps(request).encode(),capture_output=True,timeout=60,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    actions=json.loads(process.stdout)
    if process.returncode or actions.get('error') or not actions.get('rows'):raise ValueError('Frozen ETF action extraction failed')
    (OUT/'corporate-actions.json').write_text(json.dumps(actions,indent=2)+'\n',encoding='utf-8')
    st_source=BASE/'intake/raw/st-transitions.csv'
    (OUT/'st-transitions.csv').write_bytes(st_source.read_bytes())
    sources[str(st_source)]=hashlib.sha256(st_source.read_bytes()).hexdigest()
    data={'kind':'hmm-timing-native','symbols':list(metadata),'metadata':metadata,'calendar':days,
      'limitations':['Frozen daily-open approximation; not auction/minute quotes.','Model uses CSI300, execution uses actual510300 raw shares; tracking difference retained.',
        'QMT archived corporate-action version; theoretical exchange limit estimates, not historical official price-limit files.']}
    (OUT/'dataset.json').write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')
    manifest={'files':{str(p.relative_to(OUT)).replace('\\','/'):hashlib.sha256(p.read_bytes()).hexdigest() for p in OUT.rglob('*') if p.is_file()},
      'sources':sources,'action_snapshot_manifest_sha256':hashlib.sha256((BASE/'intake/dividend-snapshot.json').read_bytes()).hexdigest(),
      'code_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'network_fallback':False}
    (OUT/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'days':len(days),'actions':sum(len(r['events']) for r in actions['rows'])}))

if __name__=='__main__':main()
