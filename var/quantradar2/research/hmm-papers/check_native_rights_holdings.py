"""Screen frozen QMT allotments against native holdings without using engine code."""
import argparse
import bisect
import hashlib
import json
from pathlib import Path
import pandas as pd

base=Path(__file__).resolve().parent
parser=argparse.ArgumentParser()
parser.add_argument('run')
args=parser.parse_args()
run=base/args.run
request=json.loads((run/'request.json').read_bytes())
done=json.loads((run/'DONE.json').read_bytes())
for name in ('request.json','daily_positions.csv','selection_audit.json','daily_records.csv'):
    assert hashlib.sha256((run/name).read_bytes()).hexdigest()==done['files'][name]
prep=base/request['prepared']
source=prep/'corporate-actions.json'
source_hash=hashlib.sha256(source.read_bytes()).hexdigest()
assert source_hash==json.loads((prep/'manifest.json').read_bytes())['files'][source.name]
actions=json.loads(source.read_bytes())
daily=pd.read_csv(run/'daily_records.csv')
daily.index=daily.date.str[:10]
dates=list(daily.index)
position=pd.read_csv(run/'daily_positions.csv')
shares={(r.date[:10],r.code):int(r.amount) for r in position.itertuples()}
selection={r['execution_date']:set(r['holdings_before']) for r in json.loads((run/'selection_audit.json').read_bytes())}
configured={
    ('000589.XSHE','2011-01-19'):('2011-01-10','2011-01-11','2011-01-31',30,686),
    ('600755.XSHG','2014-07-07'):('2014-06-26','2014-06-27','2014-07-16',28,419),
    ('600059.XSHG','2014-06-12'):('2014-06-03','2014-06-04','2014-06-23',30,640),
}
events=[]
for asset in actions['rows']:
    code=asset['symbol'].replace('.SH','.XSHG').replace('.SZ','.XSHE')
    for event in asset['events']:
        day=event['date']
        if event['allot_num']<=0 or day<dates[0] or day>dates[-1]:
            continue
        cutoff=bisect.bisect_left(dates,day)
        previous=dates[cutoff-1] if cutoff else None
        nxt=dates[cutoff]
        earlier=[d for d in dates[max(0,cutoff-10):cutoff] if shares.get((d,code),0)]
        r={'symbol':code,'ex_date':day,'allot_num':event['allot_num'],'allot_price':event['allot_price'],
           'prior_ten_session_holding_days':earlier,'prior_session':previous,'prior_close_shares':shares.get((previous,code),0),
           'at_ex_close_shares':shares.get((day,code),0),'held_before_ex_open':code in selection.get(day,set()),
           'next_market_session':nxt,'next_market_close_shares':shares.get((nxt,code),0)}
        if (code,day) in configured:
            record,payment,listing,percent,cents=configured[code,day]
            ent=shares.get((record,code),0)
            qty,rem=divmod(ent*percent,100)
            r.update(in_existing_adapter=code!="600059.XSHG",record_date=record,record_shares=ent,payment_date=payment,listing_date=listing,subscription_shares=qty,
                     fractional_numerator=rem,subscription_cash=qty*cents/100,
                     previous_payment_close_cash=float(daily.loc[max(d for d in dates if d<payment),'cash']))
        events.append(r)
hits=[r for r in events if r['prior_close_shares'] or r['at_ex_close_shares'] or r['held_before_ex_open'] or r['next_market_close_shares'] or r.get('record_shares')]
receipt={'run':args.run,'source_sha256':source_hash,'frozen_allotments':len(events),'potential_holding_intersections':hits,
         'prior_ten_session_watchlist':[r for r in events if r not in hits and r['prior_ten_session_holding_days']],
         'known_announcements':[r for r in events if 'record_date' in r],'all_events':events,
         'method':'Broad screening by prior close, before/open decision, ex-date close and first market close on/after event; for known announcements use record-date close entitlement. Previous payment close cash is a preliminary check; rights adapter has actual pre-open cash guard.'}
(base/('RIGHTS_SCREEN_'+args.run+'.json')).write_text(json.dumps(receipt,indent=2)+'\n')
print(json.dumps({k:v for k,v in receipt.items() if k!='all_events'},indent=2))


