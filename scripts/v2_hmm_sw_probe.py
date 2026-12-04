"""Bounded public-source intake after QMT historical industry qualification failed."""
from pathlib import Path
import hashlib
import json
import urllib.request
import ssl
import certifi

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'var/quantradar2/research/hmm-papers/sw-source-probe'


def main():
    OUT.mkdir(parents=True,exist_ok=True);records=[]
    for version in ['SwClass2021','SwClass2014']:
        url='https://www.swsresearch.com/swindex/pdf/'+version+'/StockClassifyUse_stock.xls'
        row={'url':url,'version':version,'purpose':'inspect schema and historical dates; never treat2021 classification as2014'}
        try:
            request=urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0'})
            with urllib.request.urlopen(request,timeout=20,context=ssl.create_default_context(cafile=certifi.where())) as response:
                content=response.read(12*1024*1024+1)
                if len(content)>12*1024*1024:raise ValueError('Source exceeds bounded intake size')
                row.update(status=response.status,content_type=response.headers.get('Content-Type'),bytes=len(content),
                    sha256=hashlib.sha256(content).hexdigest(),final_url=response.url)
                spreadsheet=content.startswith(bytes.fromhex('D0CF11E0')) or content.startswith(b'PK')
                row['spreadsheet_magic']=spreadsheet
                if spreadsheet:(OUT/(version+'.xls')).write_bytes(content)
                else:(OUT/(version+'-response.txt')).write_bytes(content[:4096])
        except Exception as error:row.update(status='error',error=type(error).__name__+': '+str(error))
        records.append(row)
        (OUT/'index.json').write_text(json.dumps(records,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        print(json.dumps(row,ensure_ascii=False),flush=True)


if __name__=='__main__':main()
