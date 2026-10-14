"""Run with QMT's bundled Python (3.6 compatible). Never downloads data.

Input/output files belong to QuantRadar, not the QMT installation.
"""
import json
import sys
import traceback
from pathlib import Path


def main():
    request_path,output_path=map(Path,sys.argv[1:3])
    result={}
    try:
        request=json.loads(request_path.read_text(encoding='utf-8'))
        output_path.write_text(json.dumps({'status':'unverified','error':'Official reader initializing'}),encoding='utf-8')
        root=Path(request['qmt_root'])
        sys.path.insert(0,request.get('official_site',str(root/'bin.x64'/'Lib'/'site-packages')))
        import importlib
        if not request.get('official_site'):
            # Same native local function used by bundled xtdata.get_local_data;
            # avoid xtdata's unrelated RPC initialization for file-only reads.
            native=importlib.import_module('xtquant.IPythonApiClient')
            output_path.write_text(json.dumps({'status':'unverified','error':'Native local reader loaded'}),encoding='utf-8')
            def read(fq):
                import pandas as pd
                index,data=native.get_local_data_field_list(str(root/'datadir'),'000001.SH',
                    ['open','high','low','close','volume','amount'],request['securities'],'1d',
                    request['start'].replace('-',''),request['end'].replace('-',''),-1,fq)
                return {field:pd.DataFrame(data[field],index=index[0],columns=index[1]) for field in data}
        else:
            from xtquant import xtdata
            import inspect
            symbol_parameter='stock_list' if 'stock_list' in inspect.signature(xtdata.get_local_data).parameters else 'stock_code'
            def read(fq):
                return xtdata.get_local_data(field_list=['open','high','low','close','volume','amount'],
                    period='1d',start_time=request['start'].replace('-',''),end_time=request['end'].replace('-',''),
                    count=-1,dividend_type=fq,fill_data=False,data_dir=str(root/'datadir'),**{symbol_parameter:request['securities']})
        values={}
        for fq in ['none','front']:
            data=read(fq)
            if any(symbol in data for symbol in request['securities']):
                import pandas as pd
                data={field:pd.DataFrame({symbol:frame[field] for symbol,frame in data.items() if field in frame}).T
                      for field in ['open','high','low','close','volume','amount']}
            values[fq]={field:json.loads(frame.to_json(orient='split',date_format='iso')) for field,frame in data.items()}
        result={'status':'observed','source':'xtquant.get_local_data','fill_data':False,'values':values}
    except BaseException as error:
        result={'status':'unverified','error':type(error).__name__+': '+str(error),'traceback':traceback.format_exc()}
    output_path.write_text(json.dumps(result,ensure_ascii=False,allow_nan=False),encoding='utf-8')


if __name__=='__main__':main()
