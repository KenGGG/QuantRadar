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


def default_technical_signals(frame, *, macd_dea, cci_deviation, kdj_seed=50., ddof=1):
    """All 14 Huatai defaults, projected to long/cash for diagnostics.

    Caller must name ambiguous DEA/CCI conventions. EMA uses adjust=False,
    first-observation initialization, full-window warmup. KDJ starts at the
    declared seed; a zero high-low range uses RSV=50. These are local
    assumptions, not evidence that the author's hidden implementation agrees.
    CCI uses close as TP, as the report explicitly states on p13.
    """
    if macd_dea not in {'sma', 'ema'} or cci_deviation not in {'absolute', 'printed_signed'}:
        raise ValueError('Explicit DEA and CCI conventions required')
    if not math.isfinite(kdj_seed) or not 0 <= kdj_seed <= 100:
        raise ValueError('KDJ seed must be in [0,100]')
    if not {'close', 'high', 'low'} <= set(frame):
        raise ValueError('OHLC fields required')
    x, high, low = (series(frame[name]) for name in ('close', 'high', 'low'))
    if frame[['close', 'high', 'low']].isna().any().any() or (low <= 0).any():
        raise ValueError('Complete positive OHLC required')
    if ((high < x) | (low > x) | (high < low)).any():
        raise ValueError('Inconsistent OHLC')
    signals = default_price_signals(x, ddof)

    def ema(values, n):
        return values.ewm(span=n, adjust=False, min_periods=n).mean()

    def events(buy, sell, valid):
        changes = pd.Series(np.nan, index=x.index)
        changes.loc[valid & buy] = 1.
        changes.loc[valid & sell] = 0.
        return changes.ffill().fillna(0).where(valid)

    # p19: upper-band entry, middle-band exit; -1 signals project to cash.
    mean = x.rolling(20).mean()
    upper = mean + 2 * x.rolling(20).std(ddof=ddof)
    signals['Aberration'] = threshold_state(x, upper, mean)
    bias = (x / x.rolling(10).mean() - 1) * 100
    signals['BIAS'] = threshold_state(bias, 20, -20)

    dif = ema(x, 12) - ema(x, 26)
    dea = dif.rolling(9).mean() if macd_dea == 'sma' else ema(dif, 9)
    signals['MACD'] = threshold_state(2 * (dif - dea), 0, 0)
    triple = ema(ema(ema(x, 12), 12), 12)
    trix = (triple / triple.shift(1) - 1) * 100
    signals['TRIX'] = threshold_state(trix, trix.rolling(9).mean(), trix.rolling(9).mean())

    dma = x.rolling(10).mean() - x.rolling(50).mean()
    ama = dma.rolling(10).mean()
    signals['DMA'] = events((dma > 0) & (ama > 0) & (dma.diff() > 0) & (ama.diff() > 0),
                            (dma < 0) & (ama < 0) & (dma.diff() < 0) & (ama.diff() < 0),
                            dma.notna() & ama.notna() & ama.shift(1).notna())

    delta = x.diff()
    up6 = delta.clip(lower=0).rolling(6).sum()
    down6 = (-delta.clip(upper=0)).rolling(6).sum()
    rsi = 100 * up6 / (up6 + down6).replace(0, np.nan)
    signals['RSI'] = threshold_state(rsi, 80, 20)
    up12 = delta.clip(lower=0).rolling(12).sum()
    down12 = (-delta.clip(upper=0)).rolling(12).sum()
    cmo = 100 * (up12 - down12) / (up12 + down12).replace(0, np.nan)
    signals['CMO'] = threshold_state(cmo, 0, 0)

    floor, ceiling = low.rolling(9).min(), high.rolling(9).max()
    span = ceiling - floor
    rsv = 100 * (x - floor) / span.replace(0, np.nan)
    rsv = rsv.mask(span == 0, 50.)
    k, d = pd.Series(np.nan, index=x.index), pd.Series(np.nan, index=x.index)
    previous_k = previous_d = float(kdj_seed)
    for i, value in enumerate(rsv):
        if pd.notna(value):
            previous_k = previous_k * 2 / 3 + value / 3
            previous_d = previous_d * 2 / 3 + previous_k / 3
            k.iloc[i], d.iloc[i] = previous_k, previous_d
    signals['KDJ'] = threshold_state(k - d, 0, 0)

    ma = x.rolling(14).mean()
    if cci_deviation == 'absolute':
        md = x.rolling(14).apply(lambda y: np.abs(y - y.mean()).mean(), raw=True)
    else:
        # One reading of p13: each historical MA_t minus TP_t is averaged.
        # Holding today's MA fixed across TP history instead gives identically
        # zero MD; the printing does not resolve this ambiguity.
        md = (ma - x).rolling(14).mean()
    cci = (x - ma) / (.015 * md.replace(0, np.nan))
    buy = pd.Series(False, index=x.index)
    sell = buy.copy()
    for level in (-100, 100):
        buy |= (cci > level) & (cci.shift(1) <= level)
        sell |= (cci < level) & (cci.shift(1) >= level)
    signals['CCI'] = events(buy, sell, cci.notna() & cci.shift(1).notna())
    return signals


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


def capitalized_diagnostic_account(close, signal, *, initial_cash=100000., cost_bps=0):
    """CNY cash/units for a binary fractional-index diagnostic, not ETF fills."""
    if type(initial_cash) not in (int, float) or not math.isfinite(initial_cash) or not 0 < initial_cash <= 1e12:
        raise ValueError('Initial cash must be finite and positive')
    if not series(signal).dropna().isin([0., 1.]).all():
        raise ValueError('Capitalized diagnostic requires binary long/cash signals')
    summary, ledger = diagnostic_account(close, signal, cost_bps=cost_bps)
    ledger['equity_cny'] = initial_cash * ledger.nav
    ledger['market_value_cny'] = ledger.equity_cny * ledger.executed_weight
    ledger['cash_cny'] = ledger.equity_cny - ledger.market_value_cny
    ledger['units'] = ledger.market_value_cny / ledger.close
    pre_fee_equity = (initial_cash * ledger.nav.shift(1, fill_value=1) *
                     (1 + ledger.held_weight * ledger.close.pct_change().fillna(0)))
    ledger['fee_cny'] = pre_fee_equity * ledger.turnover * cost_bps / 1e4
    summary.update(initial_cash=float(initial_cash), final_equity=float(ledger.equity_cny.iloc[-1]),
                   profit_cny=float(ledger.equity_cny.iloc[-1] - initial_cash),
                   total_fees_cny=float(ledger.fee_cny.sum()),
                   currency='CNY', integer_lots=False, minimum_commission_applied=False)
    return summary, ledger
