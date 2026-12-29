"""Check the native strategy, its frozen market inputs, and the paper ledger."""

from __future__ import annotations

import csv
from datetime import date
from hashlib import sha256
from math import isclose, isfinite
from pathlib import Path

import pandas as pd

from . import paper, review
from .paper import require


def ledger_file(run, name):
    completion = review.read(run / "completion.json")
    require(completion["status"] == "SUCCEEDED", "模拟运行未完成。")
    digest = next(a["sha256"] for a in completion["artifacts"] if a["name"] == name)
    path = run / name
    require(sha256(path.read_bytes()).hexdigest() == digest, "模拟运行文件校验失败。")
    return path


def verify_run(run: Path, day: str):
    for name in (
        "strategy.py",
        "trades.csv",
        "daily_records.csv",
        "daily_positions.csv",
        "selection_audit.json",
    ):
        ledger_file(run, name)
    request = review.read(ledger_file(run, "request.json"))
    expected = paper.request_for(day)
    require(
        all(request[k] == v for k, v in expected.items() if k not in ("revision_id", "refresh_data")),
        "模拟账户参数与策略基准不一致。",
    )
    effective = review.read(ledger_file(run, "effective_config.json"))
    require(effective["engine_policy"]["strict_data"] is True, "回测数据校验没有启用。")
    archive = review.read(ledger_file(run, "prepared_archive.json"))
    for name in ("prepared/dynamic-manifest.json", "prepared/task-identity.json"):
        require(sha256((run / name).read_bytes()).hexdigest() == archive[name], "冻结快照校验失败。")


def ledger(run: Path, day: str):
    """Reconcile quantities against value and cash, also allowing a genuinely empty book."""

    def rows(name):
        with (run / name).open(encoding="utf-8-sig", newline="") as file:
            return [r for r in csv.DictReader(file) if r["date"][:10] == day]

    records = rows("daily_records.csv")
    require(len(records) == 1, "缺少唯一的模拟仓收盘记录。")
    held, prices = {}, {}
    for row in rows("daily_positions.csv"):
        code, qty, price = row["code"], int(row["amount"]), float(row["price"])
        paper.ticker(code)
        require(
            code not in held
            and qty > 0
            and isfinite(price)
            and price > 0
            and isclose(qty * price, float(row["value"]), abs_tol=0.01),
            "模拟持仓明细异常。",
        )
        held[code], prices[code] = qty, price
    cash = float(records[0]["cash"])
    value = sum(prices[s] * held[s] for s in held)
    require(
        isfinite(cash)
        and cash >= 0
        and isclose(value, float(records[0]["positions_value"]), abs_tol=0.01)
        and isclose(value + cash, float(records[0]["total_value"]), abs_tol=0.01),
        "模拟仓的现金、持仓市值与总额不符。",
    )
    return held, prices, cash


def checkpoint(run, day):
    held, _, cash = ledger(run, day)
    audits = [a for a in review.read(run / "selection_audit.json") if a["date"] <= day]
    last = audits[-1]
    return [held, round(cash, 2), last["date"], last["temperature"]]


def baseline(root):
    run = root / paper.BASELINE
    verify_run(run, paper.BASE_DATE)
    require(
        sha256((run / "strategy.py").read_text(encoding="utf-8").encode()).hexdigest() == review.SOURCE,
        "模拟基准的策略版本不匹配。",
    )
    return checkpoint(run, paper.BASE_DATE)


def evaluate(run, day, market, prior):
    from quantradar2.dynamic_prepared import DynamicProvider, qmt

    verify_run(run, day)
    provider = DynamicProvider(run / "prepared")
    data = provider.dataset
    require(
        data["run_end"] == day == data["calendar"][-1] and not data["errors"] and not data["missing"],
        "快照日期不符或行情文件缺失。",
    )
    require(data["calendar"][-220:] == market["sessions"][-220:], "交易日历与行情快照不一致。")
    result = review.historical(run, provider=provider)
    require(result["end"] == day, "当日策略尚未运行完毕。")
    for prev_day, prev_state in prior.items():
        require(
            prev_day <= day and checkpoint(run, prev_day) == prev_state,
            "重放后历史模拟持仓、现金或冷热状态变化，需复核。",
        )
    held, prices, _ = ledger(run, day)
    audit = review.read(run / "selection_audit.json")[-1]
    require(not audit["strict_five"] and audit["pb_mode"] == "cold_buffer", "策略参数发生变化。")
    require(audit["date"][:7] == day[:7], "本月调仓记录缺失。")
    members = provider.get_index_stocks(review.INDEX, day)
    require(len(members) == 300 and set(members) == market["members"], "沪深 300 成分与行情服务不一致。")
    board = [s for s in members if s.startswith(("60", "00"))]
    for s in set(board) | set(held):
        require(provider.st.is_st(qmt(s), day) == (s in market["st"]), "历史 ST 标记与当日证券简称不一致。")
    pool = [s for s in board if s not in market["st"]]
    require(pool, "沪深 300 主板候选池为空。")
    for s in {*pool, *held, review.INDEX, paper.BENCHMARK}:
        bar = provider._frame(s).loc[pd.Timestamp(day)]
        require(
            not bar.paused
            and bar.volume > 0
            and s in market["closes"]
            and isclose(bar.close, market["closes"][s], abs_tol=0.0051),
            "当天收盘数据缺失、停牌状态待核验或价格不一致。",
        )
        if s in held:
            require(isclose(bar.close, prices[s], abs_tol=0.0051), "模拟持仓估值与收盘价不一致。")
    values = provider.financial[:, data["financial_calendar"].index(day), :]
    frame = pd.DataFrame(
        values, columns=[k.split(".")[-1] for k in data["features"]], index=data["symbols"]
    )
    facts = frame.loc[pool].rename_axis("code").reset_index()
    closes = provider._frame(review.INDEX).loc[:day, "close"].tail(220).tolist()
    protected = set()
    if paper.next_session(date.fromisoformat(day)).isoformat()[:7] != day[:7]:
        for s in held:
            bar = provider.get_price(
                s, end_date=day, count=1, fq="none", fields=["close", "high_limit"]
            ).iloc[-1]
            require(
                isfinite(bar.high_limit)
                and bar.high_limit > 0
                and market["limits"].get(s)
                and isclose(bar.high_limit, market["limits"][s], abs_tol=0.0051),
                "涨停保护数据缺失或与当日证券信息不符。",
            )
            if bar.close >= bar.high_limit:
                protected.add(s)
    return paper.render(day, run.name, held, audit, facts, closes, protected)
