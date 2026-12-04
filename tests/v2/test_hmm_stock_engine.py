from datetime import datetime,date
from types import SimpleNamespace
import pandas as pd
import pytest
from bullet_trade.core.models import Position,Portfolio
from quantradar2.hmm_stock_engine import HMMStockEngine
from quantradar2.hmm_rights_engine import HMMRightsEngine
from quantradar2.compat_engine import JoinQuantBacktestEngine


def test_native_action_pipeline_on_suspended_day_and_no_duplicate(monkeypatch):
    settings=SimpleNamespace(options={'use_real_price':True,'equity_cash_decimals':None})
    monkeypatch.setattr('quantradar2.compat_engine.get_settings',lambda:settings)
    monkeypatch.setattr('bullet_trade.core.engine.get_settings',lambda:settings)
    monkeypatch.setattr(JoinQuantBacktestEngine,'_is_security_paused_on_date',lambda *a:True)
    engine=object.__new__(HMMStockEngine);symbol='002203.XSHE'
    pos=Position(symbol,total_amount=100,closeable_amount=100,price=10,avg_cost=10,value=1000,buy_time=datetime(2014,9,15))
    portfolio=Portfolio(total_value=2000,available_cash=1000,positions={symbol:pos},positions_value=1000)
    engine.context=SimpleNamespace(portfolio=portfolio,current_dt=datetime(2014,9,18,9))
    engine.events=[];engine._processed_dividend_keys=set();engine._split_price_adjustments={}
    engine._load_corporate_actions=lambda *a,**k:[{'date':date(2014,9,18),'scale_factor':2.,'bonus_pre_tax':.2,'per_base':1,'security_type':'stock'}]
    engine._apply_dividends_for_day(engine.context.current_dt)
    assert pos.total_amount==200
    assert pos.price==pytest.approx(4.9)
    assert portfolio.available_cash==pytest.approx(1016)
    assert portfolio.total_value==pytest.approx(1996) # Only dividend withholding reduces value.
    assert engine._normalize_split_day_close_price(symbol,10)==pytest.approx(4.9)
    engine.context.current_dt=datetime(2014,9,19,9)
    engine._apply_dividends_for_day(engine.context.current_dt)
    assert pos.total_amount==200 and portfolio.available_cash==pytest.approx(1016)
    assert engine._normalize_split_day_close_price(symbol,10)==pytest.approx(4.9)


def test_subscription_survives_sale_of_original_position(monkeypatch):
    monkeypatch.setattr(HMMStockEngine, "_update_positions", lambda self: None)
    symbol = "000589.XSHE"
    engine = object.__new__(HMMRightsEngine)
    engine.rights_issues = ((symbol, "2011-01-10", "2011-01-11", "2011-01-17",
                             "2011-01-19", "2011-01-31", 30, 686),)
    engine.rights_entitlements = {}
    engine.pending_rights = {}
    engine.rights_events = []
    engine.pending_marks = []
    engine.rights_error = None
    engine.frozen_provider = SimpleNamespace(
        _frame=lambda _: pd.DataFrame({"close": [9.0]}, index=["2011-01-19"]))
    portfolio = Portfolio(available_cash=2000, transferable_cash=2000, positions={
        symbol: Position(symbol, total_amount=800, closeable_amount=800, value=8000)})
    engine.context = SimpleNamespace(portfolio=portfolio, current_dt=datetime(2011, 1, 10, 15))
    engine._update_positions()
    engine._process_rights_open("2011-01-11")
    assert portfolio.available_cash == pytest.approx(353.60)
    assert portfolio.locked_cash == pytest.approx(1646.40)
    assert portfolio.positions[symbol].closeable_amount == 800
    del portfolio.positions[symbol]
    engine.context.current_dt = datetime(2011, 1, 19, 15)
    engine._update_positions()
    assert portfolio.locked_cash == pytest.approx(2160)
    assert symbol not in portfolio.positions
    engine.context.current_dt = datetime(2011, 1, 31, 9)
    engine._process_rights_open("2011-01-31")
    assert portfolio.locked_cash == pytest.approx(0)
    assert portfolio.positions[symbol].closeable_amount == 240
    assert portfolio.positions[symbol].avg_cost == pytest.approx(6.86)
    assert portfolio.total_value == pytest.approx(2513.60)
