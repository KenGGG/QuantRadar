"""Python 3.12 client for the pinned qmt-parser executable, file reads only."""
from datetime import datetime,timezone,timedelta
import json
import os
from pathlib import Path
import subprocess
import sys
from .runtime import ROOT

PARSER_REVISION='0862d09de5bcf6fc489b5d1db75d774139cff06e'
CHINA=timezone(timedelta(hours=8))


def executable():
    path=Path(os.environ.get('QUANTRADAR2_QMT_READER',str(ROOT/'var'/'bin'/'qmt-reader.exe')))
    if not path.is_file():raise ValueError('qmt-parser reader is not built; run .venv-v2/Scripts/python.exe scripts/v2_build_qmt_reader.py')
    return path


def read_file(path,operation='daily'):
    if operation not in {'daily','minute','finance'}:raise ValueError('Unsupported file-only parser operation')
    path=Path(path).resolve(strict=True)
    before=path.stat()
    try:
        result=subprocess.run([str(executable())],input=json.dumps({'operation':operation,'path':str(path)}).encode('utf-8'),
            capture_output=True,timeout=60,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    except subprocess.TimeoutExpired as error:raise ValueError('qmt-parser timed out; no data qualified') from error
    try:payload=json.loads(result.stdout)
    except (ValueError,UnicodeDecodeError) as error:raise ValueError('qmt-parser returned invalid JSON') from error
    if result.returncode or payload.get('error'):raise ValueError('qmt-parser: '+str(payload.get('error','process failed')))
    if payload.get('qmt_parser_revision')!=PARSER_REVISION:raise ValueError('Unqualified qmt-parser revision')
    after=path.stat()
    if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):
        raise ValueError('QMT source changed during read; retry after update')
    rows=payload['rows']
    if operation in {'daily','minute'}:
        for row in rows:
            stamp=datetime.fromtimestamp(row['timestamp_ms']/1000,CHINA)
            if not '1990-01-01'<=stamp.date().isoformat()<=datetime.now(CHINA).date().isoformat():
                raise ValueError('Invalid qmt-parser timestamp')
            row['date']=stamp.date().isoformat()
            row['time']=stamp.isoformat()
        keys=[r['date'] if operation=='daily' else r['timestamp_ms'] for r in rows]
        if len(set(keys))!=len(keys) or keys!=sorted(keys):raise ValueError('Duplicate or unordered market records')
    return rows


class StreamReader:
    """Same pinned Rust parser in a persistent, file-only child process."""
    def __enter__(self):
        self.child = subprocess.Popen([str(executable()), '--stream'], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        return self

    def read(self, path, operation='daily'):
        if operation not in {'daily', 'minute', 'finance'}:
            raise ValueError('Unsupported parser operation')
        path = Path(path).resolve(strict=True)
        before = path.stat()
        self.child.stdin.write((json.dumps({'operation': operation, 'path': str(path)})+'\n').encode())
        self.child.stdin.flush()
        payload = json.loads(self.child.stdout.readline())
        if payload.get('error') or payload.get('qmt_parser_revision') != PARSER_REVISION:
            raise ValueError('qmt-parser: '+str(payload.get('error', 'revision mismatch')))
        after = path.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise ValueError('QMT source changed during read')
        return payload['rows']

    def __exit__(self, *args):
        self.child.stdin.close()
        try:
            self.child.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.child.terminate(); self.child.wait(timeout=5)
        self.child.stdout.close(); self.child.stderr.close()


def provenance():
    return {'parser':'sunnysab/qmt-parser','revision':PARSER_REVISION,'reader':str(executable()),
            'read_only':True,'sdk_required':False,'python_environment':str(ROOT/'.venv-v2'),
            'python_executable':sys.executable,
            'units':{'volume':'upstream raw convention; not assumed to be shares',
                     'amount':'upstream scaled convention; not assumed to be yuan'},
            'adjustment':'none; file_pre_close preserved, no derived suspension flag'}
