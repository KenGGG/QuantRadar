"""Verify offline event facts against saved QMT gateway facts and native dr."""
from decimal import Decimal,ROUND_HALF_UP
import json,sys
from pathlib import Path
import pandas as pd
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.qmt_files import read_file
from quantradar2.kronos_panel import adjust_stock
from quantradar2.kronos_research import digest
BASE=ROOT/'var/kronos';OUT=BASE/'dividend-snapshots'


def main():
    if not (OUT/'native-events.json').exists():
        from quantradar2.data_health import connect
        from quantradar2.runtime import Runtime
        provider=connect(Runtime.from_env());native={}
        try:
            for security in ['600519.XSHG','000001.XSHE','002605.XSHE']:
                native[security]=provider.get_split_dividend(security,start_date='2010-01-01',end_date='2024-12-31')
                frame=provider.get_price(security,start_date='2010-01-01',end_date='2024-12-31',frequency='daily',
                    fields=['open','high','low','close','volume','money'],fq='pre',skip_paused=True,pre_factor_ref_date='2024-12-31')
                frame.index.name='time';frame.to_csv(OUT/('front-'+security+'.csv'))
            (OUT/'native-events.json').write_text(json.dumps(native,ensure_ascii=False),encoding='utf-8')
        finally:provider._connection.close()
    native=json.loads((OUT/'native-events.json').read_text(encoding='utf-8'))
    local={r['symbol']:r['events'] for r in json.loads((BASE/'panel/local-events.json').read_text(encoding='utf-8'))['rows']}
    if (OUT/'sample.json').exists():
        local.update({r['symbol']:r['events'] for r in json.loads((OUT/'sample.json').read_text(encoding='utf-8'))['rows']})
    checks=[]
    for security,events in native.items():
        symbol=security.replace('.XSHG','.SH').replace('.XSHE','.SZ');code,market=symbol.split('.')
        source=Path('D:/国信iQuant策略交易平台/datadir')/market/'86400'/(code+'.DAT')
        raw=pd.DataFrame(read_file(source));mapping={e['date']:e for e in local[symbol]};dr_error=0.
        for e in events:
            fact=mapping[e['date']]
            for key,remote in [('interest','cash_per_share'),('stock_bonus','gift'),('stock_gift','transfer'),('allot_num','rights'),('allot_price','rights_price')]:
                assert fact[key]==e[remote],(symbol,e['date'],key)
            before=raw[(raw.date<e['date'])&(raw.volume>0)].iloc[-1]
            p=Decimal(str(before.close));cash=Decimal(str(fact['interest']));rights=Decimal(str(fact['allot_num']))
            denominator=Decimal(1)+Decimal(str(fact['stock_bonus']))+Decimal(str(fact['stock_gift']))+rights
            ex=((p-cash+rights*Decimal(str(fact['allot_price'])))/denominator).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
            dr_error=max(dr_error,abs(float(p/ex)-e['qmt_dr']))
        assert dr_error<1e-10
        adjusted,_=adjust_stock(raw,local[symbol],max('2010-01-01',raw.date.iloc[0]),'2024-12-31','2024-12-31')
        query=pd.read_csv(OUT/('front-'+security+'.csv'))
        query=query.rename(columns={query.columns[0]:'date'});query.date=pd.to_datetime(query.date).dt.strftime('%Y-%m-%d')
        adjusted.date=pd.to_datetime(adjusted.date).dt.strftime('%Y-%m-%d')
        joined=adjusted.set_index('date').join(query.set_index('date'),how='inner',lsuffix='_offline',rsuffix='_gateway')
        errors={field:float(abs(joined[field+'_offline']-joined[field+'_gateway']).max()) for field in ['open','high','low','close','volume']}
        assert max(errors.values())==0
        checks.append(dict(symbol=security,rows=len(joined),max_errors=errors,events=len(events),reference='2024-12-31',native_dr_max_error=dr_error,raw_source_sha256=digest(source)))
    result=dict(passed=True,checks=checks,native_events_sha256=digest(OUT/'native-events.json'),
        note='Local event fields and independently calculated dr match QMT native event facts. Adjusted quote parity uses a shared BulletTrade adjustment helper on independently sourced inputs; it is cross-source consistency, not an independent adjustment-engine proof.')
    (OUT/'adjustment-parity.json').write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result),flush=True)


if __name__=='__main__':main()
