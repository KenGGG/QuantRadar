"""Portfolio simulator for the comparison grid, with independent ledger checks."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from math import sqrt

import numpy as np

from . import MAIN_END
from .panel import Panel as Panel

REGIMES = {
    "base": "220日 20/90",
    "rare": "220日 15/95",
    "wide": "220日 25/85",
    "broad": "220日 30/80",
    "short": "120日 20/90",
    "year": "250日 20/90",
    "percentile": "220日分位 20/90",
    "fresh": "中间直接判温",
    "trend": "均线确认",
}
CONTROL = {"cold": "始终冷", "warm": "始终温", "hot": "始终热", "nohot": "遇热改温"}
FREQ = {"W": "每周", "B": "隔周", "M": "每月", "Q": "每季"}
NAMES = {"cold": "冷", "warm": "温", "hot": "热"}
GATES = {"cold": (2.0, 1.5, -15.0), "warm": (1.0, 2.0, 0.0), "hot": (0.5, 3.0, 20.0)}
PARAMS = dict(
    rare=(220, 0.15, 0.95),
    wide=(220, 0.25, 0.85),
    broad=(220, 0.30, 0.80),
    short=(120, 0.2, 0.9),
    year=(250, 0.2, 0.9),
)


@dataclass(frozen=True)
class Case:
    n: int = 5
    freq: str = "M"
    rule: str = "base"
    size: str = "strict"  # original version may add a sixth, equal resizes old positions
    variant: str = "base"
    buffer: int = 1
    cost: float = 1.0
    shift: int = 0
    lag: int = 0
    omit: tuple = ()
    seed: int = 0
    actual_tax: bool = False
    div_tax: float = 0.0
    daily_state: bool = False
    adv_cap: float = 0.0  # optional fraction of preceding 20-session mean volume per order

    @property
    def key(self):
        return f"{self.rule}-{self.n}-{self.freq}-{self.size}"


def temperature(closes, previous, rule):
    """Use closes strictly through the signal cutoff; evaluate memory on review dates."""
    if rule in GATES:
        return rule
    window, low, high = PARAMS.get(rule, (220, 0.20, 0.90))
    x = closes[-window:]
    if len(x) != window or not np.all(x > 0):
        raise ValueError("Missing signal warmup")
    floor, ceiling = float(x.min()), float(x.max())
    smooth = sum(x[-5:]) / 5
    height = (smooth - floor) / (ceiling - floor) if ceiling > floor else 0.5
    if rule == "percentile":
        height = ((x < smooth).sum() + 0.5 * (x == smooth).sum()) / len(x)
    if height < low:
        state = "cold"
    elif height > high:
        state = "hot"
    elif rule == "fresh" or x[-60:].max() / floor > 1.20:
        state = "warm"
    else:
        state = previous
    if rule == "trend" and state != "warm":
        ma = np.mean(x[-200:])
        if (state == "cold" and smooth >= ma) or (state == "hot" and smooth <= ma):
            return "warm"
    return state


def schedule(p, start, end, freq, shift=0):
    """The close at start is the initial cash point. Always buy on the next session."""
    if freq == "D":
        return np.arange(start + 1, end + 1, dtype=int)
    if freq in ("W", "B"):
        periods = (p.ordinal - 1 - shift) // 7
        if freq == "B":
            periods = (periods - periods[start + 1]) // 2
        shift = 0
    elif freq == "H":
        periods = p.month * 2 + (p.day >= 16)
    else:
        periods = p.month // {"M": 1, "2M": 2, "Q": 3, "Y": 12}[freq]
    change = np.flatnonzero(periods[1:] != periods[:-1]) + 1
    # Day offsets shift the actual review, including its information cutoff.
    later = change[change > start + 1] + shift
    return np.r_[start + 1, later[later <= end]].astype(int)


def lots(price, budget, scale=1.0):
    fill = price * (1 + 0.001 * scale)
    if fill <= 0 or budget <= 5.0 * scale:
        return 0
    qty = min((budget - 5.0 * scale) / fill, budget / (fill * (1 + 0.00025 * scale)))
    return int(qty // 100) * 100


def limit_size(p, t, j, quantity, cap):
    if not cap:
        return quantity
    if not 0 < cap <= 1 or t < 20:
        raise ValueError("Invalid volume window")
    bound = np.mean(p.volume[t - 20 : t, j]) * cap
    if not np.isfinite(bound) or bound <= 0:
        return 0
    return quantity if quantity <= bound else int(bound // 100) * 100


class Research:
    def __init__(self, p):
        self.p = p
        self.events = [{} for d in p.days]
        for t, j in zip(*np.where(p.action)):
            self.events[t][j] = (p.split[t, j], p.dividends[t, j], p.allot[t, j])
        self._extras = None

    def extras(self):
        if self._extras is None:
            from .extras import load_extras

            self._extras = load_extras(self.p)
        return self._extras

    @lru_cache(maxsize=10000)
    def sorted_pool(self, t, state, variant):
        p = self.p
        pb, roa, roe, growth, adjusted, inflow, _, _ = p.fin[t].T
        if state == "cold" and variant != "raw":
            pb = pb.round(2)
        hot = state == "hot"
        cf_min, roe_min, growth_min = GATES[state]
        mask = p.valid[t].copy()
        val = pb > 3 if hot else (pb > 0) & (pb < 1)
        if variant not in ("no_value", "no_pb_gate", "relative"):
            mask &= val
        if variant != "no_profit":
            mask &= roe > roe_min
        if variant != "no_growth":
            mask &= growth > growth_min
        with np.errstate(invalid="ignore", divide="ignore"):
            if variant != "no_cash":
                mask &= (inflow > 0) & (adjusted > 0)
                if variant not in ("no_ratio", "net_cash", "cash_yield"):
                    mask &= inflow / adjusted > cf_min
            rank = roa if hot or variant in ("no_value", "roa") else roa / pb
            if variant == "cheap":
                rank = growth if hot else -pb
            if variant == "no_roa":
                rank = roe if hot else roe / pb
            if variant == "no_fin":
                mask &= p.sector[t] != 7
            if variant in ("net_cash", "cash_yield", "earnings", "cfo_pos", "ep"):
                e = self.extras()
                if variant == "net_cash":
                    mask &= e["net_cash"][t] > 0
                if variant == "cash_yield":
                    mask &= e["net_cash"][t] / adjusted > 0.8
                if variant == "cfo_pos":
                    mask &= e["ttm_cfo"][t] > 0
                if variant in ("earnings", "ep") and not hot:
                    rank = e["ep"][t]
                    mask &= rank > 0
            if variant == "relative" and not hot:
                for sector in range(11):
                    sel = (p.sector[t] == sector) & p.valid[t]
                    if sel.any():
                        mask[sel] &= pb[sel] < np.median(pb[sel])
            elif variant == "relative" and hot:
                mask &= val
        ok = np.flatnonzero(mask & np.isfinite(rank))
        seq = ok[np.argsort(-rank[ok], kind="stable")]
        if variant in ("sector2", "sector1"):
            count, out = defaultdict(int), []
            for j in seq:
                k = p.sector[t, j]
                if count[k] < int(variant[-1]):
                    out.append(j)
                    count[k] += 1
            seq = out
        return tuple(map(int, seq))

    @lru_cache(maxsize=10000)
    def states(self, start, end, freq, rule, shift, daily_state):
        p = self.p
        ts = schedule(p, start, end, freq, shift)
        prev = "warm"
        out = {}
        for t in range(start + 1, end + 1) if daily_state else ts:
            prev = temperature(p.csi[:t], prev, rule)
            out[int(t)] = "warm" if rule == "nohot" and prev == "hot" else prev
        return {int(t): out[int(t)] for t in ts}

    def reviews(self, start, end, case):
        p = self.p
        events = {}
        for t, state in self.states(start, end, case.freq, case.rule, case.shift, case.daily_state).items():
            if t + case.lag > end:
                continue
            seq = self.sorted_pool(t, state, case.variant)
            if case.omit:
                seq = tuple(i for i in seq if str(p.codes[i]) not in case.omit)
            if case.seed and seq:
                # Independent, reproducible conditional test of the within-screen ranking.
                rng = np.random.default_rng([case.seed, int(p.ordinal[t])])
                seq = tuple(map(int, rng.permutation(seq)))
            events[t + case.lag] = (t, state, seq[: case.n + case.buffer], len(seq), case)
        return events

    def run(self, case=Case(), start=None, end=None, *, detail=False, overrides=None, capital=1_000_000.0):
        p = self.p
        start = p.start if start is None else start
        end = p.through(MAIN_END) if end is None else end
        reviews = self.reviews(start, end, case) if overrides is None else overrides
        cash, pos, state = capital, {}, None
        nav = np.empty(end - start + 1)
        nav[0] = cash
        level = np.zeros((len(nav), 10))
        trades, decisions = [], []
        pnl, gross, crowd = defaultdict(float), defaultdict(float), defaultdict(float)
        states, audit = [], []
        # Costs, cashflows and log attribution are computed from actual fills.
        op, cl, buy, sell = p.opening, p.close, p.buy, p.sell
        total_tickets = limited = 0
        risk_events = []
        for t in range(start + 1, end + 1):
            u = t - start
            flow = gross_div = cost = slip = 0.0
            d = self.events[t]
            if detail:
                before = pos.copy()
                credit, daily = defaultdict(float), defaultdict(float)
            if d:
                for j, n in pos.items():
                    event = d.get(j)
                    if event:
                        factor, bonus, right = event
                        if right:
                            risk_events.append([str(p.days[t]), str(p.codes[j]), "配股权未行使"])
                        div = bonus * n * (1 - case.div_tax)
                        gross_div += div
                        cash += div
                        if factor != 1.0:
                            pos[j] = int(round(n * factor))
                        if detail:
                            credit[j] += div
            if t in reviews:
                signal, state, seq, eligible, case = reviews[t]
                size, n, scale = case.size, case.n, case.cost
                if detail:
                    decisions.append(
                        dict(
                            date=str(p.days[t]),
                            asof=str(p.days[signal - 1]),
                            state=state,
                            eligible=eligible,
                            selected=[str(p.codes[k]) for k in seq],
                        )
                    )
                if size == "equal":
                    target = 0.99 * (cash + sum(op[t, j] * qty for j, qty in pos.items())) / n
                for j, qty in list(pos.items()):
                    desired = 0
                    if j in seq:
                        if size != "equal":
                            continue
                        desired = lots(op[t, j], target, scale)
                    if qty <= desired or not sell[t, j]:
                        continue
                    volume = limit_size(p, t, j, qty - desired, case.adv_cap)
                    limited += int(volume < qty - desired)
                    if volume <= 0:
                        continue
                    desired = qty - volume
                    price = op[t, j]
                    fill = price - price * (0.001 * scale)
                    value = volume * fill
                    stamp = 0.0005 if case.actual_tax and p.days[t] >= "2023-08-28" else 0.001
                    fees = (max(5.0, value * 0.00025) + value * stamp) * scale
                    cash += value - fees
                    cost += fees
                    slip += volume * (price - fill)
                    flow += value
                    total_tickets += 1
                    if detail:
                        credit[j] += value - fees
                        trades.append((str(p.days[t]), str(p.codes[j]), -volume, fill, fees, state))
                    if desired:
                        pos[j] = desired
                    else:
                        del pos[j]
                slots = n - len(pos)
                if slots > 0 or size == "equal":
                    budget = target if size == "equal" else 0.99 * cash / slots
                    for k, j in enumerate(seq):
                        if size != "equal":
                            if k >= n or (size == "strict" and len(pos) >= n):
                                break
                            if j in pos:
                                continue
                        elif j not in pos and (k >= n or len(pos) >= n):
                            continue
                        if not buy[t, j] or (case.lag and not p.pool[t, j]):
                            continue
                        price = op[t, j]
                        if size == "equal":
                            delta = lots(price, budget, scale) - pos.get(j, 0)
                            volume = min(delta, lots(price, cash, scale))
                        else:
                            volume = lots(price, min(cash, budget), scale)
                        if volume > 0 and case.adv_cap:
                            permitted = limit_size(p, t, j, volume, case.adv_cap)
                            limited += int(permitted < volume)
                            volume = permitted
                        if volume <= 0:
                            continue
                        fill = price + price * (0.001 * scale)
                        value = volume * fill
                        fees = max(5.0, value * 0.00025) * scale
                        cash -= value + fees
                        cost += fees
                        slip += volume * (fill - price)
                        flow += value
                        total_tickets += 1
                        pos[j] = pos.get(j, 0) + volume
                        if detail:
                            credit[j] -= value + fees
                            trades.append((str(p.days[t]), str(p.codes[j]), volume, fill, fees, state))
                if cash < -1e-5:
                    raise ValueError(f"Overdrawn on {p.days[t]}: {cash}")
            amounts = [qty * cl[t, j] for j, qty in pos.items()]
            equity = cash + sum(amounts)
            nav[u] = equity
            weight2 = sum(v * v for v in amounts) / equity**2
            level[u] = (
                flow,
                cost,
                slip,
                gross_div,
                len(pos),
                cash,
                max(amounts, default=0) / equity,
                weight2,
                total_tickets,
                {"cold": 1, "warm": 2, "hot": 3}.get(state, 0),
            )
            if detail:
                pp = nav[u - 1]
                for j in before.keys() | pos.keys():
                    change = pos.get(j, 0) * cl[t, j] - before.get(j, 0) * cl[t - 1, j] + credit[j]
                    daily[j] = change
                    pnl[j] += change
                    if pos.get(j, 0):
                        crowd[j] += pos[j] * cl[t, j] / equity
                if abs(sum(daily.values()) - (equity - pp)) > 0.0001:
                    raise ValueError(f"Arithmetic reconciliation failed at {p.days[t]}")
                # Exact additive log contributions, not the sum of simple period returns.
                k = 1 / pp if equity == pp else np.log(equity / pp) / (equity - pp)
                for j, y in daily.items():
                    gross[j] += k * y
                states.append(state)
                audit.append({str(p.codes[j]): int(q) for j, q in pos.items()})
        if not np.isfinite(nav).all() or np.any(nav <= 0):
            raise ValueError("Invalid NAV")
        r = Result(p, start, end, nav, level)
        r.rights = risk_events
        r.limited = limited
        if detail:
            r.decisions, r.trades, r.states, r.hold = decisions, trades, states, audit
            r.stocks = sorted(
                [
                    dict(
                        code=str(p.codes[j]),
                        pnl=float(y),
                        logpt=float(gross[j] * 100),
                        weight=float(crowd[j] / (end - start) * 100),
                    )
                    for j, y in pnl.items()
                ],
                key=lambda x: -x["pnl"],
            )
            if (
                abs(sum(pnl.values()) - (nav[-1] - nav[0])) > 0.001
                or abs(sum(gross.values()) - np.log(nav[-1] / nav[0])) > 1.0e-8
            ):
                raise ValueError("Cumulative P&L mismatch")
        return r


def metrics(nav):
    nav = np.array(nav, float)
    r = nav[1:] / nav[:-1] - 1.0
    n = len(nav)
    dd = nav / np.maximum.accumulate(nav) - 1.0
    trough = int(np.argmin(dd))
    peak = int(np.argmax(nav[: trough + 1]))
    vol = r.std(ddof=1) * sqrt(250.0) if len(r) > 1 else 0.0
    ann = (nav[-1] / nav[0]) ** (250 / n) - 1.0
    return dict(
        total=100 * (nav[-1] / nav[0] - 1.0),
        cagr=100 * ann,
        vol=100 * vol,
        dd=100 * dd[trough],
        sharpe=float((250 * r.mean() - 0.02) / vol if vol else 0.0),
        calmar=float(ann / -dd[trough] if dd[trough] < 0 else 0.0),
        peak=peak,
        trough=trough,
    )


class Result:
    def __init__(self, p, start, end, nav, level):
        self.p, self.start, self.end = p, start, end
        self.nav, self.level = nav, level

    def stats(self, start=None, end=None):
        a = (self.start if start is None else start) - self.start
        b = (self.end if end is None else end) - self.start
        if not 0 <= a < b < len(self.nav):
            raise ValueError((a, b))
        nav = self.nav[a : b + 1]
        x = self.level[a + 1 : b + 1]
        v = metrics(nav)
        v.update(
            peak=str(self.p.days[self.start + a + v["peak"]]),
            trough=str(self.p.days[self.start + a + v["trough"]]),
            start=str(self.p.days[self.start + a]),
            end=str(self.p.days[self.start + b]),
            days=len(nav),
            final=float(nav[-1]),
            tickets=int(self.level[b, 8] - self.level[a, 8]),
            turnover=float((x[:, 0] / nav[:-1]).mean() * 125),
            drag=float(((x[:, 1] + x[:, 2]) / nav[:-1]).mean() * 25000),
            fees=float(x[:, 1].sum()),
            slip=float(x[:, 2].sum()),
            div=float(x[:, 3].sum()),
            mean_n=float(x[:, 4].mean()),
            max_n=int(x[:, 4].max()),
            invested=float(100 * (1 - (x[:, 5] / nav[1:]).mean())),
            largest=float(100 * x[:, 6].max()),
            avg_largest=float(100 * x[:, 6].mean()),
            neff=float(1.0 / x[:, 7].mean() if x[:, 7].mean() else 0.0),
            rights=sum(
                1
                for day, _, _ in self.rights
                if self.p.days[self.start + a] < day <= self.p.days[self.start + b]
            ),
        )
        return v

    def monthly(self):
        v = np.r_[0, self.ends()]
        return self.nav[v[1:]] / self.nav[v[:-1]] - 1

    def ends(self):
        months = self.p.month[self.start + 1 : self.end + 1]
        return np.r_[np.flatnonzero(months[1:] != months[:-1]) + 1, len(months)]
