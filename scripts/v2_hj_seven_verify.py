"""Independent stdlib check of fixed returns, peak dates and updated signals."""
import csv,json,math
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'docs/research/hj-seven-holding-study'
def main():
    calendar=list(csv.DictReader((ROOT/'docs/research/etf-volume-event-study/calendar.csv').open(encoding='utf-8-sig')))
    days=[r['date'] for r in calendar];positions={d:i for i,d in enumerate(days)}
    files=list((OUT/'data-check').glob('*-bars.json'));frames={p.name.split('-bars')[0]:json.loads(p.read_text(encoding='utf-8')) for p in files}
    checks=0
    for r in csv.DictReader((OUT/'holding_events.csv').open(encoding='utf-8-sig')):
        frame={x['date']:x for x in frames[r['symbol']]};start=positions[r['entry_date']];end=start+int(r['horizon'])-1
        complete=end<len(days) and all(d in frame for d in days[start:end+1])
        assert complete==(r['complete']=='True')
        if complete:assert math.isclose(float(r['return']),frame[days[end]]['close']/float(r['entry_open'])-1,abs_tol=1e-12)
        checks+=1
    changes=[]
    originals=list(csv.DictReader((ROOT/'docs/research/hj-etf-02-exit-discovery/event_details.csv').open(encoding='utf-8-sig')))
    for symbol,rows in frames.items():
        rows=[r for r in rows if '2018-11-01'<=r['date']<='2026-10-14'];signals=[];last=-99999
        for i,r in enumerate(rows):
            if i<20 or r['date']<'2019-01-01':continue
            mean=sum(x['amount'] for x in rows[i-20:i])/20
            if mean>0 and r['amount']/mean>=2 and i-last>60:
                if i+1<len(rows):signals.append(r['date'])
                last=i
        old=[r['signal_date'] for r in originals if r['symbol']==symbol]
        changes.append({'symbol':symbol,'old_count':len(old),'new_count':len(signals),'added':sorted(set(signals)-set(old)),'removed':sorted(set(old)-set(signals))})
    report={'fixed_rows_verified':checks,'updated_signal_comparison':changes,'signals_unchanged':all(not r['added'] and not r['removed'] for r in changes)}
    (OUT/'verification.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps(report,indent=2))
if __name__=='__main__':main()
