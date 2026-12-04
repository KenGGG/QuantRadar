import pandas as pd
import pytest
from quantradar2.hmm_accounts import fractional_book


def test_signed_long_short_book_and_rebalance_fees_are_self_financing():
    prices=pd.DataFrame({'long':[10.,12.,12.],'short':[10.,9.,9.]},index=['d1','d2','d3'])
    targets={'d1':pd.Series({'long':1.,'short':-1.}),'d3':pd.Series(dtype=float)}
    ledger,trades=fractional_book(prices,targets,cost=.002,capital=100000)
    initial=100000/1.004
    assert ledger.equity_cny.iloc[0]==pytest.approx(initial)
    assert ledger.equity_cny.iloc[1]==pytest.approx(initial*1.3)
    sale_fee=initial*(1.2+.9)*.002
    assert ledger.equity_cny.iloc[-1]==pytest.approx(initial*1.3-sale_fee)
    assert ledger.net_market_value_cny.iloc[-1]==pytest.approx(0)
    assert trades.fee.sum()==pytest.approx(ledger.cumulative_fee_cny.iloc[-1])


def test_missing_unheld_prices_do_not_create_positions_or_hide_missing_held_price():
    prices=pd.DataFrame({'A':[10.,11.],'B':[float('nan')]*2},index=['d1','d2'])
    ledger,_=fractional_book(prices,{'d1':pd.Series({'A':1.})})
    assert ledger.nav.iloc[-1]==pytest.approx(1.1)
    prices.loc['d2','A']=float('nan')
    with pytest.raises(ValueError,match='held valuation'):
        fractional_book(prices,{'d1':pd.Series({'A':1.})})
