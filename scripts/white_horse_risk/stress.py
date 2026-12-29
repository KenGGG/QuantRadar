"""Exploratory robustness, not used for fitting the original trading record."""

import sys
from dataclasses import replace

import numpy as np

from scripts.white_horse_long.experiments import span, table
from scripts.white_horse_long.sim import Case, Panel

from . import RESULTS, save
from .audit import check, events, extra_stats, loss_path, worst
from .engine import Engine
from .rules import INDEX, Execution, Rule


def row(r, **kw):
    x = r.stats()
    extra = extra_stats(r)
    return dict(
        **kw,
        key=r.rule.key,
        book=r.book,
        cagr=float(x["cagr"]),
        dd=float(x["dd"]),
        equity=x["final"],
        vol=float(x["vol"]),
        sharpe=x["sharpe"],
        calmar=x["calmar"],
        stops=len(r.stops),
        deferred=extra["deferred"],
        invested=x["invested"],
        tickets=x["tickets"],
        turnover=x["turnover"],
        days20=extra["deep20"],
        worst_month=extra["worst_month"],
        cash_drag=x["drag"],
        risk_limit=r.limited,
        largest=x["largest"],
        max_names=x["max_n"],
        peak=x["peak"],
        trough=x["trough"],
    )


def benchmark(rows):
    anchor = rows[0]
    for x in rows:
        x["cagr_change"] = x["cagr"] - anchor["cagr"]
        x["dd_relief"] = x["dd"] - anchor["dd"]
    return rows


def stability(s):
    specs = {
        "同主检验": Execution(),
        "全部摩擦翻倍": Execution(cost=2.0),
        "全部摩擦三倍": Execution(cost=3.0),
        "2023年8月28日起印花税减半": Execution(actual_tax=True),
        "印花税调整且股息打八折": Execution(actual_tax=True, dividend_tax=0.2),
        "仅止损多付20基点": Execution(extra_sell_slip=0.002),
        "仅止损多付50基点": Execution(extra_sell_slip=0.005),
        "止损另晚1日": Execution(stop_lag=1),
        "止损另晚2日": Execution(stop_lag=2),
        "连续2次收盘确认": Execution(confirm=2),
        "买入日下跌也计数": Execution(count_entry=True),
        "月初选股整体晚1日": Execution(shift=1),
        "月初选股整体晚2日": Execution(shift=2),
        "月初选股整体晚3日": Execution(shift=3),
        "月初选股整体晚5日": Execution(shift=5),
        "月度信号不变晚1日成交": Execution(lag=1),
        "止损后20日不回购": Execution(cooldown=20),
        "月首止损当日释放资金": Execution(cash_on_exit=False),
        "减半现金留至原股正常调出": Execution(reserve=True),
        "单笔限制前20日均量1%": Execution(adv_cap=0.01),
    }
    menu = [
        "hold",
        "half12",
        "loss12",
        "down3",
        "down5",
        "loss5",
        "half10",
        "half15",
        "target15",
        "cashflow",
    ]
    rows = []
    for g in ("main", "old"):
        for label, ex in specs.items():
            data = []
            for k in menu:
                r = s.run(*span(s.p, g), INDEX[k], ex=ex, detail=True)
                check(r)
                data.append(row(r, group=g, case=label))
            rows.extend(benchmark(data))
        print("friction", g, flush=True)
    table(RESULTS / "stress.csv", rows)
    return rows


def nearby(s):
    tests = []
    for g in ("main", "pre", "old", "current"):
        for book in ("strict", "legacy"):
            data = []
            for threshold in (0, *range(5, 21)):
                for half in [False, True] if threshold else [False]:
                    rule = (
                        Rule(
                            f"{'half' if half else 'loss'}{threshold}",
                            "敏感度",
                            "止损",
                            loss=threshold,
                            half=half,
                        )
                        if threshold
                        else INDEX["hold"]
                    )
                    r = s.run(*span(s.p, g), rule, book=book)
                    data.append(row(r, group=g, threshold=threshold, half=half))
            tests.extend(benchmark(data))
    table(RESULTS / "thresholds.csv", tests)
    return tests


def portfolios(s):
    sizes = []
    for g in ("main", "old"):
        a, b = span(s.p, g)
        for n in [2, 3, 5]:
            for f in ["W", "B", "M", "Q"]:
                rows = []
                ex = Execution(names=n, frequency=f)
                for k in ["hold", "down3", "down5", "loss5", "loss12", "half12", "target15"]:
                    r = s.run(a, b, INDEX[k], ex=ex)
                    if k == "hold" and not np.array_equal(
                        r.nav, s.selector.run(Case(n=n, freq=f), a, b).nav
                    ):
                        raise AssertionError("Different base than prior frequency study")
                    rows.append(row(r, group=g, count=n, freq=f))
                sizes.extend(benchmark(rows))
    table(RESULTS / "sizing.csv", sizes)
    # Match each additional control to a baseline with the same selection rule.
    all_rows = []
    for g in ("main", "pre", "old", "current"):
        for variant in ("base", "cfo_pos", "sector2"):
            data = []
            for k in (
                "hold",
                "half10",
                "half12",
                "half15",
                "loss12",
                "eq100",
                "eq80",
                "eq75",
                "eq70",
                "target12",
                "target15",
                "target18",
            ):
                rule = INDEX.get(k, Rule("eq75", "月初等权75%", "固定仓位", equal=75))
                r = s.run(*span(s.p, g), replace(rule, variant=variant), detail=True)
                check(r)
                data.append(row(r, group=g, variant=variant))
            all_rows.extend(benchmark(data))
    table(RESULTS / "mix.csv", all_rows)
    return sizes, all_rows


def influence(s, trigger_lows=None):
    # Suppress the entire lot, not only the first trigger (which might recur the next day).
    results = {}
    for g in ("main", "old"):
        a, b = span(s.p, g)
        hold = s.run(a, b, detail=True)
        rule = INDEX["half12"]
        actual = s.run(a, b, rule, detail=True, trigger_lows=trigger_lows)
        rows = []
        windows = []
        base = hold.stats()
        same = actual.stats()
        for e, detail in zip(actual.stops, events(actual)):
            lot = (e["entry"], e["j"])
            reduced = s.run(a, b, rule, ex=Execution(skip_lots=(lot,)), trigger_lows=trigger_lows)
            x = reduced.stats()
            rows.append(
                dict(
                    entry=detail["entry"],
                    code=detail["code"],
                    signal=detail["signal"],
                    sale=detail["date"],
                    ret=detail["exit_ret"],
                    rank_date=detail["normal_date"],
                    rank_change=detail["until_rank"],
                    after5=detail["after5"],
                    blocked=detail["blocked"],
                    without_ann=float(x["cagr"]),
                    without_dd=float(x["dd"]),
                    effect=float(same["cagr"] - x["cagr"]),
                    relief=float(same["dd"] - x["dd"]),
                )
            )
        rows.sort(key=lambda x: -x["effect"])
        for n in (1, 2, 3, 5):
            skip = tuple(
                (s.p.on(e["entry"]), int(np.flatnonzero(s.p.codes == e["code"])[0])) for e in rows[:n]
            )
            without = s.run(a, b, rule, ex=Execution(skip_lots=skip), trigger_lows=trigger_lows)
            windows.append(row(without, exclude=n))
        lots = tuple((e["entry"], e["j"]) for e in actual.stops)
        mask = s.run(a, b, rule, ex=Execution(skip_lots=lots), trigger_lows=trigger_lows)
        if not np.array_equal(hold.nav, mask.nav):
            raise AssertionError("Suppressing all actual reductions must restore the no-stop ledger")
        results[g] = dict(base=base, actual=same, lots=rows, exclude=windows)
    prefix = "low_influence" if trigger_lows is not None else "influence"
    save(RESULTS / (prefix + ".json"), results)
    table(RESULTS / (prefix + ".csv"), [dict(group=g, **e) for g, d in results.items() for e in d["lots"]])
    return results


def episodes(s):
    data = {}
    for g in ("main", "current"):
        for book in ("strict", "legacy"):
            a, b = span(s.p, g)
            base = s.run(a, b, book=book, detail=True)
            win = worst(base)
            rows = {}
            for k in (
                "hold",
                "half12",
                "loss12",
                "loss5",
                "down3",
                "down5",
                "trail10",
                "cashflow",
                "target15",
                "eq70",
            ):
                if book == "legacy" and INDEX[k].reweight:
                    continue
                r = s.run(a, b, INDEX[k], book=book, detail=True)
                where = loss_path(r, *win)
                where["stops"] = [e for e in events(r) if where["peak"] < e["date"] <= where["trough"]]
                where["dd"] = r.stats()["dd"]
                rows[k] = where
            data[g + "_" + book] = rows
    save(RESULTS / "episodes.json", data)


if __name__ == "__main__":
    s = Engine(Panel("recent"))
    run = {"stress": stability, "near": nearby, "sizes": portfolios, "lots": influence, "cases": episodes}
    for name in sys.argv[1:] or list(run):
        run[name](s)
        print("checked", name, flush=True)
