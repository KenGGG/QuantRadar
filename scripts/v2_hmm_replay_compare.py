"""Compare numeric exports; generated report timestamps are intentionally separate."""
from pathlib import Path
import argparse,json,hashlib
BASE=Path(__file__).resolve().parents[1]/'var/quantradar2/research/hmm-papers'
FILES=['daily_records.csv','daily_positions.csv','trades.csv','dividend_split_events.csv','selection_audit.json','corporate_events.json','rights.json']
def main():
    parser=argparse.ArgumentParser();parser.add_argument('--run',required=True);parser.add_argument('--timing',action='store_true');args=parser.parse_args()
    if Path(args.run).name!=args.run:raise ValueError('Study subdirectory required')
    rows=[]
    for mode in (['static','dynamic','oracle'] if args.timing else ['']):
        original=BASE/args.run/mode;replay=BASE/(args.run+'-replay')/mode
        for directory in [original,replay]:
            done=json.loads((directory/'DONE.json').read_text());assert done['network_fallback'] is False
        for name in FILES:
            a,b=original/name,replay/name
            assert a.exists()==b.exists()
            if not a.exists():continue
            first,second=a.read_bytes(),b.read_bytes();assert first==second,(mode,name)
            rows.append({'mode':mode,'file':name,'sha256':hashlib.sha256(first).hexdigest(),'byte_identical':True})
    output={'passed':True,'strict_reproduction_accepted':False,'numeric_files':rows,
        'scope':'Offline numeric repeatability only; does not establish data/method/accounting qualification.'}
    (BASE/f'REPLAY-{args.run}.json').write_text(json.dumps(output,indent=2)+'\n');print(json.dumps({'passed':True,'files':len(rows)}))
if __name__=='__main__':main()
