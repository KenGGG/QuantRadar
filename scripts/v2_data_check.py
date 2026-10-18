"""Scheduled/manual scoped QMT inspection. Never downloads or changes QMT."""
import argparse,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from quantradar2.data_health import check,DEFAULT_SYMBOLS,save_report
from quantradar2.runtime import Runtime


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--securities',default=','.join(DEFAULT_SYMBOLS))
    parser.add_argument('--start');parser.add_argument('--end')
    parser.add_argument('--scheduled',action='store_true')
    args=parser.parse_args();runtime=Runtime.from_env()
    report=check(runtime,args.securities.split(','),args.start,args.end,'scheduled sample' if args.scheduled else 'explicit')
    if args.scheduled and report['expected_trade_date']:
        from datetime import datetime
        from quantradar2.data_health import CHINA
        report['schedule']={'trading_day':report['expected_trade_date']==datetime.now(CHINA).date().isoformat(),
                            'downloads_data':False,'missed_run_recovery':'Windows StartWhenAvailable; actual checked_at retained'}
        save_report(runtime,report)
    path=runtime.root/'data-health'/'latest.json'
    print(json.dumps({'report':str(path),'expected_trade_date':report['expected_trade_date'],
                      'daily_price':report['daily_price'],'calendar_error':report['calendar_error']},ensure_ascii=False))
    return 2 if report['calendar_error'] else 0

if __name__=='__main__':raise SystemExit(main())
