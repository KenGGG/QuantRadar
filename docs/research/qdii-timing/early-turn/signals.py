"""Deterministic close-observable hypotheses for early cycle capture.

Research labels are intentionally absent from this module. The market state is
long or cash. First eligible entry opens the sleeve, and the next eligible exit
closes it. A rule can only change state once per close.
"""
import numpy as np
import pandas as pd


def seeds():
    """Diverse entry and exit pairs, with medium-speed controls."""
    return [
        "trend+breakdown",
        "trend+trail12",
        "trend+distribution",
        "rebound+breakdown",
        "rebound+trail12",
        "rebound+distribution",
        "cooldown+breakdown",
        "cooldown+trail12",
        "cooldown+distribution",
        "breakout+breakdown",
        "breakout+trail12",
        "breakout+distribution",
    ]


def mutate(spec):
    """Generate structural remedies from the development winner.

    Entry confirmation addresses false rebounds, and alternate exits test
    whether combining price and deterioration triggers protects a late trend.
    The search can revisit the faster/later trigger separately.
    """
    if "+" not in spec:
        return []
    entry, exit_rule = spec.split("+")
    options = [
        ("cooldown", exit_rule),
        ("rebound_fast", exit_rule),
        ("rebound_confirm", exit_rule),
        ("cooldown_confirm", exit_rule),
        (entry, "hybrid"),
        (entry, "hybrid_confirm"),
        (entry, "trail8"),
        (entry, "trail16"),
    ]
    return sorted({f"{a}+{b}" for a, b in options} - {spec})


def bear_target(close, threshold=0.20):
    """Track the extrema observable since each 20% confirmation."""
    values = close.to_numpy()
    result = np.ones(len(values), dtype=float)
    if len(values) == 0:
        return pd.Series(result, index=close.index)
    active = True
    extreme = values[0]
    for i, p in enumerate(values[1:], 1):
        if active:
            extreme = max(extreme, p)
            if (p - extreme) / extreme <= -threshold:
                active, extreme = False, p
        else:
            extreme = min(extreme, p)
            if (p - extreme) / extreme >= threshold:
                active, extreme = True, p
        result[i] = active
    return pd.Series(result, index=close.index)


def monthly_target(close, complete_through=None):
    """Use one final observed close per completed US calendar month.

    The data snapshot certifies historical month ends via the first date of a
    later observed month. For the trailing month the caller can supply its
    independently verified final session date to expose that close immediately.
    """
    if close.empty:
        return close.astype(float)
    months = close.index.to_period("M")
    last = close.groupby(months).tail(1)
    if complete_through is None or last.index[-1] > pd.Timestamp(complete_through):
        last = last.iloc[:-1]
    return bear_target(last).reindex(close.index).ffill().fillna(1.0)


def target(close, spec, complete_through=None):
    """Map a fixed hypothesis to daily post-close target weights."""
    if spec == "hold":
        return pd.Series(1.0, index=close.index)
    if spec == "hold50":
        return pd.Series(0.5, index=close.index)
    if spec == "daily20":
        return bear_target(close)
    if spec == "monthly20":
        return monthly_target(close, complete_through)

    entry, exit_rule = spec.split("+")
    ma20 = close.rolling(20).mean()
    ma50 = close.rolling(50).mean()
    ma200 = close.rolling(200).mean()
    short_low = close.rolling(63).min()
    recovered = close / short_low - 1
    vol10 = close.pct_change().rolling(10).std()
    vol30 = close.pct_change().rolling(30).std()

    # Rebounds may be false starts while the broader downtrend persists.
    # Requiring a broken short trend or cooling volatility tests that risk.
    rebound = (recovered >= .08) & (close > ma20)
    cooling = rebound & (vol10 <= vol30) & (ma20 > ma20.shift(5))
    confirmed = rebound & (close > ma50) & (close > close.shift(10))
    entries = {
        "trend": (close > ma50) & (ma50 > ma50.shift(10)),
        "rebound": rebound,
        "rebound_fast": (recovered >= .05) & (close > ma20),
        "rebound_confirm": confirmed,
        "cooldown": cooling,
        "cooldown_confirm": cooling & confirmed,
        "breakout": (close >= close.shift(1).rolling(40).max()) & (close > ma200),
    }

    # Distribution is an observable rollover proxy, not a future peak label.
    distribution = ((close < ma20) & (ma20 < ma20.shift(5))
                    & (close / close.rolling(63).max() <= .94))
    breakdown = close < ma50
    hybrid = distribution | (close < ma200)
    exits = {
        "breakdown": breakdown,
        "distribution": distribution,
        "hybrid": hybrid,
        "hybrid_confirm": hybrid & hybrid.shift(fill_value=False),
    }
    stop = int(exit_rule[5:]) / 100 if exit_rule.startswith("trail") else None
    exit_ready = exits[exit_rule] if stop is None else pd.Series(False, index=close.index)
    active = False
    peak = 0.0
    result = np.zeros(len(close), dtype=float)
    for i, (p, enter, leave) in enumerate(zip(close, entries[entry], exit_ready, strict=True)):
        if active:
            peak = max(peak, p)
            if leave or (stop is not None and p / peak <= 1 - stop):
                active = False
        elif enter:
            active, peak = True, p
        result[i] = active
    return pd.Series(result, index=close.index)
