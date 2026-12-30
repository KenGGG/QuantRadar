import sys,json,time
from pathlib import Path
sys.path.insert(0,'backend');from quantradar2.data_health import connect;from quantradar2.runtime import Runtime
root=Path('D:/国信iQuant策略交易平台/datadir');j=json.loads(Path('var/kronos/panel/membership-source.json').read_text(encoding='utf-8'));symbols=sorted({c+'.'+m for c,m,ranges in j['lineValue'] if any(a<=20241231 for a,z in ranges)})
missing=[s for s in symbols if not (root/s.split('.')[1]/'86400'/(s.split('.')[0]+'.DAT')).is_file()];print('Missing histories',len(missing),flush=True)
p=connect(Runtime.from_env());audit=[];out=Path('var/kronos/panel/history-recovery.json')
try:
 for i,symbol in enumerate(missing):
  security=symbol.replace('.SH','.XSHG').replace('.SZ','.XSHE')
  try:
   f=p.get_price(security,start_date='2010-01-01',end_date='2024-12-31',frequency='daily',fields=['open','high','low','close','volume','money'],fq='none',skip_paused=False)
   audit.append(dict(symbol=symbol,status='queried',response_rows=len(f),local_file_exists=(root/symbol.split('.')[1]/'86400'/(symbol.split('.')[0]+'.DAT')).is_file()))
  except Exception as e:audit.append(dict(symbol=symbol,status='failed',error=str(e)))
  out.write_text(json.dumps(audit,ensure_ascii=False,indent=2),encoding='utf-8')
  if i%10==0:print('Recovered',i+1,'/',len(missing),audit[-1]['status'],flush=True)
finally:p._connection.close()
print('History recovery finished',len(audit),flush=True)
