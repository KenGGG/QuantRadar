"""Independent daily account for scenario analysis and reconciliation with QuantRadar."""

import sys
from collections import defaultdict
from math import isfinite

import numpy as np
import pandas as pd
from common import CASH, END, OUT, PRE, START, export, save
from events import HAIRCUT, RATIO, SWAP_DATE, SWAP_FROM, SWAP_TO
from market import Market
from reconcile import stats
from rules import CASES, order_lot, policy, select_stocks, should_rotate
from sectors import add_groups


def targets(panels, case, begin=PRE, finish=END):
    ranking = {}
    cap = policy(case)[1]
    if case in ("low_vol", "pair_limit"):
        m = Market()
    for d, h in panels.items():
        if not begin <= d <= finish:
            continue
        if case == "low_vol":
            j = m.dmap[d]
            h = h.copy()
            v = m.tr[h.idx.to_numpy(dtype=int), j - 61 : j]
            h["risk60"] = np.nanstd(v[:, 1:] / v[:, :-1] - 1, axis=1)
        s = select_stocks(h, case)
        if case == "pair_limit" and len(s):
            # At most two names from a close historical peer group. No end-of-sample labels.
            j = m.dmap[d]
            v = m.tr[s.idx.to_numpy(dtype=int), j - 121 : j]
            corr = pd.DataFrame(v[:, 1:] / v[:, :-1] - 1).T.corr(min_periods=90).to_numpy()
            accepted = []
            for n in range(len(s)):
                if (corr[n, accepted] >= 0.6).sum() < 2:
                    accepted.append(n)
            s = s.iloc[accepted]
        ranking[d] = s.idx.astype(int).tolist()[: max(cap, 25)]
    return ranking


def fast_data(m):
    # Limits and returns observable at the end of the given session.
    m.near = np.divide(m.cl, m.up, out=np.zeros_like(m.cl), where=m.up > 0)
    m.able = (~m.halt) & (m.op > m.dn) & np.isfinite(m.op)
    m.canbuy = m.able & (m.op < m.up)
    # The native event handler skips a halted ex-day once, then credits the
    # event on the next market day even when this security is still halted.
    m.postings = defaultdict(list)
    for j, events in m.actions.items():
        for i, ev in events.items():
            when = j + int(m.halt[i, j])
            m.postings[when].append((i, ev))
    return m


def scenario(
    m,
    ranking,
    case="base",
    start=START,
    end=END,
    *,
    execution="fixed",
    override=None,
    shift=0,
    capital=CASH,
    shadow=False,
    exit_lag=0,
    symbol_exclude=None,
    corrected=True,
):
    n, keep, cut = policy(case)
    if override is not None:
        cut = override
    rate = 0.00025
    slip = {"slip20": 0.002, "slip30": 0.003, "slip50": 0.005, "slip0": 0.0}.get(execution, 0.001)
    personal = execution.startswith("personal")
    taxsched = personal or execution == "historical"
    if execution == "personal20":
        slip = 0.002
    if execution == "personal30":
        slip = 0.003
    uncap = case == "platform" or (shadow and case != "strict")
    if not hasattr(m, "near"):
        fast_data(m)
    cash = capital
    active = {}
    orders = []
    account = []
    positions = []
    observed = {}
    special = []
    stamp = dividend = levy = div_tax = fees = slippage = notional = 0.0
    force = 0
    rejections = 0
    rts = 0
    monthly_apps = []
    lots = {}
    start_j = m.dmap[start]
    end_j = m.dmap[end]
    mapping = {
        j + shift: m.days[j]
        for j in m.months(start, end)
        if should_rotate(m.days[j], m.days[j - 1], start, case)
    }
    for j in range(start_j, end_j + 1):
        d = m.days[j]
        signal = mapping.get(j)
        rotate = signal is not None
        if rotate:
            ranked = [i for i in ranking[signal] if i != symbol_exclude]
        tr = 0.00002 if d < "2022-04-29" else 0.00001
        transfer = tr if taxsched else 0.0
        sell_tax = 0.0005 if d >= "2023-08-28" and taxsched else 0.001
        for i, (cv, share, rights, pr) in m.postings.get(j, ()):
            if i in active:
                qty = active[i]
                cash += qty * cv
                dividend += qty * cv
                lots[i][1] += qty * cv
                if rights:
                    rts += 1
                if share:
                    active[i] = round(qty * (1 + share))
        if corrected and d == SWAP_DATE and m.ids[SWAP_FROM] in active:
            i = m.ids[SWAP_FROM]
            k = m.ids[SWAP_TO]
            qty = active.pop(i)
            new = round(qty * RATIO)
            active[k] = active.get(k, 0) + new
            b, cv = lots.pop(i)
            if k in lots:
                lots[k][1] += cv
            else:
                lots[k] = [b, cv]
            special.append((d, SWAP_FROM, qty, SWAP_TO, new))
        if corrected and d in HAIRCUT and m.ids[HAIRCUT[d]] in active:
            i = m.ids[HAIRCUT[d]]
            qty = active.pop(i)
            lots.pop(i)
            special.append((d, HAIRCUT[d], qty, "zero_recovery", 0))
        traded = 0.0
        sales = []
        buys = []
        for i, qty in list(active.items()):
            lag = j - exit_lag
            crack = cut > 0 and m.near[i, lag - 2] >= cut and m.near[i, lag - 1] < cut
            dropped = rotate and i not in ranked[:keep] and (shadow or m.near[i, j - 1] < 1.0)
            if shadow and rotate:
                dropped = i not in ranked
                crack = False
            if not (dropped or crack):
                continue
            if not m.able[i, j]:
                rejections += 1
                continue
            raw = m.op[i, j]
            px = max(raw * (1 - slip), m.dn[i, j])
            amt = px * qty
            commission = max(5, amt * rate)
            dt = 0.0
            if personal and lots[i][1]:
                held_at = pd.Timestamp(lots[i][0])
                dt = lots[i][1] * (
                    0.20
                    if pd.Timestamp(d) <= held_at + pd.DateOffset(months=1)
                    else 0.10
                    if pd.Timestamp(d) <= held_at + pd.DateOffset(years=1)
                    else 0.0
                )
            st = amt * sell_tax
            tf = amt * transfer
            cash += amt - commission - st - tf - dt
            fees += commission
            stamp += st
            slippage += (raw - px) * qty
            levy += tf
            div_tax += dt
            traded += amt
            orders.append(
                (
                    d,
                    m.syms[i],
                    "SALE",
                    qty,
                    px,
                    amt,
                    commission,
                    st,
                    tf,
                    dt,
                    "crack" if crack else "monthly",
                )
            )
            sales.append(i)
            del active[i], lots[i]
        slots = n - len(active)
        if rotate and case.endswith("_fill"):
            slots = min(slots, len(set(ranked[:n]) - set(active)))
        if rotate and slots > 0:
            budget = cash * 0.99 / slots
            candidates = ranked if shadow else ranked[:n]
            for i in candidates:
                if i in active:
                    continue
                if len(active) >= n and not uncap:
                    break
                if not m.canbuy[i, j] or m.st[i, j]:
                    rejections += 1
                    continue
                raw = m.op[i, j]
                qty = order_lot(raw, min(budget, cash), slip, rate, transfer)
                if not qty:
                    continue
                px = min(raw * (1 + slip), m.up[i, j])
                amt = qty * px
                commission = max(5, amt * rate)
                tf = amt * transfer
                if qty > m.vol[i, j]:
                    raise RuntimeError(
                        ("Volume exceeds available quantity", case, d, m.syms[i], qty, m.vol[i, j])
                    )
                cash -= amt + commission + tf
                fees += commission
                slippage += (px - raw) * qty
                levy += tf
                traded += amt
                orders.append(
                    (d, m.syms[i], "BUY", qty, px, amt, commission, 0.0, tf, 0.0, "monthly")
                )
                active[i] = qty
                lots[i] = [d, 0.0]
                buys.append(i)
        if rotate:
            observed[d] = list(active)
            monthly_apps.append((d, signal, len(ranked), len(active), len(sales), len(buys)))
        notional += traded
        values = [q * m.cl[i, j] for i, q in active.items()]
        if any(m.last[i] < m.dates[j] - 90 for i in active):
            force += 1
        mv = sum(values)
        eq = cash + mv
        assert isfinite(eq) and cash >= -0.01, (d, cash, mv)
        account.append(
            (
                d,
                eq,
                cash,
                len(active),
                traded,
                dividend,
                fees,
                stamp,
                levy,
                div_tax,
                slippage,
                max(values, default=0) / eq,
                sum(v * v for v in values) / eq**2,
            )
        )
        positions.append(tuple(active))
    a = pd.DataFrame(
        account,
        columns=[
            "d",
            "eq",
            "cash",
            "n",
            "traded",
            "dividend",
            "fees",
            "stamp",
            "transfer",
            "divtax",
            "slip",
            "max_weight",
            "hhi",
        ],
    )
    o = pd.DataFrame(
        orders,
        columns=[
            "d",
            "sym",
            "side",
            "qty",
            "px",
            "amt",
            "commission",
            "stamp",
            "transfer",
            "divtax",
            "reason",
        ],
    )
    s = stats(a["eq"], a.d.tolist(), base=capital)
    s.update(
        case=case,
        period="main" if start == START else "earlier",
        start=start,
        end=end,
        execution=execution,
        ntrades=len(o),
        avg_n=a.n.mean(),
        avg_cash=(a.cash / a["eq"]).mean(),
        avg_top=a.max_weight.mean(),
        max_top=a.max_weight.max(),
        turnover=(a.traded / a["eq"].shift().fillna(capital)).sum() * 0.5 * 250 / len(a),
        dividends=dividend,
        commission=fees,
        tax=stamp,
        divtax=div_tax,
        transfer=levy,
        slippage=slippage,
        trading_friction=fees + stamp + levy + div_tax + slippage,
        rights=rts,
        stale=force,
        blocked=rejections,
        exit_count=(o.reason == "crack").sum(),
    )
    return {
        "stats": s,
        "account": a,
        "orders": o,
        "positions": positions,
        "observed": observed,
        "monthly": monthly_apps,
        "events": special,
    }


def fixed_roster(m):
    from reconcile import audit, repair

    _, _, _, sets = audit(m, repair(m), False)
    # Keep the observed extra cash-limited purchase last when an eleventh position was opened.
    roster = {d: [m.ids[s] for s in names] for d, names in sets.items()}
    for d, names in roster.items():
        if len(names) > 10:
            assert d == "2025-07-01"
            i = m.ids["000333.SZ"]
            names.remove(i)
            names.append(i)
    return roster


def save_case(result, label):
    dest = OUT / "trials"
    dest.mkdir(exist_ok=True)
    save(dest / (label + ".pkl"), result)


def main():
    m = fast_data(Market())
    df = pd.read_pickle(OUT / "panel.pkl")
    panels = add_groups(df)
    cases = sys.argv[1:] or list(CASES)
    out = []
    aug = []
    for i, case in enumerate(cases):
        g = targets(panels, case)
        for label, start, end in [("main", START, END), ("earlier", PRE, "2021-10-14")]:
            run = scenario(m, g, case, start, end)
            save_case(run, label + "_" + case)
            res = run["stats"]
            out.append(res)
            if label == "main":
                print(
                    i,
                    case,
                    *(round(res[k] * 100, 2) for k in ["annual", "dd", "avg_cash"]),
                    res["ntrades"],
                    flush=True,
                )
            if case not in ("platform",):
                tests = [
                    ("personal", 0),
                    ("personal20", 0),
                    ("personal30", 0),
                    ("fixed", 1),
                    ("fixed", 3),
                    ("fixed", 5),
                ]
                for ex, lag in tests:
                    rr = scenario(m, g, case, start, end, execution=ex, shift=lag)
                    aug.append({**rr["stats"], "execution_delay": lag})
        if case == "base":
            save(OUT / "ranking.pkl", g)
            q = scenario(m, g, case)
            export(q["orders"], "base_orders")
            export(q["account"], "base_account")
            rows = []
            for d, L in g.items():
                if d >= START:
                    h = panels[d].set_index("idx").loc[L[:10]].copy()
                    h["rank"] = np.arange(1, len(h) + 1)
                    rows.append(h)
            export(
                pd.concat(rows)[
                    [
                        "d",
                        "asof",
                        "sym",
                        "rank",
                        "report",
                        "publication",
                        "dy",
                        "ann_yield",
                        "pe",
                        "q_roe",
                        "q_revenue",
                        "q_growth",
                        "q_parent",
                        "peg",
                        "cf_profit",
                        "payout",
                    ]
                ],
                "monthly_top10",
            )
    if not sys.argv[1:]:
        export(pd.DataFrame(out), "experiments")
        export(pd.DataFrame(aug), "sensitivity")
    roster = fixed_roster(m)
    checks = []
    for name, cut, ex in [
        ("reference", 0.98, "fixed"),
        ("strict", 1.0, "fixed"),
        ("monthly", 0.0, "fixed"),
        ("near99", 0.99, "fixed"),
        ("near97", 0.97, "fixed"),
        ("no_slip", 0.98, "slip0"),
        ("higher_slip", 0.98, "slip20"),
        ("current_tax", 0.98, "historical"),
        ("personal", 0.98, "personal"),
        ("personal20", 0.98, "personal20"),
        ("personal30", 0.98, "personal30"),
    ]:
        y = scenario(m, roster, case="platform", override=cut, execution=ex, shadow=True)
        checks.append(dict(variant=name, **y["stats"]))
        save_case(y, "roster_" + name)
        if name == "reference":
            from reconcile import audit, repair

            a = audit(m, repair(m), False)[0]
            print("shadow diff", (a["eq"] - y["account"]["eq"]).abs().max(), len(y["orders"]))
    export(pd.DataFrame(checks), "fixed_roster")
    print("finished")


if __name__ == "__main__":
    main()
