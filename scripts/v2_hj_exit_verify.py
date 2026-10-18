"""Independent stdlib CSV path/cause verification; no study functions imported."""
import csv
import json
import math
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'docs/research/hj-etf-02-exit-discovery'


def verify():
    calendar=[r['date'] for r in csv.DictReader((ROOT/'docs/research/etf-volume-event-study/calendar.csv').open(encoding='utf-8'))]
    session={d:i for i,d in enumerate(calendar)}
    groups={}
    for r in csv.DictReader((ROOT/'docs/research/hj-etf-01-phase2/ten_etf_raw.csv').open(encoding='utf-8')):
        groups.setdefault(r['symbol'],[]).append(r)
    eventmap={}
    details=list(csv.DictReader((OUT/'event_details.csv').open(encoding='utf-8')))
    prepared={}
    for symbol,rows in groups.items():
        rows.sort(key=lambda r:r['date']);idx={r['date']:i for i,r in enumerate(rows)}
        cl=[float(r['close']) for r in rows];op=[float(r['open']) for r in rows];amount=[float(r['amount']) for r in rows]
        prepared[symbol]=(rows,idx,cl,op,amount)
    for e in details:
        rows,idx,cl,op,amount=prepared[e['symbol']];entry=idx[e['entry_date']];buy=op[entry]
        assert math.isclose(buy,float(e['entry_open']),abs_tol=1e-10)
        for label,field in [('unlimited','unlimited_peak_date'),('stop_lower','peak_before_stop_lower_date'),('stop_upper','peak_before_stop_upper_date')]:
            peak=idx[e[field]];assert session[e[field]]-session[e['entry_date']]==int(e[label+'_elapsed_official_sessions'])
            highest=buy;mdd=0.
            for price in cl[entry:peak]:highest=max(highest,price);mdd=min(mdd,price/highest-1)
            assert math.isclose(mdd,float(e[label+'_pre_peak_close_mdd']),abs_tol=1e-12)
        eventmap[e['event_id']]=e
    compared=0
    for result in csv.DictReader((OUT/'event_exit_comparison.csv').open(encoding='utf-8')):
        e=eventmap[result['event_id']];rows,idx,cl,op,money=prepared[e['symbol']];entry=idx[e['entry_date']];buy=op[entry]
        rule=result['rule'];no_stop=rule=='hold20_no_stop';rule='hold_20' if no_stop else rule
        family,value=rule.split('_');value=float(value)
        peak=buy;high_index=entry;expected_date=None;expected_price=None;status='open_at_end'
        for i in range(entry,len(rows)):
            price=cl[i];reason=None
            if family=='hold' and i-entry+1>=int(value):
                expected_date=rows[i]['date'];expected_price=price;status='expiry_close';break
            if not no_stop and price/buy<=.92:reason='risk'
            if family=='profit' and price/buy>=1+value:reason='profit'
            if family=='trail' and price<=peak*(1-value):reason='trail'
            if family=='ma' and price<math.fsum(cl[i-int(value)+1:i+1])/int(value)-1e-12:reason='ma'
            if price>peak:high_index=i
            if family=='nohigh' and i-high_index>=int(value):reason='nohigh'
            if family=='stall' and money[i]>=1.5*math.fsum(money[i-20:i])/20 and price<=cl[i-1]:reason='stall'
            peak=max(peak,price)
            if reason:
                if i+1<len(rows):expected_date=rows[i+1]['date'];expected_price=op[i+1];status='next_open'
                else:status='pending_no_next_open'
                break
        assert result['status']==status,(result['event_id'],rule,status,result['status'])
        assert (result['exit_date'] or None)==expected_date,(result['event_id'],rule,expected_date,result['exit_date'])
        if expected_price is not None:assert math.isclose(expected_price,float(result['exit_model_price']),abs_tol=1e-9)
        compared+=1
    evidence={'event_details_checked':len(details),'causal_exit_paths_checked':compared,
        'method':'stdlib csv/math, no research model imports','peak_day_close_excluded_from_pre_peak_mdd':True,
        'calendar_counts_verified':True,'public_price_cost_qualification':'raw ten-ETF diagnostic only'}
    (OUT/'independent_verification.json').write_text(json.dumps(evidence,indent=2),encoding='utf-8')
    print(json.dumps(evidence,indent=2))


if __name__=='__main__':verify()
