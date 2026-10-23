"""Causal turnover candidates shared by sequential ETF research stages."""
import math


def turnover_signals(frame, cooldown=60, window=20, multiple=2., start='2019-01-01',
                     direction='any', above_ma20=False):
    """Accepted signals anchor cooldown even when an account cannot enter.

    The next observed record is a candidate execution date, not proof of
    tradability. A final-record signal is retained without an entry date.
    """
    if cooldown < 0 or window < 1 or multiple <= 0:
        raise ValueError('Invalid signal parameters')
    if direction not in ('any', 'up', 'down'):
        raise ValueError('Invalid direction')
    if not frame.index.is_unique or not frame.index.is_monotonic_increasing:
        raise ValueError('Expected unique chronological records')
    ratio = frame.amount / frame.amount.shift(1).rolling(window).mean()
    previous = frame.close.shift(1) if direction != 'any' else None
    average = frame.close.rolling(20).mean() if above_ma20 else None
    last = None
    rows = []
    for i, day in enumerate(frame.index):
        value = float(ratio.iloc[i])
        if day < start or not math.isfinite(value) or value < multiple:
            continue
        if direction != 'any':
            change = float(frame.close.iloc[i]-previous.iloc[i])
            if not math.isfinite(change) or (direction == 'up' and change <= 0) or (direction == 'down' and change >= 0):
                continue
        if above_ma20 and (not math.isfinite(float(average.iloc[i])) or frame.close.iloc[i] <= average.iloc[i]):
            continue
        accepted = last is None or i-last > cooldown
        gap = None if last is None else i-last
        if accepted:
            last = i
        rows.append(dict(signal_date=day,
                         entry_date=frame.index[i+1] if i+1 < len(frame) else None,
                         accepted=accepted, ratio=value, gap_from_accepted=gap))
    return rows
