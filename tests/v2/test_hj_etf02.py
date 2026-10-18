import importlib.util
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
import sys
import pytest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'backend'))


def load(name,path):
    spec=importlib.util.spec_from_file_location(name,ROOT/path)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m


strategy=load('hj02strategy','examples/v2/hj_etf02.py')
runner=load('hj02runner','scripts/v2_hj_etf02.py')


def test_trailing_inactive_does_not_stop_on_unconfirmed_profit():
    assert strategy.exit_decision('D',5,.95,1.15,False,60) is None
    assert strategy.exit_decision('D',5,1.05,1.15,True,60)=='trailing_stop'


def test_today_new_peak_cannot_change_todays_barrier():
    # Prior close peak=1.10, today's close 1.03 is above its 1.012 barrier.
    # An intraday high of 1.30 is deliberately absent from the function inputs.
    assert strategy.exit_decision('D',5,1.03,1.10,True,60) is None


def test_versions_have_fixed_distinct_expiry_and_protection():
    assert strategy.exit_decision('A',3,.85,1,False,20) is None
    assert strategy.exit_decision('B',3,.85,1,False,20)=='initial_stop'
    assert strategy.exit_decision('C',3,1.10,1,False,60)=='take_profit'
    assert strategy.exit_decision('A',20,1.03,1.03,False,20)=='expiry'
    assert strategy.exit_decision('E',60,1.03,1.03,False,120) is None


def test_receivable_is_equity_but_not_spendable():
    p=runner.ReceivablePortfolio(available_cash=100.)
    p.receivables=[{'amount':50.,'payment_date':'2026-07-20'}]
    p.update_value()
    assert p.total_value==150. and p.available_cash==100.


def test_dividend_held_as_receivable_then_settled_exactly_once(monkeypatch):
    e=object.__new__(runner.SettlementEngine);p=runner.ReceivablePortfolio(available_cash=100.)
    p.receivables=[];e.events=[]
    e.context=SimpleNamespace(portfolio=p,current_dt=datetime(2026,7,15,9),
        run_params={'extras':{'actions':[{'date':'2026-07-15','payment_date':'2026-07-20'}]}})
    def native_cash(self,**kwargs):
        kwargs['portfolio'].available_cash+=50.;self.events.append({'event_type':'cash','cash_in':50.})
    monkeypatch.setattr(runner.JoinQuantBacktestEngine,'_apply_cash_dividend',native_cash)
    monkeypatch.setattr(runner.JoinQuantBacktestEngine,'_apply_dividends_for_day',lambda *a:None)
    e._apply_cash_dividend(portfolio=p,eff_date=datetime(2026,7,15).date())
    assert p.available_cash==100. and p.total_value==150.
    e._apply_dividends_for_day(datetime(2026,7,17))
    assert p.available_cash==100.
    e._apply_dividends_for_day(datetime(2026,7,20))
    assert p.available_cash==150. and not p.receivables
    e._apply_dividends_for_day(datetime(2026,7,21))
    assert p.available_cash==150. and p.total_value==150.


def test_official_split_uses_ceiling_not_qmt_rounded_factor(monkeypatch):
    e=object.__new__(runner.SettlementEngine);e.events=[]
    pos=SimpleNamespace(total_amount=110900)
    def native_split(self,**kwargs):
        kwargs['pos'].total_amount=round(kwargs['pos'].total_amount*kwargs['split_ratio']);self.events.append({})
    monkeypatch.setattr(runner.JoinQuantBacktestEngine,'_apply_split',native_split)
    e._apply_split(pos=pos,split_ratio=1.14539)
    assert pos.total_amount==127024


def test_rejected_or_partial_exit_retains_intent_without_new_buy():
    calls=[];strategy.order_target=lambda *a:calls.append(a)
    held=SimpleNamespace(total_amount=100)
    ctx=SimpleNamespace(current_dt=datetime(2026,1,6,9,30),sessions=['2026-01-05','2026-01-06'],
        portfolio=SimpleNamespace(positions={strategy.S:held}),exit_pending=True,exit_due_index=1,
        p={'actions':[]},income=0,tracked_dividends=set())
    strategy.on_open(ctx)
    assert calls==[(strategy.S,0)] and ctx.exit_pending


def test_delay_sensitivity_changes_delay_not_the_comparison_horizon():
    cases={c['key']:c for c in runner.case_list()}
    assert cases['B_delay1']['cap']==cases['B']['cap']==20
    assert cases['D_delay1']['cap']==cases['D']['cap']==60
