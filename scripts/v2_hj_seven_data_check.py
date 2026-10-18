"""Read updated local bars and native BulletTrade QMT metadata, without history download."""
import sys,json,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))

def main():
    from dotenv import dotenv_values
    from quantradar2.runtime import Runtime
    from quantradar2.provider import ResearchQmtProvider
    from quantradar2.data_health import qmt_roots
    from quantradar2.qmt_files import read_file
    out=ROOT/'docs/research/hj-seven-holding-study/data-check'
    out.mkdir(parents=True,exist_ok=True)
    config=dotenv_values(Runtime.from_env().data_config)
    provider=ResearchQmtProvider({'host':'127.0.0.1','port':int(config.get('QMT_SERVER_PORT',58621)),'token':config.get('QMT_SERVER_TOKEN')})
    results=[]
    try:
        days=provider.get_trade_days('2018-11-01','2026-10-16')
        (out/'calendar.json').write_text(json.dumps([str(d.date()) for d in days]),encoding='utf-8')
        for symbol in ['510050.XSHG','510300.XSHG','510500.XSHG','512100.XSHG','588000.XSHG','159915.XSHE','159949.XSHE']:
            code,exchange=symbol.split('.');market='SH' if exchange=='XSHG' else 'SZ'
            candidates=[p/market/'86400'/(code+'.DAT') for p in qmt_roots()]
            records=[]
            for path in candidates:
                if not path.exists():continue
                before=hashlib.sha256(path.read_bytes()).hexdigest();rows=read_file(path)
                assert before==hashlib.sha256(path.read_bytes()).hexdigest()
                records.append({'path':str(path),'sha256':before,'rows':len(rows),'first':rows[0]['date'] if rows else None,'last':rows[-1]['date'] if rows else None})
                (out/(symbol+'-bars.json')).write_text(json.dumps(rows,ensure_ascii=False,default=str),encoding='utf-8')
            item={'symbol':symbol,'files':records}
            try:
                actions=provider.get_split_dividend(symbol,'2018-11-01','2026-10-16')
                (out/(symbol+'-actions.json')).write_text(json.dumps(actions,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
                item['actions_count']=len(actions);item['action_fields']=sorted({k for a in actions for k in a})
            except Exception as e:item['actions_error']=type(e).__name__+': '+str(e)
            results.append(item)
            (out/'audit.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
            print(json.dumps(item,ensure_ascii=False),flush=True)
    finally:provider._connection.close()

if __name__=='__main__':main()
