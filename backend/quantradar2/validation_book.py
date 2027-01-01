"""Research-only capital allocation over independently observed strategy equity curves."""
from __future__ import annotations

from datetime import date
import math
from pathlib import Path
from statistics import StatisticsError, correlation
from typing import Annotated, Literal

from fastapi import APIRouter, Body, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .validation_book_inputs import (
    BUILTINS, RUN_ID, BookError, Sleeve, load_builtin, load_run, registered_runs, snapshot,
)


Positive = Annotated[float, Field(strict=True, gt=0, allow_inf_nan=False)]


class Allocation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: Annotated[str, Field(strict=True, max_length=32)]
    weight: Annotated[Positive, Field(le=1)]


class BookRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    allocations: Annotated[list[Allocation], Field(min_length=2, max_length=12)]
    initial_cash: Positive
    frequency: Literal["none", "daily", "weekly", "monthly"] = "monthly"
    transfer_fee_bps: Annotated[float, Field(strict=True, ge=0, lt=10000, allow_inf_nan=False)] = 0

    @model_validator(mode="after")
    def check_allocations(self):
        ids = [row.source_id for row in self.allocations]
        if len(set(ids)) != len(ids):
            raise ValueError("每个独立策略来源只能选一次")
        if any(item not in BUILTINS and RUN_ID.fullmatch(item) is None for item in ids):
            raise ValueError("请选择有效的回测 ID 或固定 ETF 策略")
        if math.fsum(row.weight for row in self.allocations) > 1 + 4 * math.ulp(1.0):
            raise ValueError("目标比例总和不能超过 100%")
        return self


METHOD = {
    "alignment": "共同区间首末由各来源实际净值确定。只用所有来源都有净值的日期。跨缺失日期使用相邻共同观测点的区间收益，期间不估值或调资。所有来源都缺失的交易日无法从日账识别。",
    "timing": "首个共同观测日估值后建仓，只从下一段观察收益。按周或按月在各期间首个共同观测点估值后调资，按日则在每个共同观测点调资。进入某日的收益使用上次调资后的分配。",
    "costs": "独立账本净值已含自身交易成本。组合费用仅按净调资的一程计收，即流入各策略总额与流出各策略总额取较大者，首次划拨也计费。按扣费后组合权益求目标金额。组合留存现金收益为零。",
    "run_equity": "登记回测使用日账总权益的比值，适用于无外部出入金的独立回测。日账没有外部资金流和单位净值证据。",
    "attribution": "收益贡献为各策略期间盈亏之和除以初始资金。回撤贡献为最大回撤峰谷间的各策略亏损除以峰值权益。组合调资费用单列，两者贡献均可加总。",
    "correlation": "以相同观测区间的独立策略简单收益率计算 Pearson 相关性。观测不足或任一序列恒定时不可用。",
    "holdings": "重叠比例为两策略在共同证券上各自权益占比的较小值之和。仅以逐日可核对的实际持仓计算。",
    "limitation": "组合在净值层分配资金，无法抵消单证券委托。调资后的资金变化按净值比例计算，无法重算策略的成交能力、整手、滑点或对市场的影响。回撤只使用观测点估值。",
    "fixed_etf": "固定 ETF 各用初始资金乘其目标权重作独立模拟参考本金，全量使用冻结样本。其成交和费用覆盖参考账本全区间，组合收益仅使用共同区间。",
    "selection": "历史组合结果取决于所选回测、权重和区间，选参后的历史表现仍需独立核验。",
}


def _period(day: date, frequency: str):
    if frequency == "weekly":
        iso = day.isocalendar()
        return iso.year, iso.week
    if frequency == "monthly":
        return day.year, day.month
    return day


def _rebalance(values: list[float], cash: float, weights: list[float], rate: float):
    equity = math.fsum([*values, cash])

    def trade(after_fee: float):
        target = [weight * after_fee for weight in weights]
        changes = [new - old for new, old in zip(target, values, strict=True)]
        buys = math.fsum(change for change in changes if change > 0)
        sells = -math.fsum(change for change in changes if change < 0)
        return target, changes, max(buys, sells)

    target, changes, movement = trade(equity)
    if rate and movement:
        # Solve E_after + fee_rate * one_way_turnover(E_after) = E_before.
        low, high = 0.0, equity
        for _ in range(64):
            middle = low + (high - low) / 2
            if middle + rate * trade(middle)[2] > equity:
                high = middle
            else:
                low = middle
        target, changes, movement = trade(low + (high - low) / 2)
    fee = rate * movement
    cash = max(0.0, (equity - fee) * (1 - math.fsum(weights)))
    return target, cash, changes, movement, fee


def _overlaps(sleeves: list[Sleeve], days: list[date]) -> list[dict]:
    pairs = []
    for i, left in enumerate(sleeves):
        for right in sleeves[i + 1:]:
            scores, latest = [], None
            for day in days:
                a, b = left.positions.get(day), right.positions.get(day)
                if a is None or b is None:
                    continue
                shared = sorted(a.keys() & b.keys())
                score = math.fsum(min(a[symbol], b[symbol]) for symbol in shared)
                scores.append(score)
                if day == days[-1]:
                    latest = {"weight": score, "symbols": shared}
            pairs.append(dict(left=left.id, right=right.id, observations=len(scores),
                              mean_weight=math.fsum(scores) / len(scores) if scores else None, latest=latest))
    return pairs


def _correlation(left: list[float], right: list[float]) -> float | None:
    try:
        value = correlation(left, right)
    except (StatisticsError, ArithmeticError):
        return None
    return value if math.isfinite(value) else None


def calculate(request: BookRequest, sleeves: list[Sleeve]) -> dict:
    all_dates = [set(sleeve.rows) for sleeve in sleeves]
    lower, upper = max(map(min, all_dates)), min(map(max, all_dates))
    dates = sorted(set.intersection(*all_dates))
    if len(dates) < 2:
        raise BookError("所选策略至少需要两个共同净值观测日。")
    common = set(dates)
    excluded = sorted(day for day in set.union(*all_dates) - common if lower <= day <= upper)
    weights = [item.weight for item in request.allocations]
    weight_total = math.fsum(weights)
    if weight_total > 1:
        # An allocation entered in percentages can land just above 1 in binary floats.
        weights = [weight / weight_total for weight in weights]
    capital = request.initial_cash

    def money(value: float) -> float:
        amount = value * capital
        if not math.isfinite(amount):
            raise BookError("组合金额超出可计算范围。")
        return amount

    rate = request.transfer_fee_bps / 10_000
    values, reserve = [0.0] * len(sleeves), 1.0
    pnl = values.copy()
    cumulative_fee = cumulative_turnover = 0.0
    interval_returns = [[] for _ in sleeves]
    days, trades = [], []
    peak, peak_day, peak_pnl, peak_fees = 1.0, dates[0], pnl.copy(), 0.0
    max_dd, worst_peak, trough = 0.0, dates[0], dates[0]
    dd_parts, dd_fees = pnl.copy(), 0.0
    previous = None
    for day in dates:
        before = math.fsum([*values, reserve])
        if previous is not None:
            for i, sleeve in enumerate(sleeves):
                ratio = sleeve.rows[day].equity / sleeve.rows[previous].equity
                next_value = values[i] * ratio
                if not math.isfinite(ratio) or ratio <= 0 or not math.isfinite(next_value) or next_value <= 0:
                    raise BookError(f"{sleeve.name} 在 {day} 的区间收益超出可计算范围。")
                interval_returns[i].append(ratio - 1)
                pnl[i] = math.fsum((pnl[i], next_value - values[i]))
                values[i] = next_value
        marked = math.fsum([*values, reserve])
        marked_values = values
        scheduled = previous is None or (
            request.frequency != "none" and _period(previous, request.frequency) != _period(day, request.frequency)
        )
        fee = 0.0
        if scheduled:
            values, reserve, changes, movement, fee = _rebalance(values, reserve, weights, rate)
            cumulative_fee += fee
            cumulative_turnover += movement
            trades.append(dict(date=day, phase="initial" if previous is None else "rebalance",
                               turnover=money(movement), turnover_fraction=movement / marked, fee=money(fee),
                               transfers=[money(change) for change in changes]))
        equity = math.fsum([*values, reserve])
        if not math.isfinite(equity) or equity <= 0 or any(value <= 0 for value in values):
            raise BookError("组合权益超出可计算范围。")
        interval_return = equity / before - 1
        if not math.isfinite(interval_return):
            raise BookError("组合区间收益超出可计算范围。")
        if equity >= peak:
            peak, peak_day, peak_pnl, peak_fees = equity, day, pnl.copy(), cumulative_fee
        drawdown = (peak - equity) / peak
        if drawdown > max_dd:
            max_dd, worst_peak, trough = drawdown, peak_day, day
            dd_parts = [math.fsum((a / peak, -b / peak)) for a, b in zip(peak_pnl, pnl, strict=True)]
            dd_fees = (cumulative_fee - peak_fees) / peak

        cash_weights = []
        for sleeve in sleeves:
            obs = sleeve.rows[day]
            cash_weights.append(obs.cash / obs.equity if obs.cash is not None else None)
        embedded = math.fsum(value * weight for value, weight in zip(values, cash_weights, strict=True)
                             if weight is not None)
        days.append(dict(
            date=day, equity=money(equity), total_return=equity - 1, interval_return=interval_return,
            drawdown=drawdown, fee=money(fee), reserve_cash=money(reserve), reserve_weight=reserve / equity,
            total_cash=money(reserve + embedded) if None not in cash_weights else None,
            sleeves=[dict(value=money(value), actual_weight=value / equity,
                          before_weight=marked_value / marked, internal_cash_weight=cash_weight)
                     for value, marked_value, cash_weight in zip(values, marked_values, cash_weights, strict=True)],
        ))
        previous = day

    return dict(
        version=1, request=request.model_dump(), methods=METHOD,
        alignment=dict(start=dates[0], end=dates[-1], overlap_start=lower, overlap_end=upper,
                       observations=len(dates), excluded_dates=excluded,
                       excluded_by_source={s.id: len(set(excluded) - s.rows.keys()) for s in sleeves}),
        sources=[dict(id=s.id, name=s.name, start=min(s.rows), end=max(s.rows), observations=len(s.rows),
                      common_position_observations=len(common & s.positions.keys()), evidence=s.evidence)
                 for s in sleeves],
        days=days, trades=trades,
        summary=dict(total_return=days[-1]["total_return"], final_equity=days[-1]["equity"],
                     max_drawdown=max_dd, peak=worst_peak, trough=trough,
                     fees=money(cumulative_fee), turnover=money(cumulative_turnover),
                     return_contributions=pnl, drawdown_contributions=dd_parts,
                     fee_return_contribution=-cumulative_fee, fee_drawdown_contribution=dd_fees),
        correlation=dict(intervals=len(dates) - 1,
                         matrix=[[_correlation(left, right) for right in interval_returns]
                                 for left in interval_returns]),
        holdings_overlap=_overlaps(sleeves, dates),
    )


def build_router(runtime, data_root: Path, store, research) -> APIRouter:
    router = APIRouter(prefix="/api/v2/validation")

    @router.get("/book/sources")
    def sources():
        try:
            _, evidence = snapshot(data_root)
            fixed_etf = dict(available=True, evidence=evidence)
        except BookError as exc:
            fixed_etf = dict(available=False, reason=str(exc))
        return dict(runs=registered_runs(store),
                    fixed_etf={**fixed_etf, "choices": [dict(entry, id=key) for key, entry in BUILTINS.items()]})

    @router.post("/book")
    def simulate_book(body: Annotated[object, Body()]):
        try:
            request = BookRequest.model_validate(body)
        except ValidationError as exc:
            errors = [f"{'.'.join(map(str, item['loc'])) or '组合参数'}：{item['msg']}"
                      for item in exc.errors(include_input=False, include_context=False)]
            raise HTTPException(422, "；".join(errors)) from exc
        try:
            fixed = snapshot(data_root) if any(item.source_id in BUILTINS for item in request.allocations) else None
            sleeves = []
            for item in request.allocations:
                if item.source_id in BUILTINS and fixed is not None:
                    sleeves.append(load_builtin(*fixed, item.source_id, request.initial_cash * item.weight))
                else:
                    sleeves.append(load_run(runtime, store, item.source_id))
            return calculate(request, sleeves)
        except BookError as exc:
            raise HTTPException(exc.status, str(exc)) from exc
        except ArithmeticError as exc:
            raise HTTPException(422, "组合金额或区间收益超出可计算范围。") from exc

    return router
