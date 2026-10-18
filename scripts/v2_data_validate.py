"""Read-only official/file comparison; failed evidence never qualifies data."""
import argparse,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from quantradar2.runtime import Runtime

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--start',default='2024-01-01');parser.add_argument('--end',default='2024-12-31')
    parser.add_argument('--context-output')
    parser.add_argument('--securities',help='Comma-separated explicit sample securities')
    parser.add_argument('--official',action='store_true',help='Optional SDK/context comparison; not required for offline parsing')
    parser.add_argument('--against-run',help='Compare to an existing immutable prepared attachment')
    parser.add_argument('--detail',action='store_true',help='Print full evidence instead of a summary')
    args=parser.parse_args()
    if args.official or args.context_output:
        from quantradar2.reading_validation import validate
        report=validate(Runtime.from_env(),args.start,args.end,
            symbols=args.securities.split(',') if args.securities else None,context_output=args.context_output)
    else:
        from quantradar2.offline_validation import validate
        report=validate(Runtime.from_env(),args.start,args.end,
            symbols=args.securities.split(',') if args.securities else None,against_run=args.against_run)
    if args.detail:display=report
    else:
        display={'status':report['status'],'sdk_required':report.get('sdk_required'),
                 'error':report.get('error'),'qualification':report.get('qualification'),
                 'securities':[{'security':s['security'],'status':s['status'],'records':s.get('records'),
                                'raw_mismatches':s.get('archived_comparison',{}).get('mismatch_count'),
                                'format_diagnostic':s.get('format_diagnostic')} for s in report['securities']],
                 'evidence':str(Runtime.from_env().root/'data-health'/('validation' if args.official or args.context_output else 'offline-validation')/'latest.json')}
    print(json.dumps(display,ensure_ascii=False,indent=2))
    raise SystemExit(0 if report['status']=='passed' else 2)
