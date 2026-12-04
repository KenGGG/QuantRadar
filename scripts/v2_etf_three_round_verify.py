"""Final evidence audit for the three-stage retrospective research milestone."""
import hashlib,json
from pathlib import Path
import pandas as pd
ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'docs/research'

def run():
    p1=BASE/'etf-cooldown-phase1';p2=BASE/'etf-entry-phase2';p3=BASE/'etf-exit-phase3-close'
    signals=pd.read_csv(p1/'signals.csv');assert set(signals.cooldown)=={0,20,40,60,80,100}
    assert int(signals[(signals.cooldown==60)&signals.accepted&signals.entry_date.notna()].shape[0])==112
    a=pd.read_csv(p1/'accounts.csv');b=pd.read_csv(p2/'VALIDATION.csv');c=pd.read_csv(p3/'VALIDATION.csv')
    assert len(a)==84 and len(b)==126 and len(c)==84
    for x in [a,b,c]:
        assert {1,2}==set(x.cost_multiplier)
        assert {'annual_return','max_drawdown','closed_trades','win_rate','sharpe','calmar','capital_utilization','mean_holding_sessions'}<=set(x.columns)
        assert not x.formal_qualified.any()
    for cooldown in [0,20,40,60,80,100]:
        assert max(json.loads((p1/f'native/c{cooldown}/parity.json').read_text()).values())<1e-5
    for identity in ['5520c6a8f96b','2561e02bb324']:
        assert max(json.loads((p2/f'native/{identity}/parity.json').read_text()).values())<1e-5
    assert max(json.loads((p3/'native/hold60-stop6/PARITY.json').read_text()).values())<1e-5
    for path in [p1/'ROLLING_DEVELOPMENT.json',p2/'ROLLING_DEVELOPMENT.json',p3/'ROLLING_DEVELOPMENT.json',p1/'trade-attribution.csv',p1/'events-action-adjusted.csv',p2/'CROSS_FUND.json',p3/'CROSS_FUND.json',p2/'YEARLY.csv',p3/'YEARLY.csv',p3/'UI_ACCEPTANCE.json']:
        assert path.exists() and path.stat().st_size>0,str(path)
    # Frozen raw market identities must remain unchanged despite source evolution.
    raw=json.loads((p1/'SOURCE_MANIFEST.json').read_text())
    for name,expected in raw.items():
        if '/data-check/' in name or name.endswith('verified_actions.json') or name.endswith('current_signals.csv'):
            assert hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==expected,name
    for root in [p2,p3]:
        for daily in (root/'validation').glob('*/*/cost*/*/daily.csv'):
            d=pd.read_csv(daily)
            assert (d.cash+d.receivable+d.positions_value-d.total_value).abs().max()<1e-5
    p3freeze=json.loads((p3/'CANDIDATE_FREEZE.json').read_text())
    assert not p3freeze['selection_uses_historical_review']
    for field in ['return_candidate','risk_candidate','balanced_candidate']:
        assert p3freeze[field]['label']=='hold_60-stop0.06'
    files=list((ROOT/'scripts').glob('v2_etf_*.py'))+[ROOT/'backend/quantradar2/etf_entry_research.py',ROOT/'backend/quantradar2/etf_exit_research.py',ROOT/'backend/quantradar2/etf_research_view.py',ROOT/'frontend/src/v2/EtfVolumeResearch.tsx',ROOT/'backend/quantradar2/api.py']
    files+=list(p3.glob('*.json'))+list(p3.glob('*.csv'))
    manifest={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files if p.name!='FINAL_AUDIT.json'}
    result=dict(evidence_checks='passed',counts=[84,126,84],native_accounts=9,formal_qualified=False,outcome='No demonstrated stable improvement; retain original and six-percent observation candidate',limitations=['retrospective already-viewed histories','six funds unqualified','conditional rolling/cross-fund validation, not unseen proof'],source_hashes=manifest,remaining=['final local goal commit'])
    (p3/'FINAL_AUDIT.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print('Three-stage evidence audit passed; final commit pending')

if __name__=='__main__':run()
