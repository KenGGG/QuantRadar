"""Common calculations. Rates are decimal returns unless labeled in points."""

import numpy as np
from scipy.stats import norm


def hac(x, lags=3):
    """Newey-West mean test with Bartlett kernel, no cross-month independence claim."""
    x = np.asarray(x, float)
    x = x[np.isfinite(x)]
    n = len(x)
    if n < 2:
        return dict(n=n, mean=float(x[0]) if n else None, t=None, lo=None, hi=None, p=None, positive=None)
    avg = float(x.mean())
    d = x - avg
    cov = d @ d
    for j in range(1, min(lags + 1, n)):
        cov += 2 * (1 - j / (lags + 1)) * (d[j:] @ d[:-j])
    se = np.sqrt(max(0.0, cov)) / n
    z = float(avg / se) if se > 1.0e-12 else 0.0
    return dict(
        n=n,
        mean=avg,
        t=z,
        lo=float(avg - 1.96 * se),
        hi=float(avg + 1.96 * se),
        p=float(2 * norm.sf(abs(z))),
        positive=float((x > 0).mean()),
    )


def blocks(n, length=6, draws=5000, seed=20261228):
    """Circular moving-block draws, same calendar blocks for all policies."""
    rng = np.random.default_rng(seed)
    starts = rng.integers(n, size=(draws, (n + length - 1) // length))
    ix = ((starts[:, :, None] + np.arange(length)) % n).reshape(draws, -1)[:, :n]
    counts = np.zeros((draws, n))
    np.add.at(counts, (np.arange(draws)[:, None], ix), 1.0 / n)
    return counts


def compare(monthly, anchor, length=6, draws=5000):
    """Paired differences in annual log returns. Correct the whole set by max-|t|."""
    labels = list(monthly)
    mat = np.log1p(np.array([monthly[k] for k in labels], float).T)
    data = (mat - mat[:, labels.index(anchor), None]) * 1200.0
    weights = blocks(len(data), length, draws)
    avg = data.mean(axis=0)
    resampled = weights @ data
    se = resampled.std(axis=0, ddof=1)
    varying = se > 1.0e-10
    if not varying.any():
        raise ValueError("No distinct trials")
    max_t = np.max(abs((resampled[:, varying] - avg[varying]) / se[varying]), axis=1)
    crit = float(np.quantile(max_t, 0.95))
    lo, hi = np.quantile(resampled, [0.025, 0.975], axis=0)
    out = {}
    for j, k in enumerate(labels):
        p = (1 + np.sum(max_t >= abs(avg[j] / se[j]))) / (draws + 1) if varying[j] else 1.0
        out[k] = dict(
            delta=float(avg[j]),
            lo=float(lo[j]),
            hi=float(hi[j]),
            adj_lo=float(avg[j] - crit * se[j]),
            adj_hi=float(avg[j] + crit * se[j]),
            adjusted_p=float(p),
            n=len(data),
            months_in_block=length,
        )
    return out


def holm(stats):
    keys = [k for k in stats if stats[k]["p"] is not None]
    prev = 0.0
    for j, k in enumerate(sorted(keys, key=lambda k: stats[k]["p"])):
        prev = min(1.0, max(prev, stats[k]["p"] * (len(keys) - j)))
        stats[k]["p_holm"] = prev
    return stats
