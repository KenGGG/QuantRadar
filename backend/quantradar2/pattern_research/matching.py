"""Per-security STUMPY MASS. Result windows are never entry-time features."""
import numpy as np
import stumpy


def match(query, series, limit=20, minimum_return=None):
    query = np.asarray(query, dtype=np.float64)
    series = np.asarray(series, dtype=np.float64)
    if query.ndim != 1 or series.ndim != 1 or len(query) < 3:
        raise ValueError('Expected one-dimensional query with at least three bars')
    if not np.isfinite(query).all() or np.std(query) < 1e-12:
        raise ValueError('Query must be finite and nonconstant')
    if len(series) < len(query):
        return []
    if type(limit) is not int or not 1 <= limit <= 1000:
        raise ValueError('Match limit out of range')
    distances = stumpy.mass(query, series)
    result = []
    # Full event exclusion, rather than STUMPY's shorter default exclusion zone.
    for start in np.argsort(distances, kind='stable'):
        start = int(start)
        end = start + len(query) - 1
        if not np.isfinite(distances[start]) or series[start] <= 0:
            continue
        change = float(series[end] / series[start] - 1)
        if minimum_return is not None and change < minimum_return:
            continue
        if any(start <= r['end'] and end >= r['start'] for r in result):
            continue
        result.append(dict(start=start, end=end, distance=float(distances[start]),
                           realized_return=change, length=len(query)))
        if len(result) == limit:
            break
    return result


def search(query, panel, **kwargs):
    """No concatenation: each security owns its own window coordinates."""
    return {security: match(query, frame['close'].to_numpy(), **kwargs)
            for security, frame in panel.items()}
