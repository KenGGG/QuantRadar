"""Fixed-entry non-overlapping ETF diagnostic accounts; no live execution.

Six funds use unqualified saved QMT actions. Unknown dividend payment dates
remain receivables throughout, never become spendable cash. These are diagnostic
accounts, not certified financial backtests or seven simultaneously funded accounts.
"""
import math

import numpy as np
import pandas as pd


def exit_reason(rule, age, wealth, previous_peak, nohigh, close, ma, stall, stop=.08):
    family, number = rule.split('_')
    number = float(number)
    if family == 'hold' and age >= int(number):
        return 'expiry'
    if stop is not None and wealth <= 1-stop:
        return 'initial_stop'
    if family == 'profit' and wealth >= 1+number:
        return 'profit'
    if family == 'trail' and wealth <= previous_peak*(1-number):
        return 'trailing'
    if family == 'ma' and close < ma:
        return 'moving_average'
    if family == 'nohigh' and nohigh >= int(number) and wealth <= previous_peak:
        return 'no_new_high'
    if family == 'stall' and stall:
        return 'volume_stall'
    return None


def simulate(frame, actions, entry_dates, calendar, start, end, rule, stop=.08,
             initial_cash=500000., costs=1., valuation_gaps=()):
    """Close-confirm/next-open exits; expiry closes; open inventory marked at end.

    Earliest signals and all candidate entries are supplied, never resampled by
    the strategy. No pyramiding or same-open re-entry after a pending exit.
    """
    f = frame.copy().sort_index()
    factor = pd.Series(1., index=f.index)
    byday = {}
    for action in actions:
        byday.setdefault(action['date'], []).append(action)
        if action['date'] in factor.index:
            factor.loc[action['date']] *= float(action['qmt_dr'])
    technical = f.close*factor.cumprod()
    previous_technical = technical.shift(1)
    family, value = rule.split('_')
    ma = technical.rolling(int(float(value)) if family == 'ma' else 20).mean()
    ratio = f.amount / f.amount.shift(1).rolling(20).mean()
    sessions = {day: i for i, day in enumerate(calendar)}
    wanted = set(entry_dates)
    cash = float(initial_cash)
    shares = 0
    receivables = []
    trades, daily, event_log = [], [], []
    entered, entry_index, notional, income, peak, peak_index = None, None, 0., 0., 1., None
    pending = None
    close_peak = None
    fees = 0.
    entry_fee = 0.
    fills = []

    def execution_price(price, buy):
        # BulletTrade FixedSlippage(value=.001) applies half on each side,
        # then the application's JoinQuant compatibility np.round semantics.
        slipped = price+(.0005 if buy else -.0005)*costs
        return float(np.round(slipped, 3))

    def sell(day, price, reason, time):
        nonlocal cash, shares, fees, pending
        price = execution_price(price, False)
        fee = max(5.*costs, shares*price*.0003*costs)
        cash += shares*price-fee
        fees += fee
        fills.append(dict(date=day, time=time, quantity=-shares, price=price, fee=fee))
        trades.append(dict(entry_date=entered, exit_date=day, reason=reason,
                           holding_sessions=sessions[day]-entry_index+1,
                           net_profit=shares*price-fee+income-notional-entry_fee,
                           net_return=(shares*price-fee+income)/(notional+entry_fee)-1))
        shares = 0
        pending = None

    for day in calendar:
        if day < start or day > end:
            continue
        if day not in f.index:
            # Pre-listing is allowed; missing data during a holding is not.
            if day in valuation_gaps:
                # Explicit diagnostic mark only. Never synthesize an executable
                # bar, make a close decision or consume a pending order here.
                if byday.get(day):
                    raise ValueError('Unresolved action on missing valuation date')
                previous = float(f.loc[f.index < day].iloc[-1].close)
                dividend = sum(r['amount'] for r in receivables)
                daily.append(dict(date=day, cash=cash, receivable=dividend, shares=shares,
                    positions_value=shares*previous, total_value=cash+dividend+shares*previous))
                continue
            if shares or day >= f.index[0]:
                raise ValueError('Missing held-market session: '+day)
            daily.append(dict(date=day, cash=cash, receivable=sum(r['amount'] for r in receivables),
                              shares=0, positions_value=0., total_value=cash+sum(r['amount'] for r in receivables)))
            continue
        row = f.loc[day]
        due = [r for r in receivables if r['payment_date'] and r['payment_date'] <= day]
        for item in due:
            cash += item['amount']
            receivables.remove(item)
            event_log.append(dict(date=day, kind='payment', amount=item['amount']))
        for action in byday.get(day, []):
            if not shares:
                continue
            amount = shares*float(action.get('cash_per_share', 0))
            if amount:
                receivables.append(dict(amount=amount, payment_date=action.get('payment_date')))
                income += amount
                event_log.append(dict(date=day, kind='accrual', amount=amount))
            scale = float(action.get('scale_factor', 1))
            if scale != 1:
                old = shares
                shares = math.ceil(shares*scale-1e-10)
                if close_peak is not None:
                    close_peak /= scale
                event_log.append(dict(date=day, kind='split', quantity=shares-old))
        had_pending = pending is not None
        if shares and pending:
            sell(day, float(row.open), pending, 'open')
        if not shares and not had_pending and day in wanted:
            price = execution_price(float(row.open), True)
            # Native target-value order sizes at the raw reference, then fills
            # at slipped/rounded price and charges commission separately.
            quantity = math.floor(cash*.99/float(row.open)/100)*100
            fee = max(5.*costs, quantity*price*.0003*costs)
            if quantity > 0 and quantity*price+fee <= cash:
                cash -= quantity*price+fee
                shares = quantity
                fees += fee
                entry_fee = fee
                entered, entry_index = day, sessions[day]
                close_peak = None
                notional, income, peak, peak_index = quantity*price, 0., 1., sessions[day]
                fills.append(dict(date=day, time='open', quantity=quantity, price=price, fee=fee))
        if shares:
            wealth = (shares*float(row.close)+income)/notional
            if family == 'ma' and not np.isfinite(ma.loc[day]):
                raise ValueError('Insufficient causal MA history')
            reason = exit_reason(rule, sessions[day]-entry_index+1, wealth, peak,
                sessions[day]-peak_index, float(technical.loc[day]), float(ma.loc[day]),
                bool(ratio.loc[day] >= 1.5 and technical.loc[day] <= previous_technical.loc[day]), stop)
            if family == 'trailclose':
                # Raw highest close, split-adjusted when the split becomes
                # effective. Cash dividends are not a synthetic price gain.
                close_peak = max(float(row.close), close_peak if close_peak is not None else float(row.close))
                if reason is None and row.close <= close_peak*(1-float(value)):
                    reason = 'close_price_trailing'
            if wealth > peak:
                peak_index = sessions[day]
            peak = max(peak, wealth)
            if reason == 'expiry':
                sell(day, float(row.close), reason, 'close')
            elif reason:
                pending = reason
        dividend = sum(r['amount'] for r in receivables)
        daily.append(dict(date=day, cash=cash, receivable=dividend, shares=shares,
            positions_value=shares*float(row.close), total_value=cash+dividend+shares*float(row.close)))
    d = pd.DataFrame(daily)
    if d.empty:
        raise ValueError('Empty evaluation period')
    values = np.r_[initial_cash, d.total_value.to_numpy()]
    returns = pd.Series(values).pct_change().dropna()
    summary = dict(rule=rule, stop=stop, total_return=float(values[-1]/initial_cash-1),
        annual_return=float((values[-1]/initial_cash)**(250/len(d))-1),
        max_drawdown=float((values/np.maximum.accumulate(values)-1).min()),
        buy_fills=sum(r['quantity'] > 0 for r in fills), closed_trades=len(trades),
        skipped_signals=sum(start <= day <= end for day in wanted)-sum(r['quantity'] > 0 for r in fills),
        fees=fees, holding_fraction=float((d.shares > 0).mean()),
        terminal_shares=shares, terminal_receivable=dividend, pending_exit=pending,
        mean_holding_sessions=float(np.mean([r['holding_sessions'] for r in trades])) if trades else None,
        formal_qualified=False)
    summary.update(win_rate=float(np.mean([t['net_profit']>0 for t in trades])) if trades else None,
        sharpe=float(returns.mean()/returns.std(ddof=1)*np.sqrt(250)) if returns.std(ddof=1)>0 else None,
        calmar=summary['annual_return']/abs(summary['max_drawdown']) if summary['max_drawdown'] else None,
        capital_utilization=float((d.positions_value/d.total_value).mean()))
    return summary, d, pd.DataFrame(fills), trades, event_log


def audit(daily, fills, events, initial_cash=500000.):
    """Independent additive reconstruction from fills and action events."""
    changes = pd.DataFrame(0., index=daily.date, columns=['cash', 'receivable', 'shares'])
    for fill in fills.to_dict('records'):
        changes.loc[fill['date'], 'cash'] -= fill['quantity']*fill['price']+fill['fee']
        changes.loc[fill['date'], 'shares'] += fill['quantity']
    for event in events:
        if event['kind'] == 'payment':
            changes.loc[event['date'], 'cash'] += event['amount']
            changes.loc[event['date'], 'receivable'] -= event['amount']
        elif event['kind'] == 'accrual':
            changes.loc[event['date'], 'receivable'] += event['amount']
        elif event['kind'] == 'split':
            changes.loc[event['date'], 'shares'] += event['quantity']
    expected = changes.cumsum()
    expected.cash += initial_cash
    for name in expected:
        assert np.max(abs(expected[name].to_numpy()-daily[name].to_numpy())) < 1e-5, name
    assert np.max(abs(daily.cash+daily.receivable+daily.positions_value-daily.total_value)) < 1e-5
    assert daily.cash.min() >= -1e-5
    return True
