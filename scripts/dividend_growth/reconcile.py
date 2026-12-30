"""Account audit. Reference order IDs are never passed to the stock selector."""

from collections import Counter
from datetime import date
from math import floor

import numpy as np
import pandas as pd
from common import CASH, START, export, reference
from market import Market


def repair(m, verbose=False):
    x = reference()
    raw = reference(True)
    dupe = raw[raw.id.duplicated(keep=False)]
    missing = []
    held = set()
    for t in x.itertuples():
        if t.side == "BUY":
            assert t.sym not in held
            held.add(t.sym)
        elif t.sym in held:
            held.remove(t.sym)
        else:
            missing.append(t)
    counts = Counter(dupe[dupe.id.duplicated()].d)
    assert len(missing) == sum(counts.values())
    rows = []
    for t in missing:
        i = m.ids[t.sym]
        fits = []
        for d, c in counts.items():
            j = m.dmap[d]
            k = m.dmap[t.d]
            if d >= t.d or c <= 0:
                continue
            assert m.split[i, j + 1 : k + 1].sum() == 0
            div = m.ex[i, j + 1 : k + 1].sum() * t.qty
            opening = m.op[i, j]
            px = opening * 1.001
            amt = t.qty * px
            fee = amt * 0.00025
            if abs(-t.amt - amt - fee + div - t.pnl) < 0.01:
                fits.append((d, opening, px, amt, fee))
        assert len(fits) == 1
        d, op, px, amt, fee = fits[0]
        counts[d] -= 1
        rows.append(
            {
                "d": d,
                "date": d + " 09:31:00",
                "sym": t.sym,
                "side": "BUY",
                "px": px,
                "qty": t.qty,
                "amt": amt,
                "fee": fee,
                "cost": fee,
                "id": None,
                "seq": 0,
                "raw": op,
                "source": "推定补入",
            }
        )
    x["source"] = "原文件去重"
    r = pd.concat([x, pd.DataFrame(rows)], ignore_index=True)
    r = r.sort_values(["d", "side", "seq", "sym"], ascending=[True, False, True, True]).reset_index(
        drop=True
    )
    assert len(r) == len(raw)
    r["open"] = [m.op[m.ids[t.sym], m.dmap[t.d]] for t in r.itertuples()]
    assert np.allclose(r.open, r.raw, atol=1e-7, rtol=0)
    assert np.allclose(r.fee, r.amt.abs() * 0.00025, atol=1e-7, rtol=0)
    assert np.allclose(r.cost, r.fee, atol=1e-7, rtol=0)
    if verbose:
        export(dupe[["seq", "d", "sym", "side", "qty", "px", "amt", "cost"]], "duplicate_rows")
        export(
            r[["d", "sym", "side", "qty", "px", "amt", "cost", "pnl", "open", "source"]],
            "reconciled_orders",
        )
    return r


def stats(values, dates, base=CASH):
    z = np.array([base, *values], dtype=float) / base
    r = z[1:] / z[:-1] - 1
    dd = z / np.maximum.accumulate(z) - 1
    low = dd.argmin()
    high = z[: low + 1].argmax()
    recovery = np.flatnonzero((np.arange(len(z)) > low) & (z >= z[high]))
    vol = r.std(ddof=1) * np.sqrt(250)
    yr = (date.fromisoformat(dates[-1]) - date.fromisoformat(dates[0])).days / 365.2425
    return {
        "final": z[-1] * base,
        "cum": z[-1] - 1,
        "annual": z[-1] ** (250 / len(r)) - 1,
        "cagr": z[-1] ** (1 / max(yr, 1 / 365.2425)) - 1,
        "dd": dd[low],
        "peak": dates[max(0, high - 1)],
        "low": dates[max(0, low - 1)],
        "recovery": dates[recovery[0] - 1] if len(recovery) else None,
        "vol": vol,
        "sharpe": (r.mean() * 250 - 0.04) / vol if vol else 0,
        "calmar": (z[-1] ** (250 / len(r)) - 1) / (-dd[low]) if dd[low] else 0,
    }


def audit(m, x, verbose=True):
    by_day = {d: list(g.itertuples()) for d, g in x.groupby("d")}
    cash = CASH
    fixed_tax = 0.0
    book = {}
    hold = {}
    daily = []
    sales = []
    buys = []
    events = []
    basket = {}
    total_tax = 0
    postax = 0
    costs = 0
    slippage = 0
    gross_div = 0
    month = set(m.months(START))
    for j in range(m.dmap[START], len(m.days)):
        d = m.days[j]
        for s, b in list(book.items()):
            i = m.ids[s]
            if i not in m.actions.get(j, {}):
                continue
            c, spl, ri, _rp = m.actions[j][i]
            assert not ri, (d, s)
            amt = b["q"] * c
            gross_div += amt
            events.append((s, d, b["q"], amt, spl))
            cash += amt
            b["div"] += amt
            b["q"] = round(b["q"] * (1 + spl))
        actions = by_day.get(d, [])
        sales_today = [t for t in actions if t.side == "SALE"]
        bought = [t for t in actions if t.side == "BUY"]
        for t in sales_today:
            b = book.pop(t.sym)
            assert b["q"] == t.qty, (d, t.sym, b, t.qty)
            net = -t.amt - t.cost - b["basis"] + b["div"]
            gap = net + t.cost - t.pnl
            i = m.ids[t.sym]
            day2up = m.cl[i, j - 2] >= m.up[i, j - 2] - 1e-8
            day1up = m.cl[i, j - 1] >= m.up[i, j - 1] - 1e-8
            age = (date.fromisoformat(d) - date.fromisoformat(b["buy"])).days
            divtax = b["div"] * (
                0.2
                if pd.Timestamp(d) <= pd.Timestamp(b["buy"]) + pd.DateOffset(months=1)
                else 0.1
                if pd.Timestamp(d) <= pd.Timestamp(b["buy"]) + pd.DateOffset(years=1)
                else 0
            )
            postax += divtax
            sales.append(
                {
                    "sym": t.sym,
                    "buy": b["buy"],
                    "sell": d,
                    "qty": t.qty,
                    "days": age,
                    "div": b["div"],
                    "net": net,
                    "reported": t.pnl,
                    "pnl_error": gap,
                    "ret": net / b["basis"],
                    "sell_fee": t.cost,
                    "monthly": j in month,
                    "t2_up": day2up,
                    "t1_up": day1up,
                    "crack": day2up and not day1up,
                    "div_tax": divtax,
                }
            )
            cash -= t.amt + t.cost - t.amt * 0.001
            fixed_tax -= t.amt * 0.001
            total_tax += -t.amt * (0.001 if d < "2023-08-28" else 0.0005)
        if bought:
            slots = 10 - len(book)
            budget = cash * 0.99 / slots
            for t in bought:
                assert t.sym not in book
                book[t.sym] = {"buy": d, "q": t.qty, "basis": t.amt + t.cost, "div": 0.0}
                buys.append(
                    {
                        "d": d,
                        "sym": t.sym,
                        "qty": t.qty,
                        "slots": slots,
                        "n": len(bought),
                        "budget": budget,
                        "used": t.amt + t.cost,
                        "min_cash": (t.amt + t.cost) * slots / 0.99,
                        "max_cash": (t.amt + t.cost + t.px * 100 * 1.00025) * slots / 0.99,
                        "expected": 100 * floor(budget / (t.px * 1.00025 * 100)),
                        "pre_cash": budget * slots / 0.99,
                        "exp_raw": 100 * floor(budget / (t.open * 100)),
                        "exp_no_fee": 100 * floor(budget / (t.px * 100)),
                    }
                )
                cash -= t.amt + t.cost
        if j in month:
            basket[d] = list(book)
        for t in actions:
            costs += t.cost
            slippage += abs(t.px - t.open) * t.qty
        assets = sum(m.cl[m.ids[s], j] * b["q"] for s, b in book.items())
        assert np.isfinite(assets)
        daily.append(
            {
                "d": d,
                "cash": cash,
                "mv": assets,
                "eq": assets + cash,
                "n": len(book),
                "cost": costs,
                "slip": slippage,
                "div": gross_div,
                "stamp": total_tax,
                "divtax": postax,
                "fixed_tax": fixed_tax,
                "check": assets + cash + fixed_tax - total_tax,
                "turnover": sum(abs(t.amt) for t in actions),
                "active": ",".join(sorted(book)),
            }
        )
        if j == len(m.days) - 1:
            hold = {
                s: (
                    b["q"],
                    m.cl[m.ids[s], j],
                    m.cl[m.ids[s], j] * b["q"] - b["basis"] + b["div"],
                    b["div"],
                )
                for s, b in book.items()
            }
    a, b, z, ev = (
        pd.DataFrame(daily),
        pd.DataFrame(buys),
        pd.DataFrame(sales),
        pd.DataFrame(events, columns=["sym", "d", "qty", "dividend", "share"]),
    )
    z["net_before_stamp"] = z.net
    z["stamp"] = z.sell_fee * 4
    z["net"] = z.net - z.stamp
    z["ret"] = z["ret"] * (z.net / z.net_before_stamp)
    assert abs(a.iloc[-1]["eq"] - CASH - z.net.sum() - sum(v[2] for v in hold.values())) < 0.01
    pred = 0
    check = []
    for r in a.itertuples():
        j = m.dmap[r.d] + 1
        if j >= len(m.days) or j in month:
            continue
        actual = {row.sym for row in by_day.get(m.days[j], []) if row.side == "SALE"}
        for s in r.active.split(","):
            i = m.ids[s]
            p = m.cl[i, j - 2] / m.up[i, j - 2]
            y = m.cl[i, j - 1] / m.up[i, j - 1]
            tradable = not m.halt[i, j] and m.op[i, j] > m.dn[i, j]
            check.append((m.days[j], s, p, y, tradable, s in actual))
    chk = pd.DataFrame(check, columns=["d", "sym", "t2", "t1", "tradable", "sold"])
    checks = []
    for cutoff in (1.0, 0.99, 0.98, 0.97, 0.95):
        pred = (chk.t2 >= cutoff) & (chk.t1 < cutoff) & chk.tradable
        checks.append(
            {
                "threshold": cutoff,
                "matched": (pred & chk.sold).sum(),
                "false_positive": (pred & ~chk.sold).sum(),
                "missed": (~pred & chk.sold).sum(),
                "observations": len(chk),
            }
        )
    if verbose:
        export(a, "replay_equity")
        export(z, "closed_positions")
        export(ev, "replay_actions")
        export(b, "budget_check")
        export(pd.DataFrame(checks), "exit_signal_check")
        export(
            pd.DataFrame(hold, index=["qty", "close", "net", "div"])
            .T.rename_axis("sym")
            .reset_index(),
            "open_positions",
        )
        print(
            "final",
            a.iloc[-1].to_dict(),
            "min_cash",
            a.cash.min(),
            "n",
            a.n.value_counts().to_dict(),
        )
        print(
            "fixed", stats(a["eq"], a.d.tolist()), "historical stamp", stats(a.check, a.d.tolist())
        )
        print(
            "pnl gap",
            z.pnl_error.abs().describe(),
            z[z.pnl_error.abs() > 0.01].head(7).to_string(index=False),
        )
        print(
            "budgets",
            len(b),
            (b.qty == b.expected).sum(),
            (b.qty == b.exp_no_fee).sum(),
            (b.qty == b.exp_raw).sum(),
        )
        print(b[b.qty != b.expected].head(10).to_string(index=False))
        print("exits", z.groupby(["monthly", "t2_up", "t1_up"]).net.agg(["count", "sum", "mean"]))
        print("div", len(ev), "open", hold)
    return a, b, z, basket


if __name__ == "__main__":
    m = Market()
    audit(m, repair(m, True))
