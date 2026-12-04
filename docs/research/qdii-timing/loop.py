"""Causal, bounded historical QDII research. See --help for the two phases."""

import argparse
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parent
START = "2004-01-01"
FINAL = "2020-01-01"
BASE_COST = 0.001
SEEDS = (
    "bear:16", "bear:20", "bear:24",
    "ma:150", "ma:200", "ma:250",
    "mom:126", "mom:189", "mom:252",
    "trail:8:200", "trail:12:200", "trail:16:200",
    "vote:ma:200|mom:189|bear:20",
)
PERIODS = {
    "sealed": (FINAL, None),
    "covid": ("2020-01-01", "2021-01-01"),
    "reopening": ("2021-01-01", "2022-01-01"),
    "rate_shock": ("2022-01-01", "2023-01-01"),
    "after_2022": ("2023-01-01", None),
}


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, obj):
    path.write_text(json.dumps(obj, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def frame(path, before=None):
    raw = pd.read_csv(path)
    raw.columns = raw.columns.str.lower().str.strip()
    raw["date"] = pd.to_datetime(raw["date"], format="mixed").dt.normalize()
    raw = raw.set_index("date").sort_index()
    if before:
        raw = raw[raw.index < before]
    if raw.index.has_duplicates or raw.empty:
        raise ValueError(f"Duplicate dates or no rows in {path}")
    for name in raw:
        raw[name] = pd.to_numeric(raw[name], errors="coerce")
    if not np.isfinite(raw.close).all() or (raw.close <= 0).any():
        raise ValueError(f"Invalid close prices in {path}")
    return raw


def target(close, spec):
    """Return fractional weights observable after each corresponding US close."""
    if spec in {"hold", "hold50"}:
        return pd.Series(1.0 if spec == "hold" else 0.5, index=close.index)
    name, args = spec.split(":", 1)
    if name in {"vote", "consensus", "partial"}:
        parts = pd.concat([target(close, part) for part in args.split("|")], axis=1)
        if name == "consensus":
            return parts.min(axis=1)
        if name == "partial":
            return parts.mean(axis=1)
        return (parts.mean(axis=1) >= 0.5).astype(float)
    if name == "gated":
        base, gate = args.split("|")
        ready = target(close, base)
        approved = target(close, gate)
        state = 0
        values = []
        for base_now, gate_now in zip(ready, approved):
            state = int(bool(base_now) and bool(state or gate_now))
            values.append(state)
        return pd.Series(values, index=close.index, dtype=float)
    if name == "confirmed":
        base, count = args.split("|")
        eligible = target(close, base)
        return eligible.rolling(int(count)).min().fillna(0)
    if name == "ma":
        return (close > close.rolling(int(args)).mean()).astype(float)
    if name == "mom":
        return (close > close.shift(int(args))).astype(float)
    values = []
    if name == "bear":
        threshold = int(args) / 100
        invested, extreme = True, close.iloc[0]
        for price in close:
            if invested:
                extreme = max(extreme, price)
                if price <= extreme * (1 - threshold):
                    invested, extreme = False, price
            else:
                extreme = min(extreme, price)
                if price >= extreme * (1 + threshold):
                    invested, extreme = True, price
            values.append(invested)
    elif name == "trail":
        stop, days = map(int, args.split(":"))
        trend = target(close, f"ma:{days}")
        peak, invested, crossed_below = None, False, True
        for price, positive in zip(close, trend):
            if invested:
                peak = max(peak, price)
                if not positive or price <= peak * (1 - stop / 100):
                    invested, crossed_below = False, not positive
            else:
                crossed_below = crossed_below or not positive
                if crossed_below and positive:
                    invested, peak = True, price
            values.append(invested)
    else:
        raise ValueError(f"Unknown hypothesis {spec}")
    return pd.Series(values, index=close.index, dtype=float)


def account_inputs(underlying, instrument, spec, proxy=False):
    # As-of open mapping is strict on both markets. US close timestamps always
    # precede next-calendar-day mainland opens, including US daylight saving.
    weights = target(underlying.close, spec).rename("target")
    dates = underlying.index.to_series().rename("source")
    mapped = pd.merge_asof(
        instrument[[]], pd.concat([weights, dates], axis=1), left_index=True,
        right_index=True, direction="backward", allow_exact_matches=False,
    )
    mapped["target"] = mapped.target.fillna(0)
    mapped["raw_open"] = instrument["close" if proxy else "open"]
    mapped["factor"] = instrument.get("adj_close", instrument.close) / instrument.close
    mapped["close"] = instrument.close * mapped.factor
    mapped["price"] = mapped.raw_open * mapped.factor if proxy else instrument.get(
        "adj_open", mapped.raw_open * mapped.factor,
    )
    mapped["can_trade"] = instrument["volume"].gt(0) if not proxy and instrument.get(
        "volume", pd.Series(dtype=float)
    ).notna().any() else True
    if not np.isfinite(mapped.factor).all() or (mapped.factor <= 0).any():
        raise ValueError("Adjustment factor must be finite and positive for every row")
    return mapped


def between(data, start, end):
    rows = data[data.index >= start]
    return rows[rows.index < end] if end else rows


def simulate(inputs, cost):
    cash, shares, last_target = 1.0, 0.0, 0.0
    rows = []
    for day, row in zip(inputs.index, inputs.itertuples()):
        price = row.price
        turnover, fee, notional, executed = 0.0, 0.0, 0.0, False
        if row.target != last_target and row.can_trade and np.isfinite(price) and price > 0:
            nav_open = cash + shares * price
            delta = row.target * nav_open - shares * price
            # Solve the post-fee target rather than financing fees from leverage.
            delta /= 1 + (cost if delta >= 0 else -cost) * row.target
            fee = abs(delta) * cost
            notional = abs(delta)
            turnover = notional / nav_open
            shares += delta / price
            cash -= delta + fee
            last_target = row.target
            executed = turnover > 1e-12
        nav = cash + shares * row.close
        rows.append((day, row.source, row.target, last_target, nav, cash, shares,
                     turnover, fee, notional, executed, row.raw_open, price, row.close))
    return pd.DataFrame(rows, columns=[
        "date", "source", "target", "executed_target", "nav", "cash", "shares",
        "turnover", "fee", "notional", "trade", "raw_open", "adjusted_open", "adjusted_close",
    ]).set_index("date")


def metrics(ledger):
    nav = np.r_[1.0, ledger.nav.to_numpy()]
    days = len(ledger)
    returns = nav[1:] / nav[:-1] - 1
    years = days / 250
    annual = float(nav[-1] ** (1 / years) - 1)
    drawdown = float(np.max(1 - nav / np.maximum.accumulate(nav)))
    vol = float(np.std(returns, ddof=1)) if days > 1 else 0
    return dict(
        days=days, start=str(ledger.index[0].date()), end=str(ledger.index[-1].date()),
        cagr=annual, max_drawdown=drawdown, total_return=float(nav[-1] - 1),
        calmar=annual / drawdown if drawdown else None,
        sharpe=float(np.mean(returns)) * np.sqrt(250) / vol if vol else None,
        trades=int(ledger.trade.sum()), turnover_per_year=float(ledger.turnover.sum() / years),
        fees_initial_capital=float(ledger.fee.sum()),
    )


def prepare_index(prices, spec):
    return account_inputs(prices, prices, spec, proxy=True)


def mutations(parents):
    simple = [s for s in parents if "|" not in s]
    children = []
    for base in simple:
        gate = "mom:189" if base.startswith("ma:") else "ma:200"
        children.extend([
            f"confirmed:{base}|5", f"gated:{base}|{gate}",
            f"consensus:{base}|{gate}", f"partial:{base}|{gate}",
        ])
    return sorted(set(children))


def perturbations(spec):
    if spec == "hold":
        return []
    if spec.startswith("confirmed:"):
        base, days = spec.split("|")
        return [f"{base}|{max(1, int(days)-2)}", f"{base}|{int(days)+2}"]
    if "|" in spec:
        name, components = spec.split(":", 1)
        split = components.split("|")
        neighbors = perturbations(split[0])
        return [f"{name}:{'|'.join([other, *split[1:]])}" for other in neighbors]
    name, args = spec.split(":", 1)
    values = list(map(int, args.split(":")))
    shift = max(1, round(values[0] * 0.15))
    suffix = "".join(f":{value}" for value in values[1:])
    return [f"{name}:{values[0] + delta}{suffix}" for delta in (-shift, shift)]


def advantage(candidate, baseline):
    return (
        candidate["cagr"] - baseline["cagr"]
        + 0.75 * (baseline["max_drawdown"] - candidate["max_drawdown"])
    )


def annual_folds(inputs, cutoff):
    years = range(int(START[:4]), int(cutoff[:4]))
    return [
        metrics(simulate(part, BASE_COST))
        for year in years
        if len(part := between(inputs, f"{year}-01-01", f"{year+1}-01-01")) >= 200
    ]


def experiment(prices, cutoff, pool):
    baseline = annual_folds(prepare_index(prices, "hold"), cutoff)
    if len(baseline) < 4:
        return dict(
            selected="hold", cutoff=cutoff, stop="insufficient_training_years",
            baseline=baseline, hypotheses=[],
        )
    seen = {}
    pending = list(SEEDS)
    previous_best = None
    best = None
    stop = "round_budget"
    for iteration in range(1, 4):
        def evaluate(spec):
            folds = annual_folds(prepare_index(prices, spec), cutoff)
            advantages = [
                advantage(a, b)
                for a, b in zip(folds, baseline, strict=True)
            ]
            score = float(np.median(advantages))
            hit_rate = float(np.mean(np.array(advantages) > 0))
            eligible = score > 0 and hit_rate >= .60
            return dict(
                spec=spec, round=iteration, median_risk_adjusted_advantage=score,
                positive_year_fraction=hit_rate, eligible=eligible, folds=folds,
                reason="retained" if eligible else "median <= 0 or wins in <60% of years",
            )

        for result in pool.map(evaluate, pending):
            seen[result["spec"]] = result
        ranked = sorted(seen.values(), key=lambda r: (-r["median_risk_adjusted_advantage"], r["spec"]))
        best = next((row for row in ranked if row["eligible"]), None)
        current = best["median_risk_adjusted_advantage"] if best else 0
        # Parents with weak development evidence can propose structural remedies,
        # but fail the eligibility gate and cannot become the trading candidate.
        parents = [row["spec"] for row in ranked if "|" not in row["spec"]][:iteration + 1]
        pending = [spec for spec in mutations(parents) if spec not in seen]
        if previous_best is not None and current - previous_best < 0.002:
            stop = "improvement_under_20bp"
            break
        if not pending:
            stop = "no_untried_mutations"
            break
        previous_best = current
    return dict(
        selected=best["spec"] if best else "hold", cutoff=cutoff, stop=stop,
        baseline=baseline, hypotheses=list(seen.values()),
    )


def portfolio(left, right):
    # Initially equal cash sleeves. Each sleeve trades independently and gains
    # drift; there is no assumption of free cross-market rebalancing.
    days = left.index.union(right.index)
    lnav = left.nav.reindex(days).ffill().fillna(1)
    rnav = right.nav.reindex(days).ffill().fillna(1)
    total = (lnav + rnav) / 2
    def open_nav(ledger, close_nav):
        same_day = ledger.cash + ledger.shares * ledger.adjusted_open + ledger.fee
        return same_day.reindex(days).fillna(close_nav.shift(fill_value=1))

    open_total = open_nav(left, lnav) + open_nav(right, rnav)
    turnover = (
        left.notional.reindex(days).fillna(0) + right.notional.reindex(days).fillna(0)
    ) / open_total
    return pd.DataFrame({
        "nav": total, "turnover": turnover,
        "fee": (left.fee.reindex(days).fillna(0) + right.fee.reindex(days).fillna(0)) / 2,
        "trade": left.trade.reindex(days, fill_value=False).astype(int)
        + right.trade.reindex(days, fill_value=False).astype(int),
    })


def development(args):
    inputs = {"spx": args.spx, "ndx": args.ndx}
    results = {}
    selected = {}
    expanding = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for index, path in inputs.items():
            prices = frame(path, FINAL)
            for year in range(2012, 2020):
                cutoff = f"{year}-01-01"
                training = prices[prices.index < cutoff]
                if training.empty:
                    continue
                frozen = experiment(training, cutoff, pool)
                if frozen["stop"] == "insufficient_training_years":
                    continue
                spec = frozen["selected"]
                controls = {key: metrics(simulate(
                    between(prepare_index(prices, key), cutoff, f"{year+1}-01-01"), BASE_COST,
                )) for key in dict.fromkeys([spec, "hold", "hold50", "ma:200", "bear:20"])}
                expanding.append(dict(index=index, year=year, selection=frozen, oos=controls))
            results[index] = experiment(prices, FINAL, pool)
            selected[index] = results[index]["selected"]
    write_json(args.output / "development.json", dict(full=results, expanding=expanding))
    pd.DataFrame([
        dict(index=entry["index"], year=entry["year"], selected=entry["selection"]["selected"],
             spec=spec, **summary)
        for entry in expanding for spec, summary in entry["oos"].items()
    ]).to_csv(args.output / "expanding.csv", index=False)
    seal = dict(
        selected=selected, final_start=FINAL, inputs={index: digest(path) for index, path in inputs.items()},
        etfs={code: dict(index=index, sha256=digest(path)) for code, index, path in args.etf},
        code_sha256=digest(__file__), development_sha256=digest(args.output / "development.json"),
    )
    write_json(args.output / "selection.json", seal)
    print(json.dumps(seal, indent=2))


def qualify(rows, assets, seal):
    lookup = {(r["asset"], r["period"], r["spec"], r["cost"]): r for r in rows}
    decisions = []
    for code, index, _, is_etf in assets:
        spec = seal["selected"][index]
        if spec == "hold":
            decisions.append(dict(asset=code, spec=spec, qualified=False,
                                  reason="No timing candidate passed development criteria"))
            continue

        def result(period, rule, cost):
            candidate = lookup.get((code, period, rule, cost))
            baseline = lookup.get((code, period, "hold", cost))
            return advantage(candidate, baseline) if candidate and baseline else None

        base = result("sealed", spec, BASE_COST)
        stress = result("sealed", spec, .005)
        period_scores = {
            period: value for period in PERIODS if period != "sealed"
            if (value := result(period, spec, BASE_COST)) is not None
        }
        neighbors = {other: result("sealed", other, BASE_COST) for other in perturbations(spec)}
        checks = dict(
            base_positive=base is not None and base > 0,
            stress_positive=stress is not None and stress > 0,
            subperiods_robust=len(period_scores) >= 3 and sum(
                score > 0 for score in period_scores.values()
            ) / len(period_scores) >= .60,
            neighbors_robust=bool(neighbors) and all(
                score is not None and score > 0 for score in neighbors.values()
            ),
        )
        decisions.append(dict(
            asset=code, spec=spec, qualified=False if is_etf else all(checks.values()),
            historical_screen_passed=all(checks.values()), checks=checks,
            reasons=["Point-in-time premium and opening fill unverified"] if is_etf else [],
            base_advantage=base, stress_advantage=stress,
            subperiod_advantages=period_scores, neighbor_advantages=neighbors,
        ))
    return decisions


def validation(args):
    seal = json.loads((args.output / "selection.json").read_text(encoding="utf-8"))
    inputs = {"spx": args.spx, "ndx": args.ndx}
    checks = dict(
        code_sha256=digest(__file__),
        development_sha256=digest(args.output / "development.json"),
        final_start=FINAL,
        inputs={index: digest(path) for index, path in inputs.items()},
        etfs={code: dict(index=index, sha256=digest(path)) for code, index, path in args.etf},
    )
    if any(seal[key] != value for key, value in checks.items()):
        raise ValueError("Inputs or implementation differ from the selection seal")
    dev = json.loads((args.output / "development.json").read_text(encoding="utf-8"))
    if seal["selected"] != {index: dev["full"][index]["selected"] for index in inputs}:
        raise ValueError("Selections differ from the development record")
    underlying = {index: frame(path) for index, path in inputs.items()}
    assets = [(index, index, prices, False) for index, prices in underlying.items()]
    for code, index, path in args.etf:
        assets.append((code, index, frame(path), True))
    rows, ledgers, all_accounts = [], [], {}
    for code, index, instrument, is_etf in assets:
        selected = seal["selected"][index]
        controls = [
            "hold", "hold50", "bear:20", "ma:200", "mom:189", "trail:12:200",
            "vote:ma:200|mom:189|bear:20",
        ]
        specs = dict.fromkeys([selected, *controls, *perturbations(selected)])
        for spec in specs:
            prepared = (
                account_inputs(underlying[index], instrument, spec)
                if is_etf else prepare_index(underlying[index], spec)
            )
            for period, (start, end) in PERIODS.items():
                part = between(prepared, start, end)
                if len(part) < 60:
                    continue
                costs = [0, BASE_COST, 0.0025, 0.005] if period == "sealed" else [BASE_COST]
                for cost in costs:
                    ledger = simulate(part, cost)
                    rows.append(dict(asset=code, index=index, period=period, spec=spec,
                                     selected=spec == selected, cost=cost, **metrics(ledger)))
                    if period == "sealed" and cost == BASE_COST:
                        all_accounts[(code, spec)] = (index, prepared, is_etf)
                        ledgers.append(ledger.assign(asset=code, spec=spec))
    left = [(code, is_etf) for code, idx, _, is_etf in assets if idx == "spx"]
    right = [(code, is_etf) for code, idx, _, is_etf in assets if idx == "ndx"]
    for lcode, letf in left:
        for rcode, retf in right:
            if letf != retf:
                continue
            for mode in ["hold", "selected", "ma:200"]:
                lspec = seal["selected"]["spx"] if mode == "selected" else mode
                rspec = seal["selected"]["ndx"] if mode == "selected" else mode
                if (lcode, lspec) not in all_accounts or (rcode, rspec) not in all_accounts:
                    continue
                lp = between(all_accounts[(lcode, lspec)][1], FINAL, None)
                rp = between(all_accounts[(rcode, rspec)][1], FINAL, None)
                start, end = max(lp.index.min(), rp.index.min()), min(lp.index.max(), rp.index.max())
                lpart = lp.loc[start:end]
                rpart = rp.loc[start:end]
                if min(len(lpart), len(rpart)) < 60:
                    continue
                for cost in [0, BASE_COST, 0.0025, 0.005]:
                    ledger = portfolio(simulate(lpart, cost), simulate(rpart, cost))
                    rows.append(dict(
                        asset=f"{lcode}+{rcode}", index="portfolio", period="sealed",
                        spec=mode, selected=mode == "selected", cost=cost, **metrics(ledger),
                    ))
                    if cost == BASE_COST:
                        ledgers.append(ledger.assign(asset=f"{lcode}+{rcode}", spec=mode))
    pd.DataFrame(rows).to_csv(args.output / "validation.csv", index=False)
    pd.concat(ledgers).to_csv(args.output / "daily.csv.gz", compression={"method": "gzip", "mtime": 0})
    write_json(args.output / "qualification.json", qualify(rows, assets, seal))
    print(f"Completed {len(rows)} accounts from sealed selections")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["development", "validation"])
    parser.add_argument("--spx", required=True, type=Path)
    parser.add_argument("--ndx", required=True, type=Path)
    parser.add_argument("--etf", nargs=3, action="append", default=[], metavar=("CODE", "INDEX", "CSV"))
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--output", type=Path, default=ROOT / "results")
    args = parser.parse_args()
    if len({code for code, _, _ in args.etf}) != len(args.etf):
        parser.error("ETF codes must be unique")
    if any(index not in {"spx", "ndx"} for _, index, _ in args.etf):
        parser.error("ETF index must be spx or ndx")
    args.output.mkdir(parents=True, exist_ok=True)
    if args.phase == "development":
        if (args.output / "selection.json").exists():
            parser.error("Selection already sealed. Use a new output directory for a new study.")
        development(args)
    else:
        validation(args)


if __name__ == "__main__":
    main()
