"""Read QMT files using qmt-parser from the project's .venv-v2."""
import argparse,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from quantradar2.qmt_files import read_file,provenance

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('operation',choices=['daily','minute','finance'])
    parser.add_argument('path',type=Path)
    parser.add_argument('--start');parser.add_argument('--end');parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    rows=read_file(args.path,args.operation)
    if args.start or args.end:
        rows=[row for row in rows if (not args.start or (row.get('date') or row.get('report_date',''))[:10]>=args.start)
              and (not args.end or (row.get('date') or row.get('report_date',''))[:10]<=args.end)]
    report={'parser':provenance(),'operation':args.operation,'file':str(args.path.resolve()),'records':len(rows),'rows':rows,
            'qualification':'raw inspection only; adjustment, suspension and historical financial availability not inferred'}
    text=json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)
    if args.output:
        args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(text,encoding='utf-8')
        print(json.dumps({'output':str(args.output),'records':len(rows)},ensure_ascii=False))
    else:print(text)
