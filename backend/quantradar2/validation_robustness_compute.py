"""Chronological return comparisons on an exact shared account calendar."""
from __future__ import annotations

import math
from collections import Counter
from statistics import fmean

from .validation_robustness_inputs import InputIssue, canonical, digest, load_account

BLOCK = 20
MIN_BLOCKS = 12


def _universe(account):
    pool = account.evidence["config"]["universe"]
    if isinstance(pool, list) and pool and all(isinstance(code, str) and code for code in pool):
        return sorted(pool)
    return None


def collect(runtime, store, baseline_id, candidate_ids, start, end, *, exact=False, controls=()):
    accounts, audit = {}, []
    for run_id in (baseline_id, *candidate_ids, *controls):
        try:
            account = load_account(runtime, store, run_id)
            accounts[run_id] = account
        except InputIssue as exc:
            audit.append({"run_id": run_id, "status": exc.code, "message": str(exc)})

    baseline = accounts.get(baseline_id)
    days = [day for day in baseline.days if start <= day <= end] if baseline else []
    day_set = set(days)
    config_ids = {}
    for run_id, account in accounts.items():
        own_days = [day for day in account.days if start <= day <= end]
        issues = []
        covered = (account.start, account.end) == (start, end) if exact else account.start <= start <= end <= account.end
        if not covered:
            issues.append({"status": "period_mismatch", "message": "回测登记区间与验证协议不符。"})
        if not own_days:
            issues.append({"status": "no_sessions", "message": "验证期间内无日账。"})
        if controls and baseline and (not _universe(account) or _universe(account) != _universe(baseline)):
            issues.append({"status": "universe_mismatch", "message": "同池对照要求原版、候选和对照均有相同的登记标的池。"})
        if baseline and run_id != baseline_id:
            fields = [key for key, value in baseline.assumptions.items()
                      if canonical(value) != canonical(account.assumptions[key])]
            if fields:
                issues.append({"status": "assumptions_mismatch", "fields": fields,
                               "message": "成本、执行、资金或引擎口径与原版不一致。"})
            missing, extra = sorted(day_set - set(own_days)), sorted(set(own_days) - day_set)
            base_previous = next((day for day in reversed(baseline.days) if day < start), None)
            candidate_previous = next((day for day in reversed(account.days) if day < start), None)
            if missing or extra or base_previous != candidate_previous:
                issues.append({
                    "status": "calendar_mismatch", "message": "交易日期或首日所用的前收盘日期不一致。",
                    "missing_count": len(missing), "extra_count": len(extra),
                    "missing_dates": [day.isoformat() for day in missing[:30]],
                    "extra_dates": [day.isoformat() for day in extra[:30]],
                    "previous_session": candidate_previous.isoformat() if candidate_previous else None,
                    "baseline_previous_session": base_previous.isoformat() if base_previous else None,
                })
        elif baseline is None:
            issues.append({"status": "baseline_unavailable", "message": "原版日账无法验证，无法配对。"})
        identity = account.evidence["config_sha256"]
        if identity in config_ids:
            issues.append({"status": "duplicate_config", "message": "冻结配置与另一项回测重复。",
                           "duplicates": config_ids[identity]})
        config_ids.setdefault(identity, run_id)
        audit.extend({"run_id": run_id, **item} for item in issues or [
            {"status": "paired", "message": "日账、时段、成本及执行设置已配对。", "sessions": len(own_days)},
        ])
    return accounts, days, audit


def daily_logs(account, days):
    first = days[0]
    previous = next((account.days[day] for day in reversed(account.days) if day < first), account.initial_cash)
    results = []
    for day in days:
        equity = account.days[day]
        results.append(math.log(equity / previous))
        previous = equity
    return results


def metrics(logs):
    net = math.fsum(logs)
    peak = current = drawdown = 0.0
    for day in logs:
        current += day
        peak = max(peak, current)
        drawdown = min(drawdown, current - peak)
    annual_log = net * 252 / len(logs)
    return {
        "total_return": math.expm1(net),
        "annual_return": math.expm1(annual_log) if annual_log < 709 else None,
        "annual_log_return": annual_log,
        "max_drawdown": math.expm1(drawdown),
    }


def rank(universe, logs, criterion):
    evaluated = [{"run_id": run_id, **metrics(logs[run_id])} for run_id in universe]
    key = "annual_log_return" if criterion == "annual_return" else "max_drawdown"
    evaluated.sort(key=lambda row: (-row[key], row["run_id"]))
    return [{"rank": idx, **row} for idx, row in enumerate(evaluated, start=1)]


def _block_test(values):
    count = len(values) // BLOCK
    blocks = [math.fsum(values[index * BLOCK:(index + 1) * BLOCK]) for index in range(count)]
    wins = sum(block > 1e-12 for block in blocks)
    losses = sum(block < -1e-12 for block in blocks)
    n = wins + losses
    p = None
    if n >= MIN_BLOCKS:
        p = min(1.0, 2 * sum(math.comb(n, k) for k in range(min(wins, losses) + 1)) / 2 ** n)
    return {"complete_blocks": count, "winning_blocks": wins, "losing_blocks": losses,
            "ties": count - n, "p_raw": p, "p_holm": None}


def inference(series):
    tests = [{"series": name, **_block_test(values)} for name, values in series.items()]
    usable = sorted((test for test in tests if test["p_raw"] is not None), key=lambda test: test["p_raw"])
    # Keep all declared comparisons in the multiplicity count, including untestable ones.
    maximum = 0.0
    for index, test in enumerate(usable):
        maximum = max(maximum, min(1, test["p_raw"] * (len(tests) - index)))
        test["p_holm"] = maximum
    return {"method": "two_sided_block_sign_holm", "block_sessions": BLOCK, "minimum_nonzero_blocks": MIN_BLOCKS,
            "family_size": len(tests), "tests": tests}


def _grid(accounts, candidate_ids, axes, excess):
    if not axes:
        return {"status": "not_requested"}
    groups = {}
    x, y = axes
    for run_id in candidate_ids:
        config = accounts[run_id].evidence["config"]
        params = config["parameters"]
        horizontal, vertical = params.get(x), params.get(y)
        if not all(type(value) in (int, float) for value in (horizontal, vertical)):
            continue
        other = {**config, "parameters": {key: value for key, value in params.items() if key not in axes}}
        groups.setdefault(digest(other), []).append({
            "x": horizontal, "y": vertical, "run_id": run_id, "mean_test_excess": fmean(excess[run_id]),
        })
    grids = []
    for key, points in sorted(groups.items()):
        xs = sorted({point["x"] for point in points})
        ys = sorted({point["y"] for point in points})
        product = len(xs) * len(ys)
        if min(len(xs), len(ys)) >= 2 and len(points) == len({(p["x"], p["y"]) for p in points}) == product:
            grids.append({"slice_sha256": key, "x": xs, "y": ys, "points": points})
    return {"status": "complete" if grids else "insufficient_grid", "axes": axes, "grids": grids}


def rolling(accounts, days, baseline_id, candidate_ids, train_n, test_n, criterion, axes, *, controls=()):
    labels = [baseline_id, *candidate_ids, *controls]
    logs = {run_id: daily_logs(accounts[run_id], days) for run_id in labels}
    windows = []
    selections = Counter()
    window_ranks = {run_id: {"train": [], "test": []} for run_id in candidate_ids}
    excess = {run_id: [] for run_id in candidate_ids}
    base = logs[baseline_id]
    inference_rows = {run_id: [] for run_id in candidate_ids}
    inference_rows["selected_policy"] = []
    for pivot in range(train_n, len(days) - test_n + 1, test_n):
        left, right = pivot - train_n, pivot + test_n
        training = rank(candidate_ids, {k: logs[k][left:pivot] for k in labels}, criterion)
        winner = training[0]["run_id"]
        testing = rank(candidate_ids, {k: logs[k][pivot:right] for k in labels}, criterion)
        baseline_test = metrics(base[pivot:right])
        selected = next(row for row in testing if row["run_id"] == winner)
        selections[winner] += 1
        for stage, ranks in (("train", training), ("test", testing)):
            for row in ranks:
                window_ranks[row["run_id"]][stage].append(row["rank"])
        for row in testing:
            run_id = row["run_id"]
            excess[run_id].append(row["total_return"] - baseline_test["total_return"])
            inference_rows[run_id].extend(a - b for a, b in zip(logs[run_id][pivot:right], base[pivot:right], strict=True))
        inference_rows["selected_policy"].extend(a - b for a, b in zip(logs[winner][pivot:right], base[pivot:right], strict=True))
        windows.append({
            "train_start": days[left].isoformat(), "train_end": days[pivot - 1].isoformat(),
            "test_start": days[pivot].isoformat(), "test_end": days[right - 1].isoformat(),
            "train_sessions": train_n, "test_sessions": test_n, "selected_run_id": winner,
            "train_rank": training, "test_rank": testing,
            "baseline_train": metrics(base[left:pivot]), "baseline_test": baseline_test,
            "control_tests": [{"run_id": run_id, **metrics(logs[run_id][pivot:right])} for run_id in controls],
            "selected_test": selected, "excess": selected["total_return"] - baseline_test["total_return"],
        })
    parameter_counts = {}
    for run_id, count in selections.items():
        for key, value in accounts[run_id].evidence["config"]["parameters"].items():
            if type(value) not in (int, float, bool, str) and value is not None:
                continue
            by_value = parameter_counts.setdefault(key, Counter())
            by_value[canonical(value)] += count
    return {
        "windows": windows,
        "tail_sessions": (len(days) - train_n) % test_n,
        "selection_changes": sum(a["selected_run_id"] != b["selected_run_id"] for a, b in zip(windows, windows[1:])),
        "wins": sum(window["excess"] > 0 for window in windows),
        "stability": [{"run_id": run_id, "selections": selections[run_id],
                       "mean_train_rank": fmean(ranks["train"]), "mean_test_rank": fmean(ranks["test"]),
                       "test_rank_first": ranks["test"].count(1), "test_wins": sum(value > 0 for value in excess[run_id]),
                       "mean_test_excess": fmean(excess[run_id])} for run_id, ranks in window_ranks.items()],
        "parameter_stability": {key: dict(counts) for key, counts in parameter_counts.items()},
        "heatmap": _grid(accounts, candidate_ids, axes, excess) if len(windows) >= 2 or not axes else
                   {"status": "insufficient_windows", "axes": axes},
        "inference": inference(inference_rows),
    }
