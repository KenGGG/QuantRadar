"""Read-only official/file comparison; failed evidence never qualifies data."""
import argparse,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from quantradar2.reading_validation import validate
from quantradar2.runtime import Runtime

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--start',default='2024-01-01');parser.add_argument('--end',default='2024-12-31')
    parser.add_argument('--context-output')
    parser.add_argument('--securities',help='Comma-separated explicit sample securities')
    args=parser.parse_args();report=validate(Runtime.from_env(),args.start,args.end,
        symbols=args.securities.split(',') if args.securities else None,context_output=args.context_output)
    print(json.dumps(report,ensure_ascii=False,indent=2))
    raise SystemExit(0 if report['status']=='passed' else 2)
