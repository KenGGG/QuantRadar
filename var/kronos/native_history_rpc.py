import json,sys,time,traceback
from pathlib import Path
out=Path('D:/Projects/QuantDev/QuantRadar2/var/kronos/native-history-rpc.json')
def save(x):out.write_text(json.dumps(x,ensure_ascii=False,indent=2),encoding='utf-8')
save({'stage':'python_started','python':sys.version})
try:
 from xtquant import xtdata
 save({'stage':'xtdata_imported'})
 client=xtdata.get_client();save({'stage':'connected'})
 records=[]
 for day in ['20141017','20200102','20241231']:
  stamp=int(time.mktime(time.strptime(day,'%Y%m%d'))*1000)
  for sector in ['中证1000','000852.SH']:
   try:r={'date':day,'sector':sector,'values':list(client.get_stock_list_in_sector(sector,stamp))}
   except Exception as e:r={'date':day,'sector':sector,'error':str(e)}
   records.append(r);save({'stage':'querying','records':records})
 save({'stage':'complete','records':records})
except BaseException as e:save({'stage':'failed','error':str(e),'traceback':traceback.format_exc()})
