"""Recount usable windows and verify every persisted split CSV independently."""
import hashlib,json
from pathlib import Path
import numpy as np
import pandas as pd
ROOT=Path(__file__).resolve().parents[1];BASE=ROOT/'var/kronos';PANEL=BASE/'panel/qualified-v1'


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    manifest=json.loads((PANEL/'manifest.json').read_text(encoding='utf-8'))
    assert manifest['membership_source_sha256']==digest(PANEL/'membership-source.bin')
    assert manifest['membership_sha256']==digest(PANEL/'membership.csv')
    assert manifest['event_file_sha256']==digest(BASE/'panel/local-events.json')
    membership=pd.read_csv(PANEL/'membership.csv');assert membership.start.max()<='2024-12-31'
    counts=[int(((membership.start<=day)&(membership.end_exclusive>day)).sum()) for day in pd.bdate_range('2014-10-17','2024-12-31').strftime('%Y-%m-%d')]
    assert set(counts)=={1000}
    result=dict(passed=True,split_stats={},membership_weekdays_checked=len(counts),every_checked_day_1000=True,source_files_hashed=0)
    for split,lower,upper in [('train','2010-01-01','2022-12-31'),('validation','2023-01-01','2024-12-31')]:
        rows=windows=stocks=invalid_count=files=0
        for item in manifest['series']:
            if split+'_path' not in item:continue
            path=PANEL/item[split+'_path'];assert digest(path)==item[split+'_sha256'];frame=pd.read_csv(path)
            assert lower<=frame.date.min()<=frame.date.max()<=upper
            assert frame.date.tolist()==sorted(set(frame.date));assert np.isfinite(frame[['open','high','low','close','volume','amount']].to_numpy()).all()
            assert (frame[['open','high','low','close']]>0).all().all() and (frame[['volume','amount']]>=0).all().all()
            allowed=membership[(membership.symbol==item['symbol'])&(membership.start<=upper)&(membership.end_exclusive>lower)]
            assert not allowed.empty
            valid=(frame.high>=frame[['open','close','low']].max(axis=1))&(frame.low<=frame[['open','close','high']].min(axis=1))&(frame.volume>0)
            # Independent run-length counter: each valid endpoint after255 contributes1.
            run=local=0
            for good in valid:
                run=run+1 if good else 0
                if run>=256:local+=1
            rows+=len(frame);windows+=local;stocks+=local>0;invalid_count+=int((~valid).sum());files+=1
        result['split_stats'][split]=dict(files=files,rows=rows,usable_stocks=int(stocks),usable_windows=windows,invalid_records=invalid_count)
        result['source_files_hashed']+=files
    config=json.loads((BASE/'finetune-v2/config.json').read_text(encoding='utf-8'))
    assert result['split_stats']['train']['usable_windows']==config['train_windows']
    assert result['split_stats']['validation']['usable_windows']==config['validation_windows']
    (PANEL/'audit.json').write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result),flush=True)


if __name__=='__main__':main()
