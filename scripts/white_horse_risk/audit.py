"""Reconstruct balances, attribute the high-to-low interval and audit exit opportunities."""

from collections import defaultdict

import numpy as np

from scripts.white_horse_long.sim import Case, metrics


def positions(r, t):
    return r.positions[t - r.start - 1] if t > r.start else {}


def check(r):
    """Independently book each reported fill against opening inventory. No T+0 resales."""
    p = r.p
    by_day = defaultdict(list)
    for order in r.orders:
        by_day[order[0]].append(order[1:])
    closed = {(s["t"], s["j"]): s for s in r.stops}
    if len(closed) != len(r.stops) or len(r.orders) != r.level[-1, 8]:
        raise AssertionError("Inconsistent trade counts")
    cash = float(r.nav[0])
    shares = {}
    max_gap = 0.0
    for t in range(r.start + 1, r.end + 1):
        i = t - r.start
        div = 0.0
        for j, n in shares.items():
            div += n * p.dividends[t, j] * (1 - r.ex.dividend_tax)
            shares[j] = round(n * p.split[t, j])
        before = shares.copy()
        cash += div
        total = cost = slip = 0.0
        for j, n, fill, fee, why in by_day[t]:
            px = p.opening[t, j]
            adjusted = abs(n) * fill
            levy = 0.0005 if r.ex.actual_tax and str(p.days[t]) >= "2023-08-28" else 0.001
            expected = r.ex.cost * (max(5.0, adjusted * 0.00025) + (levy * adjusted if n < 0 else 0))
            rate = 0.001 * r.ex.cost + (r.ex.extra_sell_slip if why == "stop" else 0)
            if abs(fee - expected) > 1e-6 or abs(fill - px * (1 + np.sign(n) * rate)) > 1e-8:
                raise AssertionError("Cost or slippage mismatch")
            if n < 0:
                if -n > before.get(j, 0) or not p.sell[t, j]:
                    raise AssertionError("Ineligible sale")
                before[j] += n
            elif n == 0 or n % 100 or not p.buy[t, j]:
                raise AssertionError("Invalid opening purchase")
            if why == "stop":
                e = closed.pop((t, j))
                if not e["entry"] <= e["signal"] < e["due"] <= t or e["qty"] != -n or n >= 0:
                    raise AssertionError("Timing breach")
                marks = p.close if r.trigger_lows is None else r.trigger_lows
                if p.paused[e["signal"], j] or e["signal_price"] != marks[e["signal"], j]:
                    raise AssertionError("Missing signal close")
                if not r.ex.adv_cap and np.any(p.sell[e["due"] : t, j]):
                    raise AssertionError("Unexplained missed exit")
                if not r.ex.adv_cap and e["blocked"] != t - e["due"]:
                    raise AssertionError("Miscounted retry")
                if r.rule.streak > e["streak"] or e["trigger_ret"] > -e["cutoff"] + 1.0e-8 and e["cutoff"]:
                    raise AssertionError("Stop before threshold")
                if r.rule.trail and e["trail_loss"] < r.rule.trail - 1.0e-8:
                    raise AssertionError("Trail before threshold")
                if r.rule.run_loss and e["streak_loss"] < r.rule.run_loss - 1.0e-8:
                    raise AssertionError("Cumulative run smaller than requested")
            shares[j] = shares.get(j, 0) + n
            if not shares[j]:
                del shares[j]
            cash -= n * fill + fee
            total += adjusted
            cost += fee
            slip += n * (fill - px)
        if cash < -0.0001 or shares != positions(r, t):
            raise AssertionError("Inventory reconciliation failed")
        value = cash + sum(n * p.close[t, j] for j, n in shares.items())
        delta = max(
            abs(value - r.nav[i]),
            abs(cash - r.level[i, 5]),
            abs(total - r.level[i, 0]),
            abs(cost - r.level[i, 1]),
            abs(slip - r.level[i, 2]),
            abs(div - r.level[i, 3]),
        )
        max_gap = max(max_gap, delta)
        if delta > max(1.0e-5, 1.0e-11 * r.nav[i]) or not np.isfinite(value):
            raise AssertionError((str(p.days[t]), value, r.nav[i], delta))
    if closed:
        raise AssertionError("Unpaired stop")
    return max_gap


def check_parent(s, r):
    c = Case(size="equal" if r.rule.equal else r.book, variant=r.rule.variant)
    prev = s.selector.run(c, r.start, r.end, detail=True)
    if not np.array_equal(prev.nav, r.nav) or len(prev.trades) != len(r.orders):
        raise AssertionError("Mismatch with prior simulation")
    for (t, j, n, fill, fee, _), (date, code, sz, x, paid, _) in zip(r.orders, prev.trades):
        if (str(r.p.days[t]), str(r.p.codes[j]), n, fill, fee) != (date, code, sz, x, paid):
            raise AssertionError("Fill mismatch")
    return len(prev.nav)


def loss_path(r, hi, lo):
    """Additive simple return on initial NAV. Includes same-day costs and cash actions."""
    p = r.p
    pnl = defaultdict(float)
    for t, sign in [(hi, -1), (lo, 1)]:
        for j, n in positions(r, t).items():
            pnl[j] += sign * n * p.close[t, j]
    for t in range(hi + 1, lo + 1):
        for j, n in positions(r, t - 1).items():
            pnl[j] += n * p.dividends[t, j] * (1 - r.ex.dividend_tax)
    for t, j, n, px, fee, _ in r.orders:
        if hi < t <= lo:
            pnl[j] -= n * px + fee
    v = r.nav[hi - r.start]
    change = r.nav[lo - r.start] - v
    if abs(sum(pnl.values()) - change) > max(1e-4, 1e-10 * v):
        raise AssertionError("Peak-to-trough attribution mismatch")
    rows = sorted(
        [dict(code=str(p.codes[j]), pnl=float(g), points=float(g / v * 100)) for j, g in pnl.items()],
        key=lambda x: x["pnl"],
    )
    return dict(
        peak=str(p.days[hi]),
        trough=str(p.days[lo]),
        change=float(100 * change / v),
        down=sum(x["pnl"] < 0 for x in rows),
        up=sum(x["pnl"] > 0 for x in rows),
        stocks=rows,
    )


def worst(r):
    m = metrics(r.nav)
    peak = m["peak"] + r.start
    trough = m["trough"] + r.start
    return peak, trough


def extra_stats(r):
    v = r.nav
    a, b = worst(r)
    recovery = np.flatnonzero(v[b - r.start + 1 :] >= v[a - r.start])
    recovered = b + int(recovery[0]) + 1 if len(recovery) else None
    ret = v[1:] / v[:-1] - 1
    floor = int(np.ceil(len(ret) * 0.05))
    dd = v / np.maximum.accumulate(v) - 1
    month = r.monthly()
    return dict(
        stops=len(r.stops),
        deferred=sum(x["blocked"] > 0 for x in r.stops),
        pending=len(r.pending),
        overlap=r.overlap,
        changes=len(r.flips),
        limited=r.limited,
        falling_sessions=int(b - a),
        underwater=int((recovered or r.end) - a),
        recovered=str(r.p.days[recovered]) if recovered else None,
        cvar=float(100 * np.sort(ret)[:floor].mean()),
        worst_day=float(100 * ret.min()),
        worst_month=float(100 * month.min()),
        dd_rms=100 * float(np.sqrt((dd * dd).mean())),
        deep_days=int(np.sum(dd <= -0.15)),
        deep20=int(np.sum(dd <= -0.20)),
    )


def future(r, j, t, to):
    """Gross same-stock return, hypothetical mark at a future open. Excludes entry-day payouts."""
    if to is None or to > r.end or to <= t:
        return None
    p = r.p
    if p.paused[to, j] or p.opening[to, j] <= 0:
        return None
    qty = 1.0
    paid = 0.0
    for k in range(t + 1, to + 1):
        paid += qty * p.dividends[k, j]
        qty *= p.split[k, j]
    return float(100 * ((qty * p.opening[to, j] + paid) / p.opening[t, j] - 1))


def events(r):
    p = r.p
    for ev in r.stops:
        t, j = ev["t"], ev["j"]
        nex = next((h for h in r.reviews if h > t), None)
        normal = next((h for h, x in r.reviews.items() if h > t and j not in x[2] and p.sell[h, j]), None)
        data = {k: v for k, v in ev.items() if k not in ("t", "j", "remain", "open_equity")}
        for field in ("signal", "entry", "peak_day", "due"):
            data[field] = str(p.days[ev[field]])
        data.update(
            date=str(p.days[t]),
            code=str(p.codes[j]),
            next_date=str(p.days[nex]) if nex else None,
            normal_date=str(p.days[normal]) if normal else None,
            next_ret=future(r, j, t, nex),
            until_rank=future(r, j, t, normal),
            prior_equity=ev["open_equity"],
            opening_weight=float(100 * ev["qty"] * ev["open"] / ev["open_equity"]),
        )
        for n in (5, 10, 20):
            data[f"after{n}"] = future(r, j, t, t + n)
        yield data


def summarize_events(rows):
    result = {}
    for key in ("exit_ret", "next_ret", "until_rank", "after5", "after10", "after20"):
        arr = np.array([row[key] for row in rows if row[key] is not None], float)
        if not len(arr):
            continue
        result[key] = dict(
            n=len(arr),
            positive=int((arr > 1e-8).sum()),
            negative=int((arr < -1e-8).sum()),
            mean=float(arr.mean()),
            median=float(np.median(arr)),
            worst=float(arr.min()),
            best=float(arr.max()),
        )
    return result
