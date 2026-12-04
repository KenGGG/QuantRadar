import json
import pandas as pd
from quantradar2.etf_research_view import phase1_view
from quantradar2.etf_research_view import account_view
import pytest


def test_missing_artifacts_never_look_successful(tmp_path):
    view=phase1_view(tmp_path)
    assert view['status']=='not_run' and not view['accepted']


def test_actual_unaccepted_accounts_and_curve_are_preserved(tmp_path):
    (tmp_path/'ACCEPTANCE.json').write_text(json.dumps({'phase1_accepted':False,'pending':['model']}))
    pd.DataFrame([dict(symbol='510500.XSHG',cooldown=60,cost_multiplier=1,sharpe=None)]).to_csv(tmp_path/'accounts.csv',index=False)
    p=tmp_path/'c60-cost1/510500.XSHG';p.mkdir(parents=True)
    pd.DataFrame([dict(date='2020-01-02',total_value=500000)]).to_csv(p/'daily.csv',index=False)
    pd.DataFrame([dict(entry_date='2020-01-02',exit_date='2020-01-03',net_profit=-10.)]).to_csv(p/'closed_trades.csv',index=False)
    (tmp_path/'first-nav-divergence.json').write_text(json.dumps([dict(symbol='510500.XSHG',first_nav_divergence='2020-01-02')]))
    (tmp_path/'REPORT.md').write_text('Pending',encoding='utf-8')
    view=phase1_view(tmp_path)
    assert not view['accepted'] and view['status']=='incomplete'
    assert view['accounts'][0]['sharpe'] is None
    assert view['curves'][0]['points'][0]['total_value']==500000
    assert view['model_feedback']=='unavailable'
    assert view['trades'][0]['net_profit']==-10
    assert view['trades'][0]['cooldown']==60
    assert view['first_divergences'][0]['first_nav_divergence']=='2020-01-02'


def test_account_view_only_resolves_registered_accounts(tmp_path):
    root=tmp_path/'etf-entry-phase2';root.mkdir()
    pd.DataFrame([dict(config_key='abc',period='full',cost_multiplier=1,symbol='510500.XSHG')]).to_csv(root/'VALIDATION.csv',index=False)
    target=root/'validation/abc/full/cost1/510500.XSHG';target.mkdir(parents=True)
    pd.DataFrame([dict(date='2020-01-02',total_value=500000)]).to_csv(target/'daily.csv',index=False)
    pd.DataFrame([dict(date='2020-01-02',quantity=100,price=5,fee=5)]).to_csv(target/'fills.csv',index=False)
    view=account_view(tmp_path/'etf-cooldown-phase1',2,'abc','full',1,'510500.XSHG')
    assert view['fills'][0]['quantity']==100
    assert view['daily'][0]['total_value']==500000
    with pytest.raises(ValueError):
        account_view(tmp_path/'etf-cooldown-phase1',2,'../abc','full',1,'510500.XSHG')
