"""Causal building blocks for report reproduction, not a qualified ETF strategy.

Defaults that are not fully disclosed by the reports are explicit arguments.
Missing data never become a zero flow or a buy signal.
"""
import math

import numpy as np
import pandas as pd


def series(values):
    result = pd.Series(values, copy=True, dtype=float)
    if not result.index.is_unique or not result.index.is_monotonic_increasing:
        raise ValueError('Observations must be unique and ordered')
    if np.isinf(result.to_numpy()).any():
        raise ValueError('Infinite observations')
    return result


def published_asof(frame, decision_at):
    """Latest published vintage per observation, never report-period backfilling."""
    required = {'observation_date', 'available_at', 'security', 'value', 'revision_id'}
    if not required <= set(frame):
        raise ValueError('Missing publication/vintage fields')
    cutoff = pd.Timestamp(decision_at)
    if cutoff.tzinfo is None:
        raise ValueError('Decision timestamp must include timezone')
    for stamp in frame.available_at:
        if pd.Timestamp(stamp).tzinfo is None:
            raise ValueError('Publication timestamp must include timezone')
    data = frame.copy()
    data['available_at'] = pd.to_datetime(data.available_at, utc=True)
    data['observation_date'] = pd.to_datetime(data.observation_date, utc=True)
    if data.duplicated(['security', 'observation_date', 'available_at']).any():
        raise ValueError('Ambiguous publication vintage')
    data = data[(data.available_at <= cutoff) & (data.observation_date <= cutoff)]
    return data.sort_values('available_at').drop_duplicates(
        ['security', 'observation_date'], keep='last')


def etf_net_flow(shares, unit_nav):
    """Report p5: delta comparable shares * same-date unit NAV (CNY).

    Caller must supply split-comparable shares/NAV; no forward filling is done.
    """
    shares, nav = series(shares), series(unit_nav)
    if not shares.index.equals(nav.index):
        raise ValueError('Share and NAV dates must match exactly')
    if (shares.dropna() < 0).any() or (nav.dropna() <= 0).any():
        raise ValueError('Invalid shares or unit NAV')
    return shares.diff() * nav


def rolling_percentile(values, window, include_current=False):
    """Explicit empirical CDF convention; ties receive upper rank.

    Report does not disclose tie/current inclusion; this is an assumption,
    never evidence of exact numerical reproduction.
    """
    x = series(values)
    if type(window) is not int or window < 2:
        raise ValueError('Window must be at least two')
    sample = x if include_current else x.shift(1)
    result = pd.Series(np.nan, index=x.index)
    for i in range(window - 1, len(x)):
        past = sample.iloc[i - window + 1:i + 1]
        if len(past) == window and past.notna().all() and pd.notna(x.iloc[i]):
            result.iloc[i] = float((past <= x.iloc[i]).mean())
    return result


def national_team_timing(ratio, z_window, slope_window=63, ddof=1):
    """BOC p7: median-centered 3y Z-score, followed by 63-observation OLS."""
    x = series(ratio)
    if z_window < 2 or slope_window < 2 or ddof not in (0, 1):
        raise ValueError('Invalid rolling convention')
    if (x.dropna() < 0).any():
        raise ValueError('Negative holding-market-cap ratio')
    std = x.rolling(z_window).std(ddof=ddof).replace(0, np.nan)
    z = (x - x.rolling(z_window).median()) / std
    grid = np.arange(1, slope_window + 1, dtype=float)
    centered = grid - grid.mean()
    slope = z.rolling(slope_window).apply(
        lambda y: np.dot(centered, y) / np.dot(centered, centered), raw=True)
    return pd.DataFrame({'zscore': z, 'slope': slope,
                         'entry_regime': (slope > 0).where(slope.notna())})


def national_team_composite(current_value, previous_value, price_space, entering):
    """BOC p14: cross-sectional equal ranks; higher output is preferred."""
    now, prior, space = map(series, (current_value, previous_value, price_space))
    if not now.index.equals(prior.index) or not now.index.equals(space.index):
        raise ValueError('Factor universes differ')
    if type(entering) is not bool:
        raise ValueError('Known regime required')
    frame = pd.concat([now, prior, space], axis=1)
    valid = frame.notna().all(axis=1)
    first = now - prior if entering else -now
    return ((first.where(valid).rank(method='average', pct=True) +
             space.where(valid).rank(method='average', pct=True)) / 2).where(valid)


def threshold_state(values, upper, lower):
    """Strict boundaries; hold previous state at equality or inside band."""
    x = series(values)
    up = pd.Series(upper, index=x.index, dtype=float)
    lo = pd.Series(lower, index=x.index, dtype=float)
    if (up < lo).any():
        raise ValueError('Upper threshold below lower threshold')
    change = pd.Series(np.nan, index=x.index)
    valid = x.notna() & up.notna() & lo.notna()
    change.loc[valid & (x > up)] = 1.
    change.loc[valid & (x < lo)] = 0.
    # Missing raw observations are unknown, even if a previous state exists.
    return change.ffill().fillna(0.).where(valid)


def default_price_signals(close, ddof=1):
    """Five unambiguous price-only defaults from Huatai p21, subset of 14.

    SMA here is MA10-MA20. No indicator parameter optimization is performed.
    """
    x = series(close)
    if (x.dropna() <= 0).any() or ddof not in (0, 1):
        raise ValueError('Invalid prices/standard deviation convention')
    ma20 = x.rolling(20).mean()
    bbi = sum(x.rolling(n).mean() for n in (3, 6, 12, 24)) / 4
    width = 2 * x.rolling(20).std(ddof=ddof)
    return pd.DataFrame({
        'ROC': threshold_state(x / x.shift(10) - 1, 0, 0),
        'MA': threshold_state(x, ma20, ma20),
        'SMA': threshold_state(x.rolling(10).mean() - ma20, 0, 0),
        'BBI': threshold_state(x, bbi, bbi),
        'BOLL': threshold_state(x, ma20 + width, ma20 - width),
    })


def diagnostic_account(close, signal, annual_days=250, cost_bps=0):
    """Fractional index account: t close signal, t+1 close execution.

    Signal from t-2 earns close[t-1] -> close[t]. This deliberately avoids
    assuming an already observed close can be traded at that same close.
    Not an ETF execution ledger or an assertion of the report's convention.
    """
    x, state = series(close), series(signal)
    if not x.index.equals(state.index) or x.isna().any() or (x <= 0).any():
        raise ValueError('Complete aligned close prices required')
    if not state.dropna().between(0, 1).all() or cost_bps < 0:
        raise ValueError('Long-only state and nonnegative cost required')
    target = state.fillna(0)
    held = target.shift(2, fill_value=0)
    executed = target.shift(1, fill_value=0)
    turnover = (executed - executed.shift(1, fill_value=0)).abs()
    net = (1 + held * x.pct_change().fillna(0)) * (1 - turnover * cost_bps / 1e4) - 1
    nav = (1 + net).cumprod()
    volatility = net.std(ddof=1) * math.sqrt(annual_days)
    annual = nav.iloc[-1] ** (annual_days / len(nav)) - 1
    summary = dict(annual_return=float(annual), total_return=float(nav.iloc[-1] - 1),
                   volatility=float(volatility), sharpe=float(annual / volatility) if volatility else None,
                   max_drawdown=float((1 - nav / nav.cummax().clip(lower=1)).max()),
                   turnover=float(turnover.sum()), observations=len(nav),
                   annual_days=annual_days, risk_free=0, cost_bps=cost_bps,
                   execution='next-close; fractional index; not ETF execution')
    ledger = pd.DataFrame(dict(close=x, signal=state, held_weight=held,
                               executed_weight=executed, turnover=turnover,
                               net_return=net, nav=nav))
    return summary, ledger
