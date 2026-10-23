"""Local phase-one evidence audit, with explicit incomplete gates."""
import json
from pathlib import Path
import numpy as np
import pandas as pd
from v2_etf_cooldown_research import OUT,POOL,ROOT,digest

def run():
    signals=pd.read_csv(OUT/'signals.csv');accounts=pd.read_csv(OUT/'accounts.csv')
    assert len(accounts)==84
    assert signals.groupby('cooldown').size().nunique()==1
    assert set(signals.cooldown)=={0,20,40,60,80,100}
    for c in [0,20,40,60,80,100]:
        native=json.loads((OUT/f'native/c{c}/parity.json').read_text())
        assert max(native.values())<1e-5
        for symbol in POOL:
            a=signals[(signals.symbol==symbol)&(signals.cooldown==c)]
            assert a.signal_date.is_unique
            for costs in [1,2]:
                path=OUT/f'c{c}-cost{costs}'/symbol
                d=pd.read_csv(path/'daily.csv'); t=pd.read_csv(path/'closed_trades.csv')
                assert np.max(abs(d.cash+d.receivable+d.positions_value-d.total_value))<1e-5
                assert (t.holding_sessions>0).all()
                row=accounts[(accounts.symbol==symbol)&(accounts.cooldown==c)&(accounts.cost_multiplier==costs)].iloc[0]
                assert abs(row.win_rate-(t.net_profit>0).mean())<1e-10
    e=pd.read_csv(OUT/'events-action-adjusted.csv')
    assert (e.exit_date>e.entry_date).all()
    assert (e.query("period=='development'").exit_date<='2022-12-30').all()
    sources=[p for p in (ROOT/'scripts').glob('v2_etf_cooldown*.py')]
    sources+=[ROOT/'backend/quantradar2/etf_exit_research.py',
              ROOT/'backend/quantradar2/etf_entry_research.py',
              ROOT/'tests/v2/test_etf_entry_research.py']
    sources+=list((ROOT/'docs/research/hj-seven-holding-study/data-check').glob('*.json'))
    sources+=[ROOT/'docs/research/hj-seven-holding-study/current_signals.csv',ROOT/'docs/research/hj-etf-02/verified_actions.json']
    (OUT/'SOURCE_MANIFEST.json').write_text(json.dumps({str(p.relative_to(ROOT)):digest(p) for p in sources},indent=2),encoding='utf-8')
    response_path=OUT/'models/phase1-review/response.json'
    feedback=json.loads(response_path.read_text(encoding='utf-8')) if response_path.exists() else None
    pending=['final mechanism report and acceptance','goal commit']
    if feedback is None:
        pending.insert(0,'authorized real model feedback')
    review_path=OUT/'PHASE1_REVIEW.json'
    review=json.loads(review_path.read_text(encoding='utf-8')) if review_path.exists() else {}
    accepted=bool(review.get('accepted') and feedback and (OUT/'BASELINE_DECISION.json').exists()
                  and (OUT/'ROLLING_DEVELOPMENT.json').exists())
    if accepted:
        pending=[]
    evidence=dict(local_checks='passed',diagnostic_accounts=84,native_accounts=6,
        formal_qualified=False,phase1_accepted=accepted,pending=pending,
        model_feedback_session=feedback.get('session_id') if feedback else None)
    (OUT/'ACCEPTANCE.json').write_text(json.dumps(evidence,indent=2),encoding='utf-8')
    print(json.dumps(evidence))

if __name__=='__main__':run()
