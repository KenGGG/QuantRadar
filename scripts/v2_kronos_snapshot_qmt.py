"""Freeze BigQMT membership/actions; optionally read missing historical DATs."""
import argparse,json,subprocess,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.kronos_panel import read_historical_membership
from quantradar2.kronos_research import digest
from quantradar2.qmt_files import executable,PARSER_REVISION


def metadata(files):return {p.name:(p.stat().st_size,p.stat().st_mtime_ns) for p in files}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qmt-root',type=Path,default=Path('D:/国信iQuant策略交易平台'))
    parser.add_argument('--recover-histories',action='store_true')
    args=parser.parse_args();base=ROOT/'var/kronos';panel=base/'panel';panel.mkdir(parents=True,exist_ok=True)
    source=args.qmt_root/'bin.x64/dataapi_file/上证行情/财务数据/成分历史/000852.txt.0'
    members,_=read_historical_membership(source);symbols=sorted(set(members[members.start<='2024-12-31'].symbol))
    events=panel/'local-events.json'
    if events.exists():
        value=json.loads(events.read_text(encoding='utf-8'))
        if not set(symbols)<=set(r['symbol'] for r in value['rows']):raise ValueError('Existing snapshot omits symbols')
        print('Existing immutable event snapshot retained',len(value['rows']),flush=True)
    else:
        folder=args.qmt_root/'datadir/DividData'
        files=[p for p in folder.iterdir() if p.is_file() and p.name not in ['LOCK','LOG','LOG.old']]
        before=metadata(files);copy=base/'dividend-snapshots'/('snapshot-'+str(time.time_ns()));copy.mkdir(parents=True)
        hashes={}
        for path in files:
            target=copy/path.name;target.write_bytes(path.read_bytes());hashes[path.name]=digest(target)
        after=[p for p in folder.iterdir() if p.is_file() and p.name not in ['LOCK','LOG','LOG.old']]
        if before!=metadata(after) or any(digest(p)!=hashes[p.name] for p in after):raise ValueError('Dividend source changed while copying')
        manifest=dict(source=str(folder),source_untouched=True,files=hashes,snapshot=str(copy.relative_to(base)))
        (copy/'source-manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
        request=dict(operation='dividend_snapshot',path=str(copy),symbols=sorted(set(symbols)|{'600519.SH','000001.SZ','002605.SZ'}))
        response=subprocess.run([str(executable())],input=json.dumps(request).encode('utf-8'),capture_output=True,timeout=180)
        value=json.loads(response.stdout)
        if response.returncode or value.get('error') or value.get('qmt_parser_revision')!=PARSER_REVISION:raise ValueError('Dividend query failed')
        events.write_text(json.dumps(value,ensure_ascii=False),encoding='utf-8')
        (base/'dividend-snapshots/manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    if args.recover_histories:
        missing=[s for s in symbols if not (args.qmt_root/'datadir'/s.split('.')[1]/'86400'/(s.split('.')[0]+'.DAT')).is_file()]
        if not missing:print('All historical DAT paths exist; no gateway queries needed',flush=True);return
        from quantradar2.data_health import connect
        from quantradar2.runtime import Runtime
        provider=connect(Runtime.from_env());rows=[]
        try:
            for symbol in missing:
                try:
                    frame=provider.get_price(symbol.replace('.SH','.XSHG').replace('.SZ','.XSHE'),start_date='2010-01-01',end_date='2024-12-31',frequency='daily',fields=['open','high','low','close','volume','money'],fq='none',skip_paused=True)
                    rows.append(dict(symbol=symbol,rows=len(frame),status='queried'))
                except Exception as error:rows.append(dict(symbol=symbol,status='failed',error=str(error)))
                (panel/'history-recovery-replay.json').write_text(json.dumps(rows,indent=2,ensure_ascii=False),encoding='utf-8')
                print('History read',len(rows),'/',len(missing),symbol,rows[-1]['status'],flush=True)
        finally:provider._connection.close()


if __name__=='__main__':main()
