"""Recover two historical code archives via disclosed same-issuer code changes.

Universe and execution symbols stay historical. New codes are storage aliases
only, and only facts dated within the old-code period can enter that period.
"""
from pathlib import Path
import hashlib
import json
import subprocess
import sys

import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.qmt_files import read_file,executable,PARSER_REVISION
BASE=ROOT/'var/quantradar2/research/hmm-papers'
OUT=BASE/'alias-intake-v1'
QMT=Path('D:/国信iQuant策略交易平台/datadir')
ALIASES=[{'historical':'000022.SZ','storage':'001872.SZ','code_change':'2018-12-26',
          'primary_source':'https://static.cninfo.com.cn/finalpage/2018-12-26/1205690369.PDF'},
         {'historical':'000043.SZ','storage':'001914.SZ','code_change':'2019-12-16',
          'primary_source':'https://static.cninfo.com.cn/finalpage/2019-12-16/1207164397.PDF'}]


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def dump(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False,default=str)+'\n',encoding='utf-8')


def main():
    if (OUT/'manifest.json').exists():raise SystemExit('Existing immutable alias intake retained')
    OUT.mkdir(parents=True,exist_ok=True)
    files={};records=[]
    for item in ALIASES:
        old,new=item['historical'],item['storage'];old_code=old[:6];new_code=new[:6]
        folder=OUT/new;folder.mkdir(exist_ok=True)
        daily=QMT/'SZ/86400'/(new_code+'.DAT')
        capital=QMT/'Finance/SZ/86400'/(new_code+'_7004.DAT')
        for source in [daily,capital]:
            identity=digest(source);target=folder/source.name;target.write_bytes(source.read_bytes())
            if identity!=digest(target) or identity!=digest(source):raise ValueError('Alias source changed during capture')
            files[str(target.relative_to(OUT)).replace('\\','/')]={'source':str(source),'sha256':identity}
        current=pd.DataFrame(read_file(folder/daily.name)).set_index('date')
        previous_file=BASE/'intake/raw/stocks'/(old+'.DAT')
        if previous_file.exists():previous=pd.DataFrame(read_file(previous_file)).set_index('date')
        else:
            previous=pd.read_csv(BASE/'gateway-recovery'/(old+'.csv'),index_col='date')
            previous.index=previous.index.astype(str).str[:10]
        common=sorted(d for d in set(current.index)&set(previous.index) if d<='2018-08-15')
        if len(common)<200:raise ValueError('Insufficient overlap to qualify storage alias')
        errors={field:float((current.loc[common,field]-previous.loc[common,field]).abs().max())
                for field in ['open','high','low','close']}
        if any(errors.values()):raise ValueError('Alias price scaling or history conflict: '+old)
        shares=read_file(folder/capital.name,'finance')
        valid=[r for r in shares if r['data']['flow_share']>0 and max(r['report_date'][:10],r['announce_date'][:10])<='2018-08-15']
        if not valid:raise ValueError('No historical alias float shares')
        records.append(dict(item,overlap_days=len(common),first_overlap=common[0],last_overlap=common[-1],
            max_OHLC_error=errors,capital_rows=len(shares),historical_positive_flow_rows=len(valid),
            first_available_capital=min(max(r['report_date'][:10],r['announce_date'][:10]) for r in valid),
            price_file=str((folder/daily.name).relative_to(OUT)).replace('\\','/'),
            capital_file=str((folder/capital.name).relative_to(OUT)).replace('\\','/')))
    # Query an isolated existing H01 LevelDB capture, never the live QMT DB.
    snapshot=json.loads((BASE/'intake/dividend-snapshot.json').read_text(encoding='utf-8'))
    request={'operation':'dividend_snapshot','path':snapshot['copy'],'symbols':[r['storage'] for r in records]}
    response=subprocess.run([str(executable())],input=json.dumps(request).encode(),capture_output=True,timeout=120)
    events=json.loads(response.stdout)
    if response.returncode or events.get('error') or events.get('qmt_parser_revision')!=PARSER_REVISION:
        raise ValueError('Alias corporate-action snapshot query failed')
    dump(OUT/'storage-actions.json',events)
    bystorage={r['symbol']:r['events'] for r in events['rows']}
    mapped=[]
    for record in records:
        source_events=bystorage[record['storage']]
        historical=[e for e in source_events if e['date']<record['code_change'] and e['date']<='2018-08-15']
        if not historical:raise ValueError('Historical alias actions unavailable')
        record['historical_actions']=len(historical)
        mapped.append({'symbol':record['historical'],'events':historical,
                       'storage_symbol':record['storage'],'valid_before':record['code_change']})
    dump(OUT/'historical-actions.json',{'rows':mapped,'source':'same H01 QMT isolated dividend snapshot, storage code aliases'})
    files['storage-actions.json']={'sha256':digest(OUT/'storage-actions.json')}
    files['historical-actions.json']={'sha256':digest(OUT/'historical-actions.json')}
    manifest={'status':'STORAGE_ALIAS_QUALIFIED_FOR_STUDY_DATES','study_end':'2018-08-15','aliases':records,'files':files,
        'universe_policy':'historical symbols and membership unchanged; storage aliases never enter universe',
        'capital_policy':'use report/announcement dated history only; never backfill with current shares',
        'limitations':['original author vendor/vintage and historical industry labels remain unresolved'],
        'code_sha256':digest(Path(__file__))}
    dump(OUT/'manifest.json',manifest)
    print(json.dumps({'aliases':[(r['historical'],r['storage'],r['overlap_days'],r['historical_actions']) for r in records]}))


if __name__=='__main__':main()
