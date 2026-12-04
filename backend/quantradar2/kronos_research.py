"""Causal, fractional index timing ledger for the Kronos report reproduction.

This is an index diagnostic, not a tradable ETF account. Model inference lives
in a separate environment; this module intentionally does not import torch.
"""
from pathlib import Path
import hashlib
import json
import numpy as np
import pandas as pd


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def validate_bars(frame):
    frame = frame.copy()
    frame['date'] = pd.to_datetime(frame['date']).dt.strftime('%Y-%m-%d')
    if frame.empty or frame.date.tolist() != sorted(set(frame.date)):
        raise ValueError('Bars must be nonempty, unique and ordered')
    fields = ['open', 'high', 'low', 'close', 'volume', 'amount']
    if not np.isfinite(frame[fields].to_numpy(dtype=float)).all():
        raise ValueError('Non-finite market data')
    if (frame[['open', 'high', 'low', 'close']] <= 0).any().any():
        raise ValueError('Non-positive price')
    if ((frame.high < frame[['open', 'close', 'low']].max(axis=1)) |
            (frame.low > frame[['open', 'close', 'high']].min(axis=1))).any():
        raise ValueError('Invalid OHLC ordering')
    if (frame[['volume', 'amount']] < 0).any().any():
        raise ValueError('Negative volume/amount')
    return frame.reset_index(drop=True)


def mature_validation_dates(bars, month):
    """Prior-calendar-month signals whose fifth-day target is known at cutoff."""
    period = pd.Period(month, freq='M')
    cutoff = str(period.start_time.date())
    prior = str((period - 1))
    return [i for i, day in enumerate(bars.date)
            if day.startswith(prior) and i + 5 < len(bars) and bars.date.iloc[i+5] < cutoff]


def prediction_metrics(bars, predictions):
    close = bars.set_index('date').close
    rows = []
    for horizon in range(1, 6):
        block = predictions[predictions.horizon == horizon].copy()
        block['actual'] = block.target_date.map(close)
        block['anchor'] = block.signal_date.map(close)
        block = block.dropna(subset=['actual', 'anchor'])
        if block.empty:
            continue
        predicted_return = block.predicted_close / block.anchor - 1
        actual_return = block.actual / block.anchor - 1
        def correlation(left, right):
            value = left.corr(right, method='spearman') if len(left) > 1 else float('nan')
            return float(value) if np.isfinite(value) else None
        rows.append(dict(horizon=horizon, observations=len(block),
            price_spearman=correlation(block.predicted_close, block.actual),
            price_mae=float(abs(block.predicted_close-block.actual).mean()),
            return_spearman=correlation(predicted_return, actual_return),
            return_mae=float(abs(predicted_return-actual_return).mean()),
            direction_accuracy=float(((predicted_return > 0) == (actual_return > 0)).mean())))
    return rows


def backtest(bars, predictions, start='2025-01-01', end='2025-09-30', cost_bps=0):
    """Prior-close signal -> next open; exit at fifth close (explicit assumption).

    Signals during a position are ignored. No forced liquidation on the last
    date: any remaining position is marked to market and reported as open.
    """
    bars = validate_bars(bars)
    if not np.isfinite(cost_bps) or not 0 <= cost_bps < 10000:
        raise ValueError('Invalid cost')
    if predictions.duplicated(['signal_date', 'horizon']).any():
        raise ValueError('Duplicate predictions')
    index = {day:i for i, day in enumerate(bars.date)}
    fifth = predictions[predictions.horizon == 5].set_index('signal_date')
    for signal, row in fifth.iterrows():
        if signal not in index or index[signal]+5 >= len(bars) or bars.date.iloc[index[signal]+5] != row.target_date:
            raise ValueError('Prediction horizon does not match observed sessions')
        if not np.isfinite(row.predicted_close) or row.predicted_close <= 0:
            raise ValueError('Invalid prediction')
    cash, units, age, entry, prior_nav = 1., 0., 0, None, 1.
    daily, trades, fills = [], [], []
    cost = cost_bps / 10000
    first = bars[(bars.date >= start)&(bars.date <= end)].index
    if len(first) == 0:
        raise ValueError('Empty evaluation period')
    benchmark_anchor = float(bars.iloc[first[0]-1].close if first[0] > 0 else bars.iloc[first[0]].open)
    for i in first:
        bar = bars.iloc[i]
        signal = bars.iloc[i-1] if i > 0 else None
        signal_date = signal.date if signal is not None else None
        signal_return = None
        if signal_date in fifth.index:
            signal_return = float(fifth.loc[signal_date].predicted_close / signal.close - 1)
        if not units and signal_return is not None and signal_return > .005:
            before = cash
            units = cash / (bar.open * (1+cost))
            fee = units*bar.open*cost
            cash = 0.
            age = 0
            entry = dict(signal_date=signal_date, entry_date=bar.date, entry_price=float(bar.open),
                         entry_units=float(units), entry_nav=before, entry_fee=float(fee), signal_return=signal_return)
            fills.append(dict(date=bar.date, phase='open', side='buy', price=float(bar.open), units=float(units), fee=float(fee), signal_date=signal_date))
        held = bool(units)
        if held:
            age += 1
        if units and age == 5:
            fee = units*bar.close*cost
            cash = units*bar.close-fee
            fills.append(dict(date=bar.date, phase='close', side='sell', price=float(bar.close), units=float(units), fee=float(fee), signal_date=entry['signal_date']))
            trades.append(dict(**entry, exit_date=bar.date, exit_price=float(bar.close), exit_fee=float(fee),
                               holding_sessions=age, net_return=float(cash/entry['entry_nav']-1)))
            units, age, entry = 0., 0, None
        nav = cash + units*bar.close
        daily.append(dict(date=bar.date, nav=float(nav), cash=float(cash), units=float(units),
                          position_held=int(held), holding_age=age, daily_return=float(nav/prior_nav-1),
                          benchmark=float(bar.close/benchmark_anchor), signal_return=signal_return))
        prior_nav = nav
    frame = pd.DataFrame(daily)
    path = np.r_[1., frame.nav.to_numpy()]
    summary = dict(total_return=float(path[-1]-1), annual_return=float(path[-1]**(250/len(frame))-1),
                   max_drawdown=float(-(path/np.maximum.accumulate(path)-1).min()),
                   benchmark_return=float(frame.benchmark.iloc[-1]-1), closed_trades=len(trades),
                   exposure=float(frame.position_held.mean()), cost_bps_each_side=cost_bps,
                   open_position=entry, sessions=len(frame))
    summary['excess_return'] = summary['total_return']-summary['benchmark_return']
    return dict(summary=summary, daily=daily, trades=trades, fills=fills)


def research_view(directory):
    root = Path(directory)
    path = root/'result.json'
    result = json.loads(path.read_text(encoding='utf-8')) if path.exists() else dict(status='not_run', variants=[])
    progress = root/'progress.json'
    if progress.exists():
        result['progress'] = json.loads(progress.read_text(encoding='utf-8'))
    return result
