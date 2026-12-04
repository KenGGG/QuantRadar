import json,hashlib
from pathlib import Path
import pytest
from quantradar2.hmm_study import overview,account_file,series,source


def fixture(root):
    base=root/'var/quantradar2/research/hmm-papers';directory=base/'stock-accounts-v2/long_short';directory.mkdir(parents=True)
    (directory/'daily.csv').write_text('date,nav\n2007-02-01,1\n2007-02-02,1.1\n')
    (directory/'trades.csv').write_text('date,notional\n2007-02-01,100000\n')
    (base/'stock-accounts-v2/result.json').write_text(json.dumps({'accounts':[{'id':'long_short','metrics':{'return_pct':10}}]}))
    (base/'stock-accounts-v2/independent-account-audit.json').write_text('{"passed":true}')
    (base/'PAPER1_COMPARISON_WITH_INDUSTRY.json').write_text(json.dumps({'targets':[{'id':'gap','table':'table5','metric':'annual_pct','status':'diagnostic_not_comparable','diagnostic_local_value':12.6,'local_value':None}]}))
    return base


def test_gap_diagnostic_never_promoted_to_original_reproduction(tmp_path):
    fixture(tmp_path);view=overview(tmp_path,1)
    assert not view['strict_reproduction_accepted']
    gap=view['comparisons'][0];assert gap['local_value'] is None and gap['diagnostic_local_value']==12.6
    assert '97' in gap['reason']
    assert view['accounts'][0]['arithmetic_audited'] and not view['accounts'][0]['strict_reproduction_accepted']


def test_downloads_require_exact_registered_account_and_file_kind(tmp_path):
    fixture(tmp_path)
    assert len(series(tmp_path,1,'long_short')['points'])==2
    for identity,kind in [('../secret','daily'),('long_short','../secret'),('not_registered','trades')]:
        with pytest.raises(KeyError):account_file(tmp_path,1,identity,kind)
    assert account_file(tmp_path,1,'long_short','trades').name=='trades.csv'


@pytest.mark.parametrize('stale', [None, 'grid', 'official', 'qmt', 'end'])
def test_benchmark_grid_is_separate_from_full_date_comparison(tmp_path, stale):
    base=fixture(tmp_path)
    target={'id':'benchmark','table':'table3','row':'中证500','metric':'volatility_pct',
            'status':'different','local_value':32.59,'displayed_value':23.79,'tolerance_display_units':.005}
    (base/'PAPER1_COMPARISON_WITH_INDUSTRY.json').write_text(
        json.dumps({'targets':[target,target|{'id':'other','row':'多头'}]}))
    grid=base/'STOCK_INDEX_560_GRID_RECONCILIATION.json'
    grid.write_text(json.dumps({
        'paper':{'periods':560},'display_matches':[{'start':'2007-02-01','end':'2018-08-06'}]}))
    qmt=base/'intake/000905.SH.csv'
    qmt.parent.mkdir()
    qmt.write_bytes(b'fixture qmt')
    official=base/'csi-000905-official-20070201-20180815.json'
    official.write_bytes(b'fixture official')
    provenance={'start':'2007-02-01','end':'2018-08-06','periods':560}
    for name,path in [('grid',grid),('official',official),('qmt',qmt)]:
        provenance[name+'_sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
        if stale==name:
            path.write_bytes(path.read_bytes()+b'\n')
    if stale=='end':
        provenance['end']='2018-08-15'
    (base/'STOCK_INDEX_560_GRID_ACCOUNT_CONTROLS.json').write_text(json.dumps({'official_benchmark':{
        'annualized_49_pct':7.2626,'volatility_49_pct':33.6393,'volatility_24_5_pct':23.7866,
        'compound_pct':122.8331,'drawdown_pct':-71.7214,'win_pct':56.0714,'provenance':provenance}}))
    benchmark,other=overview(tmp_path,1)['comparisons']
    assert benchmark['local_value']==32.59 and benchmark['status']=='different'
    if stale:
        assert 'benchmark_grid' not in benchmark and 'benchmark_grid' not in other
        return
    assert benchmark['benchmark_grid']['local_value']==23.7866
    assert benchmark['benchmark_grid']['matches_display'] is True
    assert benchmark['benchmark_grid']['end']=='2018-08-06'
    assert 'benchmark_grid' not in other


def test_stable_label_accounts_and_comparisons_require_audits(tmp_path):
    base=fixture(tmp_path)
    comparison=base/'PAPER1_COMPARISON_LABEL_STABLE_JUNE2007_PROXY.json'
    comparison.write_text(json.dumps({'targets':[{'id':'gap','local_value':None,
        'diagnostic_local_value':12.4,'status':'diagnostic_not_comparable'}]}))
    industry_id='industry_float_june2007_proxy_hedge'
    for folder,identity in [('stock-accounts-label-stable-v1','long_short'),
                            ('industry-accounts-label-stable-v1',industry_id)]:
        path=base/folder
        path.mkdir()
        (path/'result.json').write_text(json.dumps({'accounts':[{'id':identity,'metrics':{}}]}))
        (path/'independent-account-audit.json').write_text('{"passed":true}')
    assert len(overview(tmp_path,1)['accounts'])==1
    model=base/'stock-model-label-stable-v1'
    model.mkdir()
    (model/'independent-factor-audit.json').write_text(json.dumps({'passed':True,
        'audited_decisions':562,'label_rule':'relative-32eps-v1'}))
    view=overview(tmp_path,1)
    assert {r['id'] for r in view['accounts']}=={'long_short','long_short_label_stable'}
    assert 'stable_label' not in view['comparisons'][0]
    industry=base/'industry-accounts-label-stable-v1'
    (industry/'independent-allocation-audit.json').write_text('{"passed":true}')
    view=overview(tmp_path,1)
    assert len(view['accounts'])==3
    target=view['comparisons'][0]
    assert target['diagnostic_local_value']==12.6 and target['stable_label']['diagnostic_local_value']==12.4
    raw=base/'industry-accounts-raw-label-stable-v1'
    raw.mkdir()
    (raw/'result.json').write_bytes((industry/'result.json').read_bytes())
    (raw/'independent-account-audit.json').write_bytes((industry/'independent-account-audit.json').read_bytes())
    assert len(overview(tmp_path,1)['accounts'])==3
    (raw/'independent-allocation-audit.json').write_bytes((industry/'independent-allocation-audit.json').read_bytes())
    rows=overview(tmp_path,1)['accounts']
    assert len(rows)==4
    assert rows[-1]['id']==industry_id+'_raw_rank_label_stable' and rows[-1]['arithmetic_audited']


def test_stable_native_accounts_require_completion_and_separate_rights_audit(tmp_path):
    base=fixture(tmp_path)
    for folder in ('native-label-stable-v1','native-label-stable-rights-v1'):
        path=base/folder
        path.mkdir()
        (path/'DONE.json').write_text('{}')
        (path/'daily_records.csv').write_text('date,total_value\n2007-02-01,100000\n')
    assert len(overview(tmp_path,1)['accounts'])==1
    audit={'arithmetic_and_causality_passed':True,'days':2808,'decisions':562}
    (base/'native-label-stable-v1/INDEPENDENT_AUDIT.json').write_text(json.dumps(audit))
    rights=base/'native-label-stable-rights-v1/INDEPENDENT_AUDIT.json'
    rights.write_text(json.dumps(audit))
    assert {r['id'] for r in overview(tmp_path,1)['accounts']}=={'long_short','native-next-open-label-stable'}
    rights.write_text(json.dumps(audit|{'independent_rights_lifecycle_checks':31}))
    view=overview(tmp_path,1)
    assert len(view['accounts'])==3
    assert view['accounts'][-1]['id']=='native-rights-subscription-label-stable'
    assert view['accounts'][-1]['arithmetic_audited']


def test_original_pdf_identity_checked_before_serving(tmp_path):
    directory=tmp_path/'docs/research/hmm-papers';directory.mkdir(parents=True)
    pdf=tmp_path/'source.pdf';pdf.write_bytes(b'original')
    (directory/'sources.json').write_text(json.dumps([{'id':1,'path':str(pdf),'sha256':hashlib.sha256(pdf.read_bytes()).hexdigest()}]))
    assert source(tmp_path,'hmm-stock-selection')==pdf
    pdf.write_bytes(b'changed')
    with pytest.raises(ValueError,match='altered'):source(tmp_path,'hmm-stock-selection')
