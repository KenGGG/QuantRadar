"""Prepare or submit the user's unchanged strategy with explicit approximation."""
import argparse
import json
from pathlib import Path
import sys
import urllib.request

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'backend'))
OUT=ROOT/'var/quantradar2/research/small-three-positive'


def api(path,body=None):
    req=urllib.request.Request('http://127.0.0.1:7242/api/v2'+path,
        data=json.dumps(body,ensure_ascii=False).encode() if body is not None else None,
        headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=30) as response:return json.load(response)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--prepare-only',action='store_true');args=parser.parse_args()
    from quantradar2.dynamic_prepared import prepare,report_values,dump
    from quantradar2.auto_plan import resolve_requirements
    from quantradar2.qmt_files import StreamReader
    source=(ROOT/'examples/v2/small_three_positive_joinquant.py').read_text(encoding='utf-8')
    request=dict(start_date='2019-01-01',end_date='2025-12-31',initial_cash=100000,frequency='day',
        execution_model='daily_open_approximation',benchmark='000300.XSHG',reference_date='2026-11-08',data_mode='prepared')
    if args.prepare_only:
        calibration=[]
        cases=[('600381.SH','2017-12-31',271511774.94,'https://file.finance.sina.com.cn/211.154.219.97%3A9494/MRGG/CNSESH_STOCK/2018/2018-4/2018-04-16/4232969.PDF'),
               ('600381.SH','2018-12-31',25514035.68,'https://epaper.cs.com.cn/zgzqb/images/2020-04/30/B684/ZQBXP6840430C.pdf'),
               ('600381.SH','2024-12-31',-161569002.51,'https://epaper.cs.com.cn/zgzqb/images/2025-04/29/B808/zqB80829.pdf'),
               ('000001.SZ','2020-12-31',28840000000.,'https://ebank.pingan.com.cn/ir/file/upload/平安银行股份有限公司2020年年度报告.pdf')]
        with StreamReader() as reader:
            for symbol,period,expected,url in cases:
                code,market=symbol.split('.')
                path=Path('D:/国信iQuant策略交易平台/datadir/Finance')/market/'86400'/f'{code}_7008.DAT'
                row=next(r for r in reader.read(path,'finance') if r['report_date'][:10]==period)
                actual=report_values(row)['adjusted_net_profit']
                if abs(actual-expected)>max(1,abs(expected)*2e-7): raise ValueError('Deducted-profit schema calibration failed')
                calibration.append(dict(symbol=symbol,period=period,actual=actual,published=expected,source=url))
        dump(OUT/'schema_calibration.json',{'layout':'QMT7008 344 bytes; trailing parent/deducted profit slots 39/40',
             'cases':calibration,'status':'passed','negative_value_checked':True})
        plan,_=resolve_requirements(source,benchmark=request['benchmark'])
        stats=prepare(request,plan,OUT/'preparation',ROOT/'var/quantradar2/data-cache',{'preparation_only':True})
        dump(OUT/'preparation-result.json',stats);print(json.dumps(stats),flush=True)
    else:
        intake=json.loads((OUT/'intake.json').read_text(encoding='utf-8'))
        request['revision_id']=intake['strategy']['revision_id']
        run=api('/runs',request)
        dump(OUT/'submitted-run.json',run);print(json.dumps({'id':run['id'],'status':run['status']}),flush=True)


if __name__=='__main__':main()
