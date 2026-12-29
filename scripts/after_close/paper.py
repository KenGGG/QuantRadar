"""One close at a time. Only verified paper results may contain trading details."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from math import isfinite

from . import review

CHINA = timezone(timedelta(hours=8))
GROUP = "投资建议"
STRATEGY = "白马冷热切换"
REVISION = "acbedb72742c4b99961ced276c0d6937"
BASELINE = "4913f9ba8d5341c58138439fccd3b7c3"
BASE_DATE = "2026-12-28"
BENCHMARK = "000001.XSHG"
TEMPERATURE = {"cold": "冷", "warm": "温", "hot": "热"}
# SSE published closures. See README for the annual notices. QMT must independently
# confirm past sessions. Do not extrapolate a new calendar from weekdays.
CLOSED = {
    2026: [(101, 103), (215, 223), (404, 406), (501, 505), (619, 621), (925, 927), (1001, 1007)],
    2027: [(101, 103), (205, 213), (403, 405), (501, 505), (609, 609), (915, 915), (1001, 1007)],
}


class Gap(ValueError):
    """A data check failed. Messages here are fixed local copy, never exception text."""


def require(ok, reason):
    if not ok:
        raise Gap(reason)


def is_session(day: date):
    require(day.year in CLOSED, "交易所休市日历尚未更新。")
    key = day.month * 100 + day.day
    return day.weekday() < 5 and not any(a <= key <= b for a, b in CLOSED[day.year])


def next_session(day: date):
    while True:
        day += timedelta(days=1)
        if is_session(day):
            return day


def eligible(now: datetime):
    local = now.astimezone(CHINA)
    return local.time() >= time(15) and is_session(local.date())


def request_for(day: str):
    return {
        "revision_id": REVISION,
        "start_date": "2021-10-15",
        "end_date": day,
        "reference_date": day,
        "frequency": "day",
        "initial_cash": 1_000_000,
        "benchmark": BENCHMARK,
        "extras": {},
        "data_mode": "prepared",
        "execution_model": "daily_open_approximation",
        "refresh_data": True,
    }


@dataclass(frozen=True)
class Report:
    day: str
    kind: str
    text: str
    run_id: str = ""


def warning(day, reason, run_id=""):
    return Report(
        day,
        "warning",
        f"【模拟仓 · 数据预警】{STRATEGY}\n{day} 盘后\n{reason}\n本次暂停输出操作建议，不沿用旧名单。",
        run_id,
    )


def ticker(symbol):
    require(re.fullmatch(r"(?:60[0-9]{4}\.XSHG|00[0-9]{4}\.XSHE)", symbol), "持仓代码异常。")
    return symbol[:6] + (".SH" if symbol.endswith("XSHG") else ".SZ")


def check_facts(facts, day):
    """Check *all* eligible members before the strategy's normal dropna step."""
    required = {
        "code",
        "report_period",
        "publication_date",
        "pb_mrq",
        "quarterly_roa",
        "quarterly_roe",
        "quarterly_profit_growth",
        "quarterly_adjusted_profit",
        "quarterly_operating_inflow",
    }
    require(required.issubset(facts.columns) and facts.columns.is_unique, "财务及估值字段缺失或重复。")
    require(not facts.empty and not facts.code.duplicated().any(), "成分股财务数据缺失或重复。")
    values = facts.drop(columns="code").astype(float)
    complete = values.apply(lambda col: col.map(isfinite)).all(axis=1)
    n = int(complete.sum())
    if n != len(facts):
        raise Gap(
            f"沪深 300 主板候选中，{n}/{len(facts)} 只的财务及估值指标齐全，"
            f"另有 {len(facts) - n} 只无法完成核验。"
        )
    cutoff = int(day.replace("-", ""))
    # Only require reports after their normal publication window, not on quarter-end.
    year, mmdd = divmod(cutoff, 10000)
    minimum = (year - 1) * 10000 + 930
    for start, end in [(501, 331), (901, 630), (1101, 930)]:
        if mmdd >= start:
            minimum = year * 10000 + end
    dates = values.report_period
    require(
        (
            (dates >= minimum) & (dates <= values.publication_date) & (values.publication_date <= cutoff)
        ).all(),
        "财报过期或公告日期与盘后截点不符。",
    )


def render(day, run_id, held, audit, facts, closes, protected):
    check_facts(facts, day)
    require(audit["pool"] == audit["complete"], "最近一次模拟调仓的财务数据不完整。")
    require(audit["temperature"] in TEMPERATURE, "缺少上一次市场温度。")
    require(all(type(q) is int and q > 0 for q in held.values()), "模拟持仓数量异常。")
    require(
        len(closes) == 220 and all(isfinite(x) and x > 0 for x in closes), "沪深 300 近期收盘数据不完整。"
    )
    tomorrow = next_session(date.fromisoformat(day)).isoformat()
    heading = f"【模拟仓 · {STRATEGY}】{day} 盘后"
    lines = [heading]
    if audit["date"] == day:
        before, after = audit["before"], audit["after"]
        require(held == after, "模拟调仓结果与收盘持仓不符。")
        changes = []
        for s in sorted(before.keys() | after.keys()):
            delta = after.get(s, 0) - before.get(s, 0)
            if delta:
                changes.append(f"{'买入' if delta > 0 else '卖出'} {ticker(s)} {abs(delta):,} 股")
        lines.append("今日模拟成交  " + ("、".join(changes) or "无"))
        if audit["skipped"]:
            lines.append(f"另有 {len(audit['skipped'])} 项未模拟成交，按实际模拟仓保留。")
    if tomorrow[:7] == day[:7]:
        kind = "hold"
        lines.append(f"{tomorrow} 非调仓日，模拟仓不新增买卖。")
    else:
        kind = "plan"
        state = review.regime(closes, audit["temperature"])
        ranked = review.shortlist(facts, state, day)
        require(ranked, "没有可核验的候选名单。")
        plan = review.preview(set(held), ranked, protected.difference(ranked))
        lines.append(f"{tomorrow} 月初条件预案 · 市场温度{TEMPERATURE[state]}")
        if plan["exits"]:
            lines.append("拟调出  " + "、".join(f"{ticker(s)} {held[s]:,} 股" for s in plan["exits"]))
        if plan["protected"]:
            lines.append("收盘涨停保护  " + "、".join(map(ticker, plan["protected"])))
        if plan["watch"]:
            lines.append("待复核调入  " + "、".join(map(ticker, plan["watch"])))
        if plan["confirm_limit"]:
            lines.append("保留仓位可能让持股超过五只，暂缓确定调入数量。")
        if not plan["exits"] and not plan["watch"]:
            lines.append("暂无拟调仓变动。")
        lines.append("须在开盘复核成分、ST、停牌及涨跌停，卖出模拟成交后按空位与余款确定股数。")
    lines.append(
        "当前模拟持仓  " + ("、".join(f"{ticker(s)} {held[s]:,} 股" for s in sorted(held)) or "空仓")
    )
    lines.append("仅作策略模拟，未接入券商。")
    return Report(day, kind, "\n".join(lines), run_id)
