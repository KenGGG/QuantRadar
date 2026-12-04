"""Freeze paper2 OHLCV warmup/train/evaluation features from existing sources."""
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import hashlib
import json
import sys

import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.qmt_files import read_file
from quantradar2.hmm_timing import timing_features,FEATURE_CONVENTIONS,PUBLISHED_FEATURES
BASE=ROOT/'var/quantradar2/research/hmm-papers';OUT=BASE/'timing-inputs-v1'


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    if (OUT/'manifest.json').exists():raise SystemExit('Existing immutable timing input retained')
    OUT.mkdir(parents=True,exist_ok=True)
    source=BASE/'intake/raw/prices/000300.SH.DAT'
    domestic=pd.DataFrame(read_file(source)).set_index('date')
    domestic=domestic.loc['2004-09-01':'2016-12-31',['open','high','low','close','volume']]
    sources=[{'path':str(source),'sha256':digest(source),'role':'CSI300 index features; primary BigQMT'}]
    rows=[]
    for filename in ['qdii-yahoo-spx-1997.json','qdii-yahoo-spx-2007.json']:
        path=ROOT/'var'/filename
        d=json.loads(path.read_text(encoding='utf-8'))['chart']['result'][0]
        if d['meta']['symbol']!='^GSPC' or d['meta'].get('dataGranularity')!='1d':raise ValueError('Wrong Yahoo source identity')
        sources.append({'path':str(path),'sha256':digest(path),'role':'S&P500 existing alternative daily source after QMT probe'})
        quote=d['indicators']['quote'][0]
        for i,timestamp in enumerate(d['timestamp']):
            day=datetime.fromtimestamp(timestamp,ZoneInfo('America/New_York')).date().isoformat()
            if '1999-09-01'<=day<='2016-12-31':
                rows.append({'date':day,**{key:quote[key][i] for key in ['open','high','low','close','volume']}})
    foreign=pd.DataFrame(rows)
    if any(len(g.drop_duplicates())>1 for _,g in foreign[foreign.duplicated('date',keep=False)].groupby('date')):
        raise ValueError('Conflicting overlapping foreign quotes')
    foreign=foreign.drop_duplicates('date').set_index('date').sort_index()
    coverage=[]
    for market,bars,start,split in [('CSI300',domestic,'2005-01-01','2013-12-31'),
                                   ('SP500',foreign,'2000-01-01','2006-12-31')]:
        features=timing_features(bars)
        combined=bars.join(features)
        combined.to_csv(OUT/(market+'.csv'),index_label='date',float_format='%.17g',lineterminator='\n')
        training=combined.loc[(combined.index>=start)&(combined.index<=split)]
        testing=combined.loc[(combined.index>split)&(combined.index<='2016-12-31')]
        missing={f:int(training[f].isna().sum()) for f in FEATURE_CONVENTIONS}
        evaluation_missing={f:int(testing[f].isna().sum()) for f in FEATURE_CONVENTIONS}
        coverage.append({'market':market,'train_start':training.index[0],'train_end':training.index[-1],
            'evaluation_start':testing.index[0],'evaluation_end':testing.index[-1],
            'training_days':len(training),'evaluation_days':len(testing),
            'training_missing_feature_rows':missing,'evaluation_missing_feature_rows':evaluation_missing,
            'training_zero_volume_days':int((training.volume<=0).sum()),
            'evaluation_zero_volume_days':int((testing.volume<=0).sum()),
            'original_full_calendar_qualified':market=='CSI300',
            'foreign_calendar_note':None if market=='CSI300' else 'Yahoo observed US sessions; independent historical exchange calendar not yet compared'})
    manifest={'sources':sources,'coverage':coverage,'features':FEATURE_CONVENTIONS,
        'published_six':PUBLISHED_FEATURES,
        'train_only_scaling':'mean/population standard deviation fitted on training rows only; no evaluation fit',
        'files':{p.name:digest(p) for p in OUT.glob('*.csv')},
        'code':{str(p.relative_to(ROOT)):digest(p) for p in [Path(__file__),ROOT/'backend/quantradar2/hmm_timing.py']},
        'author_conventions_unresolved':['indicator periods/formulas exceptATR14 andefficiency20',
            'emission covariance/initialization and EM criteria','next-day Viterbi mapping',
            'equation10 quantifier and dynamic pool monitoring origin','annualization/Sharpe and feature-score frequency scaling'],
        'strict_reproduction_accepted':False}
    (OUT/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print(json.dumps(coverage),flush=True)


if __name__=='__main__':main()
