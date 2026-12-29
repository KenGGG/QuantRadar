"""Uncertainty of paired path differences. These are resamples, not independent test windows."""

import csv

import numpy as np

from scripts.white_horse_long.experiments import table
from scripts.white_horse_long.sim import metrics

from . import RESULTS, read, save

FOCUS = [
    "hold",
    "down3",
    "down5",
    "loss5",
    "loss10",
    "loss12",
    "half10",
    "half12",
    "half15",
    "trail10",
    "eq100",
    "eq70",
    "target12",
    "target15",
    "dd8",
    "cashflow",
]


def series(group):
    with (RESULTS / (group + "_nav.csv")).open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    return [x["date"] for x in rows], {k: np.array([float(x["strict_" + k]) for x in rows]) for k in FOCUS}


def path_stats(daily):
    """Each row contains daily log returns, no initial zero included."""
    cumulative = np.cumsum(daily, axis=1)
    high = np.maximum.accumulate(np.maximum(cumulative, 0), axis=1)
    drawdown = np.expm1(np.min(cumulative - high, axis=1)) * 100
    ann = np.expm1(cumulative[:, -1] * (250 / (daily.shape[1] + 1))) * 100
    return ann, drawdown


def stats(ann, dd):
    n = len(ann)
    v = dict(
        n=n,
        ann_better=int((ann > 1.0e-8).sum()),
        dd_better=int((dd > 1.0e-8).sum()),
        both=int(((ann > 1.0e-8) & (dd > 1.0e-8)).sum()),
    )
    for k, x in (("ann", ann), ("dd", dd)):
        for grade, q in zip(("lo", "median", "hi"), np.quantile(x, [0.025, 0.5, 0.975])):
            v[k + "_" + grade] = float(q)
    return v


def sample_paths(nav, block=63, n=4000, seed=20261229):
    # Same blocks across rules, recomputing the high-water mark of each synthetic series.
    rng = np.random.default_rng(seed)
    returns = {k: np.diff(np.log(x)) for k, x in nav.items()}
    width = len(returns["hold"])
    out = {k: np.empty((2, n)) for k in nav}
    for i in range(0, n, 64):
        m = min(64, n - i)
        spans = rng.integers(width, size=(m, (width + block - 1) // block))
        ix = ((spans[:, :, None] + np.arange(block)) % width).reshape(m, -1)[:, :width]
        for k, x in returns.items():
            out[k][:, i : i + m] = path_stats(x[ix])
    return {k: stats(*(arr - out["hold"])) for k, arr in out.items() if k != "hold"}


def rolling(dates, nav, months=36):
    splits = (
        [0] + [k for k in range(1, len(dates) - 1) if dates[k][:7] != dates[k + 1][:7]] + [len(dates) - 1]
    )
    obs = {k: [] for k in nav}
    rows = []
    for i in range(months, len(splits)):
        a = splits[i - months]
        b = splits[i]
        for k, v in nav.items():
            r = metrics(v[a : b + 1])
            obs[k].append((r["cagr"], r["dd"]))
            rows.append(
                dict(months=months, start=dates[a], end=dates[b], key=k, cagr=r["cagr"], dd=r["dd"])
            )
    return {
        k: stats(*(np.array(arr) - np.array(obs["hold"])).T) for k, arr in obs.items() if k != "hold"
    }, rows


def main():
    result = {}
    all_samples = []
    all_rolling = []
    for group in ("main", "old"):
        dates, nav = series(group)
        full = read(RESULTS / (group + ".json"))["strict"]
        for k, x in nav.items():
            ann, dd = path_stats(np.diff(np.log(x))[None, :])
            if (
                abs(ann[0] - full[k]["stats"]["cagr"]) > 1.0e-7
                or abs(dd[0] - full[k]["stats"]["dd"]) > 1.0e-7
            ):
                raise AssertionError("Return transform mismatch")
        results = {}
        for block in [63, 126]:
            data = sample_paths(nav, block=block)
            results["b" + str(block)] = data
            print(group, block, data["half12"], flush=True)
            all_samples.extend([dict(group=group, block=block, key=k, **x) for k, x in data.items()])
        if group == "main":
            for n in (12, 36, 60):
                data, rows = rolling(dates, nav, n)
                results["r" + str(n)] = data
                all_rolling.extend(rows)
        result[group] = results
    table(RESULTS / "resamples.csv", all_samples)
    table(RESULTS / "rolling.csv", all_rolling)
    save(RESULTS / "uncertainty.json", result)


if __name__ == "__main__":
    main()
