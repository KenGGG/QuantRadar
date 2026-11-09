"""Save the two already-run strategy revisions to local QuantRadar; no run submission."""
from pathlib import Path
import json,hashlib,urllib.request
ROOT=Path(__file__).resolve().parents[1];BASE=ROOT/'var/quantradar2/research/hmm-papers'
LOCAL='http://127.0.0.1:7242'

def request(path,body=None):
    data=None if body is None else json.dumps(body,ensure_ascii=False).encode('utf-8')
    req=urllib.request.Request(LOCAL+'/api/v2'+path,data=data,headers={'Content-Type':'application/json','Origin':LOCAL})
    with urllib.request.urlopen(req,timeout=30) as response:return json.load(response)

def main():
    assert request('/health')['trading'] is False
    existing=request('/strategies?include_archived=true');records=[]
    for paper,name,file,run,report in [
      (1,'HMM选股：中证500论文复现（冻结信号）','hmm_stock_selection.py','native-run-v3','hmm-stock-selection'),
      (2,'HMM择时：510300论文复现（冻结信号）','hmm_market_timing.py','timing-native-v3/dynamic','hmm-market-timing')]:
        source=(ROOT/'examples/v2'/file).read_text(encoding='utf-8')
        assert source==(BASE/run/'strategy.py').read_text(encoding='utf-8')
        matches=[r for r in existing if r['name']==name];assert len(matches)<=1
        saved=request('/strategies/'+matches[0]['id']) if matches else request('/strategies',{'name':name,'source':source})
        frozen=request('/revisions/'+saved['revision_id'])
        sha=hashlib.sha256(source.encode()).hexdigest()
        assert frozen['source_hash']==sha and frozen['source']==source
        records.append({'paper':paper,'name':name,'strategy_id':saved['id'],'revision_id':saved['revision_id'],'source_sha256':sha,
          'verified_native_artifact':run,'report_url':LOCAL+'/?section=reproduction&report='+report,
          'execution':'Fixed research snapshots; standalone strategy requires its frozen schedule from the study runner.'})
    (BASE/'REGISTRATION.json').write_text(json.dumps({'local_only':True,'submitted_runs':0,'strategies':records},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps([{'paper':r['paper'],'strategy_id':r['strategy_id'],'revision_id':r['revision_id']} for r in records]))

if __name__=='__main__':main()
