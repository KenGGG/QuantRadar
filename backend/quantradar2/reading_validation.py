"""Compare official local reads with raw file records without updating QMT."""
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid
import math
from .data_health import DEFAULT_ROOT, DEFAULT_SYMBOLS, normalize, daily_records
from .runtime import ROOT

FIELDS=['open','high','low','close','volume','amount']


def compare(raw,official):
    """Strict date/field comparison; do not silently intersect away missing rows."""
    left={r['date']:r for r in raw};right={r['date']:r for r in official}
    mismatches=[]
    for day in sorted(set(left)|set(right)):
        if day not in left or day not in right:
            mismatches.append({'date':day,'field':'row','reason':'record only present in one source'});continue
        for field in FIELDS:
            a,b=left[day].get(field),right[day].get(field)
            if a is None or b is None or not math.isfinite(float(b)) or not math.isclose(float(a),float(b),rel_tol=0,abs_tol=1e-6):
                mismatches.append({'date':day,'field':field,'raw':a,'official':b})
    return {'status':'passed' if left and not mismatches else 'failed' if mismatches else 'unverified',
            'raw_rows':len(left),'official_rows':len(right),'mismatch_count':len(mismatches),'mismatches':mismatches[:50]}


def tables_to_rows(values,symbol):
    from datetime import datetime
    from .data_health import CHINA
    rows={}
    for field,table in values.items():
        if symbol not in table['index']:continue
        position=table['index'].index(symbol)
        for label,value in zip(table['columns'],table['data'][position]):
            # Official old xtquant uses either YYYYMMDD strings or epoch milliseconds.
            text=str(label)
            if len(text)==8 and text.isdigit():day=text[:4]+'-'+text[4:6]+'-'+text[6:]
            elif isinstance(label,(int,float)):day=datetime.fromtimestamp(label/1000,CHINA).date().isoformat()
            else:day=text[:10]
            rows.setdefault(day,{'date':day})[field]=value
    return [row for row in rows.values() if row.get('close') is not None]


def validate(runtime,start='2024-01-01',end='2024-12-31',symbols=None,context_output=None):
    symbols=symbols or DEFAULT_SYMBOLS
    root=Path(os.environ.get('QUANTRADAR2_QMT_ROOT',str(DEFAULT_ROOT)))
    directory=runtime.root/'data-health'/'validation';directory.mkdir(parents=True,exist_ok=True)
    identity=uuid.uuid4().hex
    request_path=directory/(identity+'-request.json');output=directory/(identity+'-official.json')
    official_site=os.environ.get('QUANTRADAR2_XTQUANT_SITE')
    request_path.write_text(json.dumps({'qmt_root':str(root),'securities':[normalize(s) for s in symbols],
                                      **({'official_site':official_site} if official_site else {}),
                                      'start':start,'end':end}),encoding='utf-8')
    (directory/'context-request.json').write_bytes(request_path.read_bytes())
    executable=Path(os.environ.get('QUANTRADAR2_QMT_PYTHON',str(root/'bin.x64'/'pythonw.exe')))
    try:
        env=dict(os.environ);env.pop('PYTHONPATH',None);env.pop('PYTHONHOME',None)
        completed=subprocess.run([str(executable),'-I','-S','-B',str(ROOT/'scripts'/'v2_qmt_local_probe.py'),str(request_path),str(output)],
            cwd=root/'bin.x64',env=env,timeout=120,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),capture_output=True)
        if not output.exists():raise ValueError('Official local reader produced no output (exit '+str(completed.returncode)+')')
        official=json.loads(output.read_text(encoding='utf-8'))
        if completed.returncode and official.get('status')!='observed':
            official['error']='Official native module failed in standalone process (exit '+str(completed.returncode)+'); use the QMT context exporter'
    except (OSError,ValueError,subprocess.TimeoutExpired) as error:official={'status':'unverified','error':str(error)}
    if context_output:
        official=json.loads(Path(context_output).read_text(encoding='utf-8'))
        if official.get('fill_data') is not False:raise ValueError('Official evidence must explicitly disable filling')
        evidence=official.get('request',{})
        if evidence.get('start')!=start or evidence.get('end')!=end or evidence.get('securities')!=[normalize(s) for s in symbols]:
            raise ValueError('Official context evidence does not match this scoped request')
    report={'checked_at':__import__('datetime').datetime.now().isoformat(),'start':start,'end':end,'fill_data':False,
            'official_status':official['status'],'error':official.get('error'),'securities':[],
            'event_coverage':{'normal':'unverified','ex_dividend':'unverified','suspension':'unverified'},
            'adjustment':'Existing ResearchQmtProvider unchanged; front values observed, event semantics require verified samples',
            'primary_reader':'official API; directory parser remains inspection only'}
    if official['status']=='observed':
        for symbol in symbols:
            code,market=normalize(symbol).split('.')
            try:
                raw=[r for r in daily_records(root/'datadir'/market/'86400'/(code+'.DAT')) if start<=r['date']<=end]
                rows=tables_to_rows(official['values']['none'],normalize(symbol))
                item=dict(security=symbol,**compare(raw,rows))
                item['front_rows']=len(tables_to_rows(official['values']['front'],normalize(symbol)))
                report['securities'].append(item)
            except (OSError,ValueError) as error:report['securities'].append({'security':symbol,'status':'unverified','error':str(error)})
    report['status']='passed' if report['securities'] and all(s['status']=='passed' for s in report['securities']) else 'unverified'
    (directory/'latest.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    return report
