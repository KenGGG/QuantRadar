"""Independent XNYS session-rule comparison of frozen existing S&P500 prices."""
from pathlib import Path
import sys,json,hashlib
ROOT=Path(__file__).resolve().parents[1];BASE=ROOT/'var/quantradar2/research/hmm-papers'
sys.path.insert(0,str(BASE/'calendar-reader'))
import exchange_calendars as xcals
import pandas as pd

def main():
    calendar=xcals.get_calendar('XNYS',start='2000-01-01',end='2016-12-31')
    expected=calendar.sessions.strftime('%Y-%m-%d').tolist()
    source=BASE/'timing-inputs-v1/SP500.csv';observed=pd.read_csv(source).date.tolist()
    observed=[d for d in observed if '2000-01-01'<=d<='2016-12-31']
    missing=sorted(set(expected)-set(observed));extra=sorted(set(observed)-set(expected))
    package=Path(xcals.__file__).parent
    output={'passed':not missing and not extra,'expected_sessions':len(expected),'observed_sessions':len(observed),
      'missing_sessions':missing,'unexpected_sessions':extra,'calendar':'XNYS','calendar_package_version':xcals.__version__,
      'source_price_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),
      'calendar_source_files':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in [package/'exchange_calendar_xnys.py',package/'us_holidays.py',package/'exchange_calendar.py']},
      'source_urls':['https://github.com/gerrymanoim/exchange_calendars','https://pypi.org/project/exchange_calendars/4.13.2/'],
      'qualification':'Independent open-source historical XNYS rules including ad-hoc closures, not exchange-certified vendor price validation; frozen price vendor remains Yahoo, not QMT.',
      'code_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    (BASE/'US_CALENDAR_AUDIT.json').write_text(json.dumps(output,indent=2)+'\n')
    (BASE/'XNYS-2000-2016.json').write_text(json.dumps(expected,indent=2)+'\n')
    print(json.dumps(output))

if __name__=='__main__':main()
