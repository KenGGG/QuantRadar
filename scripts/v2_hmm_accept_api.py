"""Read-only acceptance of the actual loopback QuantRadar service and downloads."""
from pathlib import Path
import json,hashlib,urllib.request,urllib.error
ROOT=Path(__file__).resolve().parents[1];BASE=ROOT/'var/quantradar2/research/hmm-papers';LOCAL='http://127.0.0.1:7242'
def get(path):
    with urllib.request.urlopen(LOCAL+path,timeout=30) as response:return json.load(response)
def file_hash(path):
    digest=hashlib.sha256();length=0
    with urllib.request.urlopen(LOCAL+path,timeout=60) as response:
        for data in iter(lambda:response.read(1024*1024),b''):digest.update(data);length+=len(data)
    return {'sha256':digest.hexdigest(),'bytes':length}

def main():
    assert get('/api/v2/health')['trading'] is False
    items={r['id']:r for r in get('/api/v2/report-reproduction')['items']};evidence=[]
    sources=json.loads((ROOT/'docs/research/hmm-papers/sources.json').read_text(encoding='utf-8'))
    published_targets=json.loads((ROOT/'docs/research/hmm-papers/targets.json').read_text(encoding='utf-8'))['targets']
    target_fields=('table','row','metric','displayed_value')
    rights_audit=BASE/'native-rights-v3/INDEPENDENT_AUDIT.json'
    rights_available=rights_audit.is_file()
    proxy_available=(BASE/'industry-accounts-june2007-v1/result.json').is_file()
    raw_rank_available=(BASE/'industry-accounts-june2007-raw-v1/result.json').is_file()
    fee_scenarios_available=(BASE/'hedge-round-trip-fee-v1/result.json').is_file()
    stable_accounts={}
    for folder,account_id in (
        ('native-label-stable-v1','native-next-open-label-stable'),
        ('native-label-stable-rights-v1','native-rights-subscription-label-stable'),
    ):
        directory=BASE/folder
        if (directory/'INDEPENDENT_AUDIT.json').is_file():
            proof=json.loads((directory/'INDEPENDENT_AUDIT.json').read_text(encoding='utf-8'))
            assert proof['arithmetic_and_causality_passed'] and proof['days']==2808
            stable_accounts[account_id]=directory/'daily_records.csv'
    for folder,suffix in (
        ('stock-accounts-label-stable-v1','_label_stable'),
        ('industry-accounts-label-stable-v1','_label_stable'),
        ('industry-accounts-raw-label-stable-v1','_raw_rank_label_stable'),
    ):
        directory=BASE/folder
        if (directory/'independent-account-audit.json').is_file():
            assert json.loads((directory/'independent-account-audit.json').read_text(encoding='utf-8'))['passed']
            for row in json.loads((directory/'result.json').read_text(encoding='utf-8'))['accounts']:
                stable_accounts[row['id']+suffix]=directory/row['id']/'daily.csv'
    industry_curves={}
    for folder,suffix in [('industry-accounts-june2007-v1',''),('industry-accounts-june2007-raw-v1','_raw_rank'),
                          ('hedge-round-trip-fee-v1','')]:
        manifest=BASE/folder/'result.json'
        if manifest.is_file():
            for record in json.loads(manifest.read_text(encoding='utf-8'))['accounts']:
                identity=record['id']
                industry_curves[identity+suffix]=BASE/folder/identity/'daily.csv'
    for paper,identity,ntargets,naccounts,case,days in [
      (1,'hmm-stock-selection',307,20+int(rights_available)+4*sum((proxy_available,raw_rank_available))+3*int(fee_scenarios_available)+len(stable_accounts),'native-next-open',2808),(2,'hmm-market-timing',285,1027+4*int((BASE/'timing-append-only-v2/result.json').is_file()),'ETF-dynamic',733)]:
        assert items[identity]['hmm_paper']==paper
        detail=get('/api/v2/report-reproduction/reports/'+identity);assert detail['hmm_paper']==paper
        view=get(f'/api/v2/hmm-papers/{paper}');assert view['strict_reproduction_accepted'] is False
        assert len(view['comparisons'])==ntargets and len(view['accounts'])==naccounts
        assert len({r['id'] for r in view['comparisons']})==ntargets
        expected={r['id']:tuple(r[field] for field in target_fields) for r in published_targets if r['paper']==paper}
        actual={r['id']:tuple(r[field] for field in target_fields) for r in view['comparisons']}
        assert actual==expected,identity
        if paper==1 and (BASE/'PAPER1_COMPARISON_WITH_INDUSTRY_YEARLY_ANNUAL.json').is_file():
            rows={(r['table'],r['row'],r['metric']):r for r in view['comparisons']}
            for table in ('table2','table4','table6'):
                for year in map(str,range(2008,2018)):
                    annual=rows[table,year,'annual_pct']
                    realized=rows[table,year,'return_pct']
                    for pair in ((annual,realized),(annual['stable_label'],realized['stable_label'])):
                        left,right=(r.get('local_value') if r.get('local_value') is not None
                                    else r['diagnostic_local_value'] for r in pair)
                        assert left==right,(table,year)
        if paper==1 and (BASE/'PAPER1_COMPARISON_WITH_INDUSTRY_BENCHMARK_WINS.json').is_file():
            benchmark_wins=[r for r in view['comparisons'] if r['row']=='中证500' and r['metric']=='win_pct']
            assert len(benchmark_wins)==3
            for row in benchmark_wins:
                assert abs(row['local_value']-100*315/562)<1e-10
                assert abs(row['stable_label']['local_value']-100*315/562)<1e-10
        if paper==1 and stable_accounts:
            assert sum(account.endswith('_label_stable') and not account.endswith('_raw_rank_label_stable')
                       for account in stable_accounts)==19
            assert all('stable_label' in row for row in view['comparisons'])
            registered={row['id']:row for row in view['accounts']}
            for account_id,path in stable_accounts.items():
                assert registered[account_id]['arithmetic_audited']
                curve=get(f'/api/v2/hmm-papers/1/accounts/{account_id}')
                assert len(curve['points'])==2808
                content=path.read_bytes()
                assert file_hash(curve['files']['daily'])=={'sha256':hashlib.sha256(content).hexdigest(),'bytes':len(content)}
        grids=[r for r in view['comparisons'] if 'benchmark_grid' in r]
        if paper==1 and (BASE/'STOCK_INDEX_560_GRID_ACCOUNT_CONTROLS.json').is_file():
            assert len(grids)==18
            for row in grids:
                grid=row['benchmark_grid']
                assert row['row']=='中证500' and row['table'] in ('table1','table3','table5')
                assert (grid['start'],grid['end'],grid['periods'])==('2007-02-01','2018-08-06',560)
                assert grid['matches_display']
        else:
            assert not grids
        if paper==2:
            overlays=[r for r in view['comparisons'] if 'paper_convention_diagnostic' in r]
            assert len(overlays)==8
            assert all(r['table']=='table5' and r['metric']=='annual_pct' for r in overlays)
            scores={r['row']:r['displayed_value'] for r in view['comparisons'] if r['table']=='table1'}
            assert scores['BR']==12.9 and scores['AR']==6.9
            model=next(r for r in view['accounts'] if r['id']=='CSI300-published_six-9-dynamic')
            assert 'BR' in model['label'].split(' · ')[1].split(',')
            assert model['arithmetic_audited']
        account=next(r for r in view['accounts'] if r['id']==case);assert account['arithmetic_audited'] and account['metrics']['fills']>0 and account['metrics']['fees_cny']>0
        series=get(f'/api/v2/hmm-papers/{paper}/accounts/{case}');assert len(series['points'])==days
        assert abs(series['points'][-1]['nav']*100000-account['metrics']['ending_cny'])<1e-6
        if paper==1 and rights_available:
            rights=next(r for r in view['accounts'] if r['id']=='native-rights-subscription')
            assert rights['arithmetic_audited'] and not rights['strict_reproduction_accepted']
            rights_series=get('/api/v2/hmm-papers/1/accounts/native-rights-subscription')
            assert len(rights_series['points'])==2808
            assert abs(rights_series['points'][-1]['nav']*100000-rights['metrics']['ending_cny'])<1e-6
        csv=file_hash(series['files']['daily']);assert csv['bytes']>1000
        if paper==2:
            source=(BASE/'timing-native-v5/dynamic/daily_records.csv').read_bytes()
            assert csv=={'sha256':hashlib.sha256(source).hexdigest(),'bytes':len(source)}
        verified_industry_curves={}
        if paper==1:
            accounts={r['id']:r for r in view['accounts']}
            for account_id,source in industry_curves.items():
                assert accounts[account_id]['arithmetic_audited']
                curve=get(f'/api/v2/hmm-papers/1/accounts/{account_id}')
                assert len(curve['points'])==2808
                assert abs((curve['points'][-1]['nav']-1)*100-accounts[account_id]['metrics']['return_pct'])<1e-6
                downloaded=file_hash(curve['files']['daily'])
                data=source.read_bytes()
                assert downloaded=={'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data)}
                verified_industry_curves[account_id]=downloaded
                if account_id.endswith('_round_trip_fee'):
                    trades=source.with_name('trades.csv').read_bytes()
                    assert file_hash(curve['files']['trades'])=={
                        'sha256':hashlib.sha256(trades).hexdigest(),'bytes':len(trades)}
        pdf=file_hash(detail['source_api']);assert pdf['sha256']==next(s['sha256'] for s in sources if s['id']==paper)
        bundle=file_hash(detail['export_api']);receipt=json.loads((BASE/f'paper{paper}-bundle-receipt.json').read_text());assert bundle['sha256']==receipt['sha256'] and bundle['bytes']==receipt['bytes']
        evidence.append({'paper':paper,'report':identity,'targets':ntargets,'accounts':naccounts,'verified_curve_days':days,'source_pdf':pdf,'zip':bundle,'csv':csv,'industry_curves':verified_industry_curves})
    for path in ['/api/v2/hmm-papers/3','/api/v2/hmm-papers/1/accounts/not-registered','/api/v2/hmm-papers/2/accounts/ETF-dynamic/files/unknown']:
        try:get(path)
        except urllib.error.HTTPError as e:assert e.code==404
        else:raise AssertionError('Unknown HMM artifact unexpectedly served: '+path)
    registration=json.loads((BASE/'REGISTRATION.json').read_text(encoding='utf-8'))
    for r in registration['strategies']:
        saved=get('/api/v2/revisions/'+r['revision_id']);assert saved['source_hash']==r['source_sha256']
    report={'passed':True,'loopback_only':True,'live_trades':False,'evidence':evidence,'registered_revisions':registration['strategies'],'unknown_artifacts_404':True}
    (BASE/'ACTUAL_API_ACCEPTANCE.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'passed':True,'targets':sum(r['targets'] for r in evidence),'accounts':sum(r['accounts'] for r in evidence),'verified_bytes':sum(r['zip']['bytes'] for r in evidence)}))
if __name__=='__main__':main()
