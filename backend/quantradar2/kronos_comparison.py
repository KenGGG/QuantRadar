"""Same-snapshot Kronos comparison, with fixed rules and no model imports."""
import math

import numpy as np
import pandas as pd

from .policy_flow import capitalized_diagnostic_account, default_price_signals

CONFIG = dict(lookback=250, T=.6, top_p=.9, sample_count=10)
SEED = 20251011


def signals_from_sampler(bars, sampler, progress=None, threshold=.005):
    """Predict only when flat; next-close entry, exit at forecast's fifth close.

    All rules fixed before results. Skipped in-position forecasts do not affect
    trading, since those signals would be ignored. The sampler receives only
    the current index and must enforce its own causal input identity.
    """
    state = pd.Series(0., index=bars.index)
    decisions, predictions = [], []
    i = CONFIG['lookback'] - 1
    while i + 5 < len(bars):
        rows = sampler(i)
        fifth = next(row for row in rows if row['horizon'] == 5)
        if fifth['signal_date'] != bars.date.iloc[i] or fifth['target_date'] != bars.date.iloc[i+5]:
            raise ValueError('Forecast dates do not match frozen calendar')
        value = float(fifth['predicted_close']) / float(bars.close.iloc[i]) - 1
        if not math.isfinite(value):
            raise ValueError('Non-finite forecast return')
        enter = value > threshold
        decisions.append(dict(signal_date=bars.date.iloc[i], index=i,
            predicted_return=value, enter=enter, entry_date=bars.date.iloc[i+1] if enter else None,
            exit_date=bars.date.iloc[i+5] if enter else None))
        predictions.extend(rows)
        if enter:
            # target at i executes i+1; target zero at i+4 exits i+5.
            state.iloc[i:i+4] = 1.
        if progress:
            progress(index=i, total_rows=len(bars), forecasts=len(decisions),
                     last_signal=bars.date.iloc[i], entered=enter)
        i += 5 if enter else 1
    return state, pd.DataFrame(decisions), pd.DataFrame(predictions)


def common_accounts(bars, kronos_state, initial_cash=100000.):
    start = CONFIG['lookback'] - 1
    close = bars.close.iloc[start:]
    controls = default_price_signals(bars.close)
    states = dict(KRONOS=kronos_state.iloc[start:], MA20=controls.MA.iloc[start:],
                  BUY_HOLD=pd.Series(1., index=close.index))
    output = []
    for name, state in states.items():
        for bps in (0, 20):
            summary, ledger = capitalized_diagnostic_account(close, state,
                initial_cash=initial_cash, cost_bps=bps)
            ledger.insert(0, 'date', bars.date.iloc[start:].to_numpy())
            summary.update(strategy=name, start=bars.date.iloc[start], end=bars.date.iloc[-1])
            output.append((summary, ledger))
    return output
