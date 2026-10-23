"""Causal turnover candidates shared by sequential ETF research stages."""
import math


def turnover_signals(frame, cooldown=60, window=20, multiple=2., start='2019-01-01'):
    """Accepted signals anchor cooldown even when an account cannot enter.

    The next observed record is a candidate execution date, not proof of
    tradability. A final-record signal is retained without an entry date.
    """
    if cooldown < 0 or window < 1 or multiple <= 0:
        raise ValueError('Invalid signal parameters')
    if not frame.index.is_unique or not frame.index.is_monotonic_increasing:
        raise ValueError('Expected unique chronological records')
    ratio = frame.amount / frame.amount.shift(1).rolling(window).mean()
    last = None
    rows = []
    for i, day in enumerate(frame.index):
        value = float(ratio.iloc[i])
        if day < start or not math.isfinite(value) or value < multiple:
            continue
        accepted = last is None or i-last > cooldown
        gap = None if last is None else i-last
        if accepted:
            last = i
        rows.append(dict(signal_date=day,
                         entry_date=frame.index[i+1] if i+1 < len(frame) else None,
                         accepted=accepted, ratio=value, gap_from_accepted=gap))
    return rows
