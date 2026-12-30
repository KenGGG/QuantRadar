"""Next-session stop simulation. Stock selection is identical to the parent study.

Positions, corporate actions and fees are booked at the security level. No signal
is observed before the close it uses. Forward returns are computed separately.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from math import sqrt

import numpy as np

from scripts.white_horse_long.sim import Case, Research, Result, limit_size, lots

from .rules import HOLD, Execution, Rule


@dataclass(slots=True)
class Position:
    shares: int
    entry: int
    basis: float
    payouts: float = 0.0
    previous: float = 0.0
    peak: float = 1.0
    high_day: int = -1
    streak: int = 0
    streak_start: float = 0.0
    confirm: int = 0
    stop_fraction: float = 0.0
    reduced: bool = False
    order: dict | None = None

    def reduce(self, qty):
        if not 0 < qty < self.shares:
            raise ValueError("Partial quantity must be smaller than the position")
        remaining = (self.shares - qty) / self.shares
        self.payouts *= remaining
        self.basis *= remaining
        self.shares -= qty

    def value(self, price):
        return (self.shares * price + self.payouts) / self.basis

    def observe(self, price, t, rule, ex, first_open, override=None):
        """Return an order after a NEW close only. No future market data are passed."""
        mark = self.value(price)
        if mark > self.peak:
            self.peak = mark
            self.high_day = t
        before = self.previous or (self.value(first_open) if ex.count_entry else mark)
        if mark < before - 1e-12:
            if not self.streak:
                self.streak_start = before
            self.streak += 1
        else:
            self.streak = 0
            self.streak_start = mark
        run_loss = 1 - mark / self.streak_start
        self.previous = mark
        if self.reduced or self.order:
            return
        breach = not self.stop_fraction or mark <= 1 - self.stop_fraction + 1e-12
        breach = breach and (not rule.trail or mark <= self.peak * (1 - rule.trail / 100) + 1e-12)
        breach = breach and self.streak >= rule.streak
        if rule.run_loss:
            breach = breach and run_loss + 1.0e-12 >= rule.run_loss / 100
        if override is not None:
            # Calendar-matched placebo only. Never part of an actual rule.
            breach = override
        self.confirm = self.confirm + 1 if breach else 0
        if self.confirm >= ex.confirm:
            self.order = dict(
                entry=int(self.entry),
                signal=int(t),
                due=int(t + 1 + ex.stop_lag),
                signal_price=float(price),
                trigger_ret=float((mark - 1) * 100),
                streak=self.streak,
                streak_loss=float(run_loss * 100),
                peak_day=int(self.high_day),
                peak_ret=float((self.peak - 1) * 100),
                trail_loss=float((1 - mark / self.peak) * 100),
                cutoff=float(100 * self.stop_fraction) if override is None else 0.0,
                blocked=0,
                previous_shares=int(self.shares),
                remain=None,
            )


def expense(value, buy, day, ex):
    sell_tax = 0.0005 if ex.actual_tax and day >= "2023-08-28" else 0.001
    return (max(5.0, 0.00025 * value) + (0 if buy else sell_tax * value)) * ex.cost


class Engine:
    def __init__(self, p):
        self.p = p
        self.selector = Research(p)

    @lru_cache(maxsize=200)
    def plan(self, a, b, variant, ex_shift, ex_lag, names, frequency):
        return self.selector.reviews(
            a, b, Case(n=names, freq=frequency, variant=variant, shift=ex_shift, lag=ex_lag)
        )

    @lru_cache(maxsize=25000)
    def vol(self, t, j):
        """20 prior daily total returns as of the opening fill date."""
        p = self.p
        if t < 21:
            raise ValueError("Need 21 prior closes")
        ix = slice(t - 20, t)
        prices = p.close[t - 21 : t - 1, j]
        ok = (prices > 0) & ~p.paused[ix, j]
        if ok.sum() < 10:
            return 0.025
        ret = (p.close[ix, j] * p.split[ix, j] + p.dividends[ix, j])[ok] / prices[ok] - 1
        return float(np.std(ret, ddof=1))

    @lru_cache(maxsize=48)
    def reference_vol(self, a, b, book, ex, variant):
        anchor = HOLD if variant == "base" else Rule("matched", "对照", "基准", variant=variant)
        r = self.run(a, b, anchor, book=book, ex=ex)
        ret = r.nav[1:] / r.nav[:-1] - 1
        return {
            t: float(np.std(ret[t - a - 61 : t - a - 1], ddof=1) * sqrt(250))
            for t in r.reviews
            if t - a > 60
        }

    def allocation(self, t, rule, vol, risk_off):
        if rule.account:
            return 0.50 if risk_off else 1.0
        if rule.vol_target:
            sigma = vol.get(t, 0.0)
            return min(1.0, rule.vol_target / (sigma * 100)) if sigma > 0 else 1.0
        if rule.trend:
            x = self.p.csi[t - rule.trend : t]
            return 0.5 if x[-1] < np.mean(x) else 1.0
        if rule.equal:
            return rule.equal * 0.01
        return 1.0

    def run(
        self,
        a,
        b,
        rule: Rule = HOLD,
        *,
        book="strict",
        ex=Execution(),
        detail=False,
        prescribed=None,
        annual_limits=None,
        trigger_lows=None,
    ):
        if book not in ("strict", "legacy") or b <= a:
            raise ValueError("Invalid run setup")
        if book == "legacy" and rule.reweight:
            raise ValueError("Equal-weight risk overlays require strict book")
        if (
            rule.reweight
            and rule.individual
            and (
                not rule.half
                or not rule.loss
                or rule.streak
                or rule.trail
                or rule.run_loss
                or rule.vol_stop
                or rule.account
            )
        ):
            raise ValueError("Resizing only supports the one-time cost reduction")
        if rule.half and not rule.individual:
            raise ValueError("Partial stop requires a signal")
        if (prescribed is not None or annual_limits is not None) and not rule.half:
            raise ValueError("Diagnostic overrides require a one-time partial reduction")
        if trigger_lows is not None and (
            not rule.loss or rule.trail or rule.streak or rule.vol_stop or rule.run_loss
        ):
            raise ValueError("Daily lows can only be used for a fixed cost threshold")
        if (
            ex.names < 1
            or ex.cost < 0
            or min(ex.stop_lag, ex.lag, ex.cooldown, ex.shift) < 0
            or ex.confirm < 1
            or ex.extra_sell_slip < 0
            or not 0 <= ex.dividend_tax <= 1
        ):
            raise ValueError("Invalid execution input")
        p = self.p
        op, cl = p.opening, p.close
        dates = p.days
        vol = self.reference_vol(a, b, book, ex, rule.variant) if rule.vol_target else {}
        reviews = self.plan(a, b, rule.variant, ex.shift, ex.lag, ex.names, ex.frequency)
        active = {}
        cash = 1_000_000.0
        nav = np.empty(b - a + 1)
        nav[0] = cash
        level = np.zeros((len(nav), 10))
        level[0, 5] = cash
        tickets = limited = overlap = 0
        rights, stops, orders, flips = [], [], [], []
        positions = [] if detail else None
        equity_peak = cash
        risk_off = False
        switch = None
        waiting = set()
        frozen = {}
        reserved = {}
        locked_cash = 0.0
        locked_slots = 0
        state = None
        for t in range(a + 1, b + 1):
            i = t - a
            day = dates[t]
            daily_flow = daily_cost = daily_slip = daily_div = 0.0
            events = self.selector.events[t]
            if events:
                for j, h in active.items():
                    if j in events:
                        factor, div, right = events[j]
                        if right:
                            rights.append([str(day), str(p.codes[j]), "配股权未行使"])
                        credit = h.shares * div * (1 - ex.dividend_tax)
                        cash += credit
                        h.payouts += credit
                        daily_div += credit
                        if factor != 1:
                            before = h.shares
                            h.shares = int(round(before * factor))
                            if h.order and h.order["remain"] is not None:
                                h.order["remain"] = int(round(h.order["remain"] * factor))

            is_review = t in reviews
            if is_review:
                locked_cash = 0.0
                locked_slots = 0
                _, state, seq, _, _ = reviews[t]
                waiting.clear()
            else:
                seq = ()
            changing = switch is not None and t >= switch["due"]
            if changing:
                risk_off = switch["reduce"]
                flips.append(dict(**switch, at=t))
                switch = None
                waiting.clear()
            rebalance = is_review or changing
            if rebalance:
                fraction = self.allocation(t, rule, vol, risk_off)
                initial = cash + sum(op[t, j] * h.shares for j, h in active.items())
                target = 0.99 * initial * fraction / ex.names
                single = initial * rule.cap / 100 if rule.cap else None
            # Ordinary removals and forced exits happen before new orders.
            for j, h in list(active.items()):
                normal = is_review and j not in seq
                due = h.order is not None and t >= h.order["due"]
                trim = rebalance and (rule.reweight or rule.cap)
                if not (normal or due or trim or j in waiting):
                    continue
                price = op[t, j]
                if normal:
                    reason = "rank"
                    need = h.shares
                elif due:
                    reason = "stop"
                    if h.order["remain"] is None:
                        h.order["remain"] = (h.shares // 200) * 100 if rule.half else h.shares
                        if not h.order["remain"]:
                            h.order["remain"] = h.shares
                    need = h.order["remain"]
                else:
                    reason = "risk" if rule.account else ("cap" if rule.cap else "size")
                    budget = single if rule.cap else target * (0.5 if h.reduced else 1.0)
                    want = lots(price, budget, ex.cost)
                    need = h.shares - want
                    if need <= 0:
                        waiting.discard(j)
                        continue
                if not p.sell[t, j]:
                    if due:
                        h.order["blocked"] += 1
                    if rule.account and risk_off and not normal:
                        waiting.add(j)
                    continue
                qty = limit_size(p, t, j, need, ex.adv_cap)
                limited += int(qty < need)
                if qty <= 0:
                    if due:
                        h.order["blocked"] += 1
                    continue
                slip_rate = 0.001 * ex.cost + (ex.extra_sell_slip if reason == "stop" else 0)
                fill = price - price * slip_rate
                value = qty * fill
                fees = expense(value, False, day, ex)
                net = value - fees
                cash += net
                daily_flow += value
                daily_cost += fees
                daily_slip += qty * (price - fill)
                tickets += 1
                waiting.discard(j)
                if detail:
                    orders.append((t, j, -qty, float(fill), float(fees), reason))
                if normal and h.order:
                    overlap += 1
                    h.order = None
                if reason == "stop":
                    event = h.order
                    event["remain"] -= qty
                    proportion = qty / h.shares
                    exit_ret = (net + proportion * h.payouts) / (proportion * h.basis) - 1
                    stops.append(
                        dict(
                            **event,
                            t=t,
                            j=j,
                            qty=qty,
                            open=float(price),
                            fill=float(fill),
                            exit_ret=float(100 * exit_ret),
                            net=float(net),
                            fee=float(fees),
                            open_equity=float(nav[i - 1]),
                            state=state,
                            complete=event["remain"] == 0,
                        )
                    )
                    if ex.reserve and rule.half and qty < h.shares:
                        reserved[j] = reserved.get(j, 0.0) + net
                    elif is_review and ex.cash_on_exit:
                        locked_cash += net
                        locked_slots += int(qty == h.shares)
                    frozen[j] = t + ex.cooldown
                    if event["remain"] == 0:
                        h.order = None
                        h.reduced = True
                if qty == h.shares:
                    del active[j]
                    reserved.pop(j, None)
                else:
                    h.reduce(qty)

            if rebalance:
                slots = ex.names - len(active) - locked_slots
                purchasing = seq if is_review else tuple(active)
                if slots > 0 or rule.reweight:
                    unavailable = locked_cash + sum(reserved.values())
                    budget = target if rule.reweight else 0.99 * max(0.0, cash - unavailable) / slots
                    if rule.cap:
                        budget = min(budget, single)
                    for rank, j in enumerate(purchasing):
                        if not rule.reweight:
                            if rank >= ex.names or (
                                book == "strict" and len(active) + locked_slots >= ex.names
                            ):
                                break
                            if j in active:
                                continue
                        elif j not in active and (rank >= ex.names or len(active) >= ex.names):
                            continue
                        if j in active and (active[j].reduced or active[j].order):
                            continue
                        if (
                            frozen.get(j, -1) >= t
                            or not p.buy[t, j]
                            or ((ex.lag or not is_review) and not p.pool[t, j])
                        ):
                            continue
                        if changing and risk_off and not is_review:
                            continue
                        price = op[t, j]
                        available = max(0.0, cash - unavailable)
                        qty = lots(price, min(available, budget), ex.cost)
                        if rule.reweight:
                            existing = active[j].shares if j in active else 0
                            # A split can leave odd shares. Round the incremental BUY, not just its target.
                            delta = lots(price, budget, ex.cost) - existing
                            qty = min((delta // 100) * 100, lots(price, available, ex.cost))
                        if qty <= 0:
                            continue
                        if ex.adv_cap:
                            allowed = limit_size(p, t, j, qty, ex.adv_cap)
                            limited += int(allowed < qty)
                            qty = allowed
                            if qty <= 0:
                                continue
                        fill = price + price * (0.001 * ex.cost)
                        value = qty * fill
                        fees = expense(value, True, day, ex)
                        cash -= value + fees
                        daily_flow += value
                        daily_cost += fees
                        daily_slip += qty * (fill - price)
                        tickets += 1
                        if detail:
                            orders.append(
                                (t, j, qty, float(fill), float(fees), "rank" if j not in active else "size")
                            )
                        if j in active:
                            active[j].shares += qty
                            active[j].basis += value + fees
                        else:
                            cutoff = rule.loss / 100
                            if annual_limits is not None:
                                cutoff = annual_limits[int(str(day)[:4])] / 100
                            if rule.vol_stop:
                                cutoff = min(0.20, max(0.05, rule.vol_stop * self.vol(t, j)))
                            active[j] = Position(qty, t, value + fees, stop_fraction=cutoff, high_day=t)
            if cash < -0.00001 or (book == "strict" and len(active) > ex.names):
                raise ValueError(f"Cash or position limit broken at {day}")
            marks = []
            for j, h in active.items():
                close = cl[t, j]
                marks.append(close * h.shares)
                if (
                    rule.individual
                    and not p.paused[t, j]
                    and close > 0
                    and (h.entry, j) not in ex.skip_lots
                ):
                    if annual_limits is not None and not h.stop_fraction:
                        continue
                    override = None if prescribed is None else (t, j) in prescribed
                    mark = close if trigger_lows is None else trigger_lows[t, j]
                    if not 0 < mark <= close:
                        raise ValueError("Invalid signal mark")
                    h.observe(mark, t, rule, ex, op[t, j], override)
            nav[i] = cash + sum(marks)
            if not nav[i] > 0:
                raise ValueError("Impossible net asset value")
            if detail:
                positions.append({j: h.shares for j, h in active.items()})
            level[i] = (
                daily_flow,
                daily_cost,
                daily_slip,
                daily_div,
                len(active),
                cash,
                max(marks, default=0) / nav[i],
                sum(v * v for v in marks) / nav[i] ** 2,
                tickets,
                {"cold": 1, "warm": 2, "hot": 3}.get(state, 0),
            )
            if rule.account:
                equity_peak = max(equity_peak, nav[i])
                loss = 100 * (1 - nav[i] / equity_peak)
                if switch is None and (
                    (not risk_off and loss >= rule.account) or (risk_off and loss <= rule.account * 0.5)
                ):
                    switch = dict(reduce=not risk_off, signal=t, due=t + 1 + ex.stop_lag, dd=float(-loss))
        r = Result(p, a, b, nav, level)
        r.trigger_lows = trigger_lows
        r.stops = stops
        r.flips = flips
        r.overlap = overlap
        r.pending = [dict(j=j, **h.order) for j, h in active.items() if h.order]
        r.reviews = reviews
        r.rights = rights
        r.orders = orders
        r.positions = positions
        r.limited = limited
        r.book, r.rule, r.ex = book, rule, ex
        return r
