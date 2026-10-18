"""Compare official local reads with raw file records without updating QMT."""
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid
import math
from datetime import datetime,date
from .data_health import DEFAULT_ROOT, DEFAULT_SYMBOLS, normalize, daily_records
from .data_health import CHINA
from .runtime import ROOT

FIELDS=['open','high','low','close','volume','amount']


def reading_environment(root):
    """Reuse the user's conda qmt SDK; do not copy or alter its packages."""
    configured=os.environ.get('QUANTRADAR2_QMT_PYTHON')
    site=os.environ.get('QUANTRADAR2_XTQUANT_SITE')
    base=Path(sys.base_prefix)
    if configured:
        executable=Path(configured)
        candidate=executable.parent/'Lib'/'site-packages'
        if not site and (candidate/'xtquant').is_dir():site=str(candidate)
    elif base.name.lower()=='qmt' and (base/'Lib'/'site-packages'/'xtquant').is_dir():
        executable=base/'python.exe';site=site or str(base/'Lib'/'site-packages')
    else:executable=root/'bin.x64'/'pythonw.exe'
    return executable,site


def compare(raw,official):
    """Strict date/field comparison; do not silently intersect away missing rows."""
    left={r['date']:r for r in raw};right={r['date']:r for r in official}
    if len(left)!=len(raw) or len(right)!=len(official):
        return {'status':'failed','raw_rows':len(raw),'official_rows':len(official),
                'mismatch_count':1,'mismatches':[{'field':'date','reason':'Duplicate dates in evidence'}]}
    mismatches=[]
    for day in sorted(set(left)|set(right)):
        if day not in left or day not in right:
            mismatches.append({'date':day,'field':'row','reason':'record only present in one source'});continue
        for field in FIELDS:
            a,b=left[day].get(field),right[day].get(field)
            try:
                matched=(a is not None and b is not None and math.isfinite(float(a)) and math.isfinite(float(b))
                         and math.isclose(float(a),float(b),rel_tol=0,abs_tol=1e-6))
            except (ValueError,TypeError):matched=False
            if not matched:
                mismatches.append({'date':day,'field':field,
                    'raw':str(a) if isinstance(a,float) and not math.isfinite(a) else a,
                    'official':str(b) if isinstance(b,float) and not math.isfinite(b) else b})
    return {'status':'passed' if left and not mismatches else 'failed' if mismatches else 'unverified',
            'raw_rows':len(left),'official_rows':len(right),'mismatch_count':len(mismatches),'mismatches':mismatches[:50]}


def overall_status(report):
    """A raw-price match is one check, never proof of the complete G2 goal."""
    rows=report['securities']
    if any(s['status']=='failed' for s in rows):return 'failed'
    if not rows or any(s['status']!='passed' for s in rows):return 'unverified'
    return 'passed' if all(s=='passed' for s in report['event_coverage'].values()) and report.get('adjustment_status')=='passed' else 'limited'


def tables_to_rows(values,symbol):
    from datetime import datetime
    from .data_health import CHINA
    rows={}
    for field,table in values.items():
        if len(set(table['columns']))!=len(table['columns']):raise ValueError('Duplicate official table dates')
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
    executable,official_site=reading_environment(root)
    if date.fromisoformat(start)>date.fromisoformat(end):raise ValueError('End precedes start')
    if not symbols or len(symbols)>100:raise ValueError('Specify 1 to 100 securities')
    request_value={'qmt_root':str(root),'securities':[normalize(s) for s in symbols],
                                      **({'official_site':official_site} if official_site else {}),
                                      'start':start,'end':end}
    request_path.write_text(json.dumps(request_value),encoding='utf-8')
    if not context_output:(directory/'context-request.json').write_bytes(request_path.read_bytes())
    try:
        if context_output:
            official=json.loads(Path(context_output).read_text(encoding='utf-8'))
            if official.get('fill_data') is not False:raise ValueError('Official evidence must explicitly disable filling')
            evidence=official.get('request',{})
            if any(evidence.get(k)!=request_value[k] for k in ['start','end','securities','qmt_root']):
                raise ValueError('Official context evidence does not match this scoped request')
        else:
            official=read_official(executable,root,directory,request_path,output,official_site)
    except (OSError,ValueError,subprocess.TimeoutExpired) as error:official={'status':'unverified','error':str(error)}
    report={'checked_at':datetime.now(CHINA).isoformat(),'start':start,'end':end,'fill_data':False,
            'official_status':official['status'],'error':official.get('error'),'securities':[],
            'reader_environment':{'python':str(executable),'sdk_site':official_site},
            'event_coverage':{'normal':'unverified','ex_dividend':'unverified','suspension':'unverified'},
            'adjustment_status':'unverified',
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
            except (OSError,ValueError,KeyError,TypeError) as error:report['securities'].append({'security':symbol,'status':'unverified','error':str(error)})
    report['raw_status']='passed' if report['securities'] and all(s['status']=='passed' for s in report['securities']) else 'failed' if any(s['status']=='failed' for s in report['securities']) else 'unverified'
    report['status']=overall_status(report)
    (directory/'latest.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    return report


def read_official(executable,root,directory,request_path,output,official_site=None):
    env=dict(os.environ);env.pop('PYTHONPATH',None);env.pop('PYTHONHOME',None)
    completed=subprocess.run([str(executable),'-I','-S','-B',str(ROOT/'scripts'/'v2_qmt_local_probe.py'),str(request_path),str(output)],
        cwd=directory if official_site else root/'bin.x64',env=env,timeout=120,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),capture_output=True)
    if not output.exists():raise ValueError('Official local reader produced no output (exit '+str(completed.returncode)+')')
    official=json.loads(output.read_text(encoding='utf-8'))
    if completed.returncode and official.get('status')!='observed':
        official['error']='Official native module failed in standalone process (exit '+str(completed.returncode)+'); use the QMT context exporter'
    return official
