"""Auditable fractional theoretical books for paper1's published hedge tests.

These use normalized economic price units and close-time rebalancing, not native
executable shares. Native QMT-backed trading accounts must be labeled separately.
"""
from __future__ import annotations
import numpy as np
import pandas as pd


def fractional_book(prices: pd.DataFrame, targets: dict, *, cost=0., capital=100000.):
    """Self-financing cash plus signed units; fee includes purchases and sales.

    The target weights are signed market exposures relative to post-fee NAV.
    A long-short book has gross2/net0 and keeps short-sale proceeds as cash.
    No borrow fee, margin interest or real-market execution eligibility is implied.
    """
    if prices.index.has_duplicates or not prices.index.is_monotonic_increasing:
        raise ValueError('Prices must have unique ordered dates')
    if not 0<=cost<.1 or capital<=0:raise ValueError('Invalid account settings')
    n=len(prices.columns);units=np.zeros(n);cash=float(capital)
    records=[];trades=[];cumulative_fee=0.
    for day,row in prices.iterrows():
        p=row.to_numpy(dtype=float)
        held=units!=0
        if not np.isfinite(p[held]).all() or (p[held]<=0).any():
            raise ValueError('Missing held valuation on '+str(day))
        values=np.where(held,units*np.nan_to_num(p),0.)
        before=cash+values.sum();fee=0.;turnover=0.
        if before<=0:raise ValueError('Theoretical book insolvency on '+str(day))
        if day in targets:
            target=targets[day].reindex(prices.columns).fillna(0.).to_numpy(dtype=float)
            active=target!=0
            if not np.isfinite(p[active]).all() or (p[active]<=0).any():
                raise ValueError('Missing target price on '+str(day))
            # Solve post-fee NAV, rather than overspending by charging a fee
            # after weights have already consumed all available net equity.
            if cost:
                lower,upper=0.,before
                for _ in range(64):
                    nav=(lower+upper)/2
                    needed=nav+cost*np.abs(nav*target-values).sum()
                    if needed>before:upper=nav
                    else:lower=nav
                after=(lower+upper)/2
            else:after=before
            notionals=after*target-values
            fee=cost*np.abs(notionals).sum();turnover=np.abs(notionals).sum()/before
            safe=np.where(active|held,p,1.)
            change=np.divide(notionals,safe)
            for i in np.flatnonzero(np.abs(notionals)>1e-8):
                trades.append({'date':day,'symbol':prices.columns[i],'price':p[i],
                    'unit_change':change[i],'notional':notionals[i],'fee':cost*abs(notionals[i])})
            cash-=notionals.sum()+fee;units+=change;cumulative_fee+=fee
        market=np.where(units!=0,units*np.nan_to_num(p),0.).sum()
        equity=cash+market
        if not np.isfinite(equity) or abs(equity-(before-fee))>1e-6:
            raise ValueError('Cash/unit identity failed on '+str(day))
        records.append({'date':day,'cash_cny':cash,'net_market_value_cny':market,'equity_cny':equity,
            'nav':equity/capital,'fee_cny':fee,'cumulative_fee_cny':cumulative_fee,
            'turnover_one_way_sum':turnover,'holdings':int(np.count_nonzero(units))})
    return pd.DataFrame(records),pd.DataFrame(trades)


def account_metrics(ledger,capital=100000.):
    nav=ledger.nav.to_numpy(dtype=float)
    previous=np.r_[1.,nav[:-1]];ret=nav/previous-1
    high=np.maximum.accumulate(np.r_[1.,nav])[1:]
    volatility=float(np.std(ret,ddof=1)*np.sqrt(250)) if len(ret)>1 else None
    ann=float(nav[-1]**(250/len(nav))-1)
    return {'return_pct':float((nav[-1]-1)*100),'annual_pct':ann*100,
        'drawdown_pct':float((nav/high-1).min()*100),'volatility_pct':volatility*100 if volatility is not None else None,
        'information_ratio':ann/volatility if volatility else None,
        'fees_cny':float(ledger.cumulative_fee_cny.iloc[-1]),'ending_cny':float(ledger.equity_cny.iloc[-1]),
        'annualization':'250 sessions, compound; information_ratio field is annual return divided by daily-return volatility',
        'execution':'theoretical normalized economic units at signal close; not native executable shares'}
