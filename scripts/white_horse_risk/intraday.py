"""Daily-low diagnostics. Conditional fills are scenarios, never observed intraday trades."""

from __future__ import annotations

import math

import numpy as np
from quantradar2.dynamic_prepared import jq

from scripts.white_horse_long import job, read, save
from scripts.white_horse_long.experiments import span, table
from scripts.white_horse_long.sim import Case, Panel, lots, metrics

from . import RESULTS
from .engine import Engine, expense
from .rules import INDEX, Execution


def lows(p):
    source = job(p.label) / "prepared"
    ds = read(source / "dataset.json")
    if ds["calendar"] != list(p.days):
        raise ValueError("Wrong calendar for raw low prices")
    matrix = np.full_like(p.close, np.nan)
    for j, code in enumerate(p.codes):
        ticker = jq(str(code))
        if ticker not in ds["metadata"]:
            continue
        with np.load(source / "market" / (ticker + ".npz"), allow_pickle=False) as f:
            values = f["values"]
        ok = ~p.paused[:, j]
        if not np.array_equal(values[ok, 0], p.opening[ok, j]) or not np.array_equal(
            values[ok, 3], p.close[ok, j]
        ):
            raise ValueError("Unmatched raw OHLC data " + ticker)
        matrix[:, j] = values[:, 2]
    return matrix


def trigger(basis, payouts, n, loss):
    """Highest cent at or below the wealth threshold."""
    return math.floor(((1 - loss / 100) * basis - payouts) * 100 / n + 1.0e-8) / 100


def scenario(s, low, a, b, rule, mode, extra=0.0):
    """Independent monthly book. Execute queued orders before purchases.
    Same-day conditional exits are checked after the open and cannot fund opening buys.
    """
    if mode not in ("close", "low_next", "conditional"):
        raise ValueError(mode)
    if not rule.loss or rule.trail or rule.streak or rule.reweight:
        raise ValueError("Fixed thresholds only")
    p = s.p
    calendar = s.selector.reviews(a, b, Case())
    holdings = {}
    cash = 1_000_000.0
    equity = [cash]
    hits = []
    traded = []
    exposure = []
    ex = Execution()
    pending = {}
    for t in range(a + 1, b + 1):
        date = str(p.days[t])
        for j, h in holdings.items():
            income = h["n"] * p.dividends[t, j]
            cash += income
            h["div"] += income
            h["n"] = round(h["n"] * p.split[t, j])

        def sell(j, px, normal=False):
            nonlocal cash
            h = holdings[j]
            if h["bought"] >= t or not p.sell[t, j]:
                raise AssertionError("Inadmissible order")
            n = h["n"]
            qty = n if normal or not rule.half else (n // 200 * 100 or n)
            fill = px - px * (0.001 + (0.0 if normal else extra))
            gross = qty * fill
            fee = expense(gross, False, date, ex)
            net = gross - fee
            cash += net
            traded.append((t, j, -qty, fill, fee, "rank" if normal else "stop"))
            if j in pending:
                rec = pending.pop(j)
                rec.update(
                    sold=date,
                    sold_qty=qty,
                    price=fill,
                    regular=normal,
                    net_return=float(100 * ((net * n / qty + h["div"]) / h["basis"] - 1)),
                )
            if qty == n:
                del holdings[j]
            else:
                h["n"] -= qty
                h["done"] = True
                h["basis"] *= (n - qty) / n
                h["div"] *= (n - qty) / n
            return net, qty == n

        review = t in calendar
        selected = calendar[t][2] if review else ()
        blocked = set()
        reserved = 0.0
        for j in list(holdings):
            normal = review and j not in selected
            if not normal and j not in pending:
                continue
            if p.sell[t, j]:
                net, closed = sell(j, p.opening[t, j], normal)
                if not normal and review:
                    reserved += net
                    if closed:
                        blocked.add(j)
        if review:
            slots = 5 - len(holdings) - len(blocked)
            if slots > 0:
                budget = 0.99 * max(0.0, cash - reserved) / slots
                for j in selected[:5]:
                    if len(holdings) + len(blocked) >= 5:
                        break
                    if j in holdings or j in blocked or not p.buy[t, j]:
                        continue
                    n = lots(p.opening[t, j], min(budget, cash - reserved))
                    if n <= 0:
                        continue
                    price = p.opening[t, j] + p.opening[t, j] * 0.001
                    fees = expense(n * price, True, date, ex)
                    spent = n * price + fees
                    cash -= spent
                    traded.append((t, j, n, price, fees, "rank"))
                    holdings[j] = dict(bought=t, n=n, basis=spent, div=0.0, done=False)
        for j in list(holdings):
            h = holdings[j]
            if p.paused[t, j] or h["done"] or j in pending:
                continue
            px = low[t, j]
            if not 0 < px <= min(p.close[t, j], p.opening[t, j]) + 1.0e-8:
                raise ValueError((p.codes[j], date, "unreliable low", px, p.close[t, j], p.opening[t, j]))
            line = trigger(h["basis"], h["div"], h["n"], rule.loss)
            test = p.close[t, j] if mode == "close" else px
            if test > line + 1.0e-8:
                continue
            quote = p.opening[t, j]
            can_fill = mode == "conditional" and h["bought"] < t and p.sell[t, j]
            event = dict(
                key=rule.key,
                mode=mode,
                extra=extra,
                code=str(p.codes[j]),
                entry=str(p.days[h["bought"]]),
                day=date,
                line=line,
                open=float(quote),
                low=float(px),
                close=float(p.close[t, j]),
                closed_above=bool(p.close[t, j] > line + 1.0e-8),
                at_entry=bool(h["bought"] == t),
                intraday=bool(can_fill),
                gap=bool(h["bought"] < t and quote < line - 1.0e-8),
            )
            hits.append(event)
            pending[j] = event
            if can_fill:
                sell(j, min(quote, line))
        balance = cash + sum(p.close[t, j] * h["n"] for j, h in holdings.items())
        if not np.isfinite(balance) or cash < -0.00001 or len(holdings) > 5:
            raise AssertionError("Impossible position or equity")
        equity.append(balance)
        exposure.append(1 - cash / balance)
    z = metrics(equity)
    if mode in ("close", "low_next"):
        control = s.run(a, b, rule, detail=True, trigger_lows=low if mode == "low_next" else None)
        if traded != control.orders or not np.array_equal(equity, control.nav):
            raise AssertionError("Next-session control differs from validated stop model")
    result = dict(
        key=rule.key,
        mode=mode,
        extra=extra,
        cagr=float(z["cagr"]),
        dd=float(z["dd"]),
        invested=float(100 * np.mean(exposure)),
        signals=len(hits),
        recovered=sum(r["closed_above"] for r in hits),
        entry_day=sum(r["at_entry"] for r in hits),
        gap=sum(r["gap"] for r in hits),
        intraday=sum(r["intraday"] for r in hits),
        pending=len(pending),
        tickets=len(traded),
        executed=sum(r.get("regular") is False for r in hits),
    )
    return result, hits


def main():
    s = Engine(Panel("recent"))
    p = s.p
    low = lows(p)
    records = []
    details = []
    for g in ("main", "pre", "old", "current"):
        a, b = span(p, g)
        for k in (
            "loss5",
            "loss8",
            "loss10",
            "loss12",
            "loss15",
            "half5",
            "half8",
            "half10",
            "half12",
            "half15",
        ):
            for mode, slip in [
                ("close", 0.0),
                ("low_next", 0.0),
                ("conditional", 0.0),
                ("conditional", 0.002),
                ("conditional", 0.005),
            ]:
                info, hits = scenario(s, low, a, b, INDEX[k], mode, slip)
                records.append(dict(group=g, **info))
                if g == "main":
                    details.extend(hits)
        print("complete", g, flush=True)
    table(RESULTS / "timing.csv", records)
    table(RESULTS / "timing_events.csv", details)
    save(RESULTS / "timing.json", records)


if __name__ == "__main__":
    main()
