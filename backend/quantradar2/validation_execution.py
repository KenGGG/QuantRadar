"""Read-only execution comparisons for the pinned three-ETF decision study."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
import hashlib
import json
import math
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from . import decision_book as book, decision_market as market

BASELINE_CASH = 100_000
CAPITALS = (100_000, 1_000_000, 5_000_000, 10_000_000)
REASONS = {
    "missing_bar": "缺当日行情",
    "missing_open": "缺开盘价",
    "suspended": "开盘已知停牌",
    "missing_reference": "缺开盘前收参考价",
    "limit_up": "触及开盘涨停，买入受限",
    "limit_down": "触及开盘跌停，卖出受限",
    "volume_history": "前 20 个交易日量能不全",
    "volume_cap": "前 20 日均量参与率上限",
    "holdings": "可卖持仓不足",
    "cash": "可用现金不足",
}


class ExecutionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    initial_cash: Annotated[float, Field(strict=True, ge=1_000, le=100_000_000)] = BASELINE_CASH
    fee_bps: Annotated[float, Field(strict=True, ge=0, le=500)] = book.FEE_RATE * 10_000
    slippage_bps: Annotated[float, Field(strict=True, ge=0, le=500)] = 0
    participation_pct: Annotated[float, Field(strict=True, ge=0, le=100)] = book.VOLUME_FRACTION * 100
    delay_sessions: Annotated[int, Field(strict=True, ge=1, le=20)] = 1


@dataclass(frozen=True)
class Layer:
    id: str
    label: str
    delay: int
    lots: bool = False
    participation: float | None = None
    fee: float = 0.0
    slippage: float = 0.0


@dataclass
class Account:
    cash: float
    shares: dict[str, float] = field(default_factory=dict)


def _layers(params: ExecutionRequest) -> list[Layer]:
    delay = params.delay_sessions
    participation = params.participation_pct / 100
    return [
        Layer("ideal", "理想收盘权重", 0),
        Layer("next_open", "次日开盘", 1),
        *([Layer("delayed_open", f"T+{delay} 开盘", delay)] if delay > 1 else []),
        Layer("tradable", "整手、可交易与现金", delay, True),
        Layer("volume", "加滞后量能限制", delay, True, participation),
        Layer("cost", "加费用与滑点", delay, True, participation,
              params.fee_bps / 10_000, params.slippage_bps / 10_000),
    ]


def _targets(frames, budgets):
    """Combine the same frozen signals once for every counterfactual account."""
    targets = {}
    latest = {}
    for index, frame in enumerate(frames):
        if frame["issues"]:
            raise market.SnapshotError(f'{frame["date"]} 有未解决的行情问题，暂停执行对照。')
        if any(budgets.get(signal["strategy"], 0) > 0 for signal in frame["signals"]):
            latest.update((signal["strategy"], signal["targets"]) for signal in frame["signals"])
            target = book._combine(latest, budgets)
            if target.keys() - frame["bars"].keys():
                raise market.SnapshotError(f'{frame["date"]} 缺目标标的收盘行情，暂停执行对照。')
            targets[index] = target
    return targets


def _orders(target, account, equity, bars, layer, date):
    fractional = {
        symbol: target.get(symbol, 0) * equity / bars[symbol]["close"] - account.shares.get(symbol, 0)
        for symbol in sorted(target.keys() | account.shares.keys())
    }
    if layer.lots:
        orders = book._make_orders(target, account.shares, equity, bars)
        shares_by_symbol = {order["symbol"]: order["shares"] for order in orders}
        adjustments = [
            dict(symbol=symbol, fractional_delta=_value(quantity), lot_delta=shares_by_symbol.get(symbol, 0),
                 signed_adjustment=_value(shares_by_symbol.get(symbol, 0) - quantity))
            for symbol, quantity in fractional.items()
            if abs(shares_by_symbol.get(symbol, 0) - quantity) > 1e-9
        ]
        return [dict(order, signal_date=date) for order in orders], adjustments
    orders = [
        dict(symbol=symbol, shares=quantity, signal_date=date)
        for symbol, quantity in fractional.items() if abs(quantity) > 1e-9
    ]
    orders.sort(key=lambda order: (order["shares"] > 0, order["symbol"]))
    return orders, []


def _value(value):
    return round(value, 12)


def _settle(order, frames, index, account, layer):
    date, bars = frames[index]["date"], frames[index]["bars"]
    symbol, requested = order["symbol"], order["shares"]
    remaining = abs(requested)
    buying = requested > 0
    direction = 1 if buying else -1
    limits = []
    liquidity = None
    before = account.cash

    def restrict(maximum, code):
        nonlocal remaining
        if maximum < remaining:
            limits.append({"code": code, "unfilled_shares": _value(remaining - maximum)})
            remaining = maximum

    if layer.lots:
        opening, code, _ = book._open_quote(frames, index, symbol, buying, {})
        if code:
            restrict(0, code)
    else:
        bar = bars.get(symbol, {})
        opening = bar.get("open" if layer.delay else "close")
        if not opening:
            restrict(0, "missing_open" if bar else "missing_bar")

    if remaining and layer.participation is not None:
        volumes = book._lagged_volumes(frames, index, symbol)
        if len(volumes) < book.HISTORY:
            restrict(0, "volume_history")
        else:
            mean = sum(volumes) / book.HISTORY
            cap = math.floor(mean * layer.participation) * book.LOT
            liquidity = dict(start=frames[index - book.HISTORY]["date"], end=frames[index - 1]["date"],
                             sessions=book.HISTORY, average_lots=mean, cap_shares=cap,
                             requested_participation_pct=_value(abs(requested) / (mean * book.LOT) * 100)
                             if mean else None)
            restrict(cap, "volume_cap")

    price = None if opening is None or opening <= 0 else opening * (1 + direction * layer.slippage)
    held = account.shares.get(symbol, 0)
    if remaining:
        if not buying:
            restrict(held, "holdings")
        elif layer.lots:
            cost_per_share = price * (1 + layer.fee)
            restrict(max(0, math.floor(account.cash / cost_per_share / book.LOT)) * book.LOT, "cash")

    shares = direction * remaining if remaining else 0
    fee = book._f(remaining * price * layer.fee) if remaining else 0.0
    slippage = remaining * abs(price - opening) if remaining else 0.0
    if shares:
        account.cash -= shares * price + fee
        if layer.lots:
            account.cash = book._f(account.cash)
        new_held = held + shares
        if new_held:
            account.shares[symbol] = new_held
        else:
            account.shares.pop(symbol, None)
    status = "rejected" if not shares else "partial" if limits else "filled"
    return dict(
        date=date, signal_date=order["signal_date"], symbol=symbol, requested=_value(requested),
        shares=_value(shares), status=status, restrictions=limits, start_cash=_value(before),
        end_cash=_value(account.cash), reference_price=opening, price=_value(price) if shares else None,
        fee=fee, slippage=_value(slippage), liquidity=liquidity,
    )


def _check_holdings(account, bars):
    missing = account.shares.keys() - bars.keys()
    if missing:
        raise market.SnapshotError("缺持仓行情，暂停执行对照：" + "、".join(sorted(missing)))


def _equity(account, bars):
    _check_holdings(account, bars)
    return account.cash + sum(quantity * bars[symbol]["close"] for symbol, quantity in account.shares.items())


def _ledger(frames, targets, initial_cash, layer):
    account = Account(initial_cash)
    queue = {}
    days, fills, plans, superseded = [], [], [], []
    previous_equity = peak = initial_cash
    for index, frame in enumerate(frames):
        date, bars = frame["date"], frame["bars"]
        _check_holdings(account, bars)
        before_open = Account(account.cash, account.shares.copy())
        dividends = 0.0
        for symbol, held in account.shares.items():
            credit = held * bars[symbol]["dividend"]
            dividends += credit
            account.cash += credit
            if layer.lots:
                account.cash = book._f(account.cash)
        daily_fills = [_settle(order, frames, index, account, layer) for order in queue.pop(index, [])]
        if index in targets:
            equity = _equity(account, bars)
            superseded.extend(dict(order, canceled_date=date) for batch in queue.values() for order in batch)
            queue.clear()
            orders, adjustments = _orders(targets[index], account, equity, bars, layer, date)
            plans.append(dict(date=date, delay_sessions=layer.delay, orders=orders, rounding=adjustments))
            if layer.delay:
                if orders:
                    queue[index + layer.delay] = orders
            else:
                daily_fills.extend(_settle(order, frames, index, account, layer) for order in orders)
        equity = _equity(account, bars)
        carry = _equity(before_open, bars) - previous_equity
        execution_pnl = math.fsum(
            row["shares"] * (bars[row["symbol"]]["close"] - row["reference_price"])
            for row in daily_fills if row["shares"]
        )
        fees = math.fsum(row["fee"] for row in daily_fills)
        slippage = math.fsum(row["slippage"] for row in daily_fills)
        residual = equity - math.fsum((previous_equity, carry, dividends, execution_pnl, -fees, -slippage))
        peak = max(peak, equity)
        days.append(dict(date=date, equity=_value(equity), nav=_value(equity / initial_cash),
                         cash=_value(account.cash), drawdown=_value((peak - equity) / peak),
                         carry=_value(carry), dividends=_value(dividends), execution_pnl=_value(execution_pnl),
                         fees=_value(fees), slippage=_value(slippage), accounting_residual=_value(residual)))
        previous_equity = equity
        fills.extend(daily_fills)
    pending = [order for batch in queue.values() for order in batch]
    return days, fills, plans, pending, superseded


def _metrics(initial_cash, days, fills, plans, pending, superseded):
    counts = Counter(row["status"] for row in fills)
    by_reason = {}
    for row in fills:
        for limit in row["restrictions"]:
            bucket = by_reason.setdefault(limit["code"], dict(orders=0, partial=0, rejected=0, unfilled_shares=0))
            bucket["orders"] += 1
            bucket[row["status"]] += 1
            bucket["unfilled_shares"] += limit["unfilled_shares"]
    requested = math.fsum(abs(row["requested"]) for row in fills)
    executed = math.fsum(abs(row["shares"]) for row in fills)
    final = days[-1]["equity"] if days else initial_cash
    return dict(
        final_equity=final, total_return=_value(final / initial_cash - 1),
        max_drawdown=max((row["drawdown"] for row in days), default=0),
        fees=_value(math.fsum(row["fee"] for row in fills)),
        slippage=_value(math.fsum(row["slippage"] for row in fills)),
        requested_shares=_value(requested), executed_shares=_value(executed),
        fill_ratio=_value(executed / requested) if requested else None,
        filled=counts["filled"], partial=counts["partial"], rejected=counts["rejected"],
        constrained=counts["partial"] + counts["rejected"], restrictions=by_reason,
        peak_requested_participation_pct=max((
            row["liquidity"]["requested_participation_pct"] for row in fills
            if row["liquidity"] is not None and row["liquidity"]["requested_participation_pct"] is not None
        ), default=None),
        lot_adjustments=sum(len(plan["rounding"]) for plan in plans),
        below_lot=sum(not row["lot_delta"] for plan in plans for row in plan["rounding"]),
        pending=len(pending), superseded=len(superseded),
        unfilled_share_residual=_value(requested - executed - math.fsum(
            row["unfilled_shares"] for row in by_reason.values())),
        max_accounting_residual=max((abs(row["accounting_residual"]) for row in days), default=0),
    )


def _study(frames, targets, initial_cash, layer):
    days, fills, plans, pending, superseded = _ledger(frames, targets, initial_cash, layer)
    return dict(id=layer.id, label=layer.label, days=days, fills=fills, plans=plans, pending=pending,
                superseded=superseded, metrics=_metrics(initial_cash, days, fills, plans, pending, superseded))


def _bridge(stages):
    steps = [
        dict(previous=before["id"], stage=after["id"], label=after["label"],
             drag_return=_value(before["metrics"]["total_return"] - after["metrics"]["total_return"]),
             drag_cash=_value(before["metrics"]["final_equity"] - after["metrics"]["final_equity"]))
        for before, after in zip(stages, stages[1:])
    ]
    total_return = stages[0]["metrics"]["total_return"] - stages[-1]["metrics"]["total_return"]
    total_cash = stages[0]["metrics"]["final_equity"] - stages[-1]["metrics"]["final_equity"]
    return dict(steps=steps, total_drag_return=_value(total_return), total_drag_cash=_value(total_cash),
                return_residual=_value(total_return - math.fsum(row["drag_return"] for row in steps)),
                cash_residual=_value(total_cash - math.fsum(row["drag_cash"] for row in steps)))


def _baseline(frames, targets, selected, params):
    old = book.simulate(frames, market.DEFAULT_BUDGETS, BASELINE_CASH)
    alternative = selected if params == ExecutionRequest() else _study(
        frames, targets, BASELINE_CASH, _layers(ExecutionRequest())[-1],
    )
    days = []
    max_equity_delta = max_cash_delta = 0
    for legacy, current in zip(old["days"], alternative["days"], strict=True):
        equity_delta = abs(legacy["equity"] - book._f(current["equity"]))
        cash_delta = abs(legacy["cash"] - book._f(current["cash"]))
        max_equity_delta = max(max_equity_delta, equity_delta)
        max_cash_delta = max(max_cash_delta, cash_delta)
        days.append(dict(date=legacy["date"], nav=_value(legacy["equity"] / BASELINE_CASH)))
    keys = ("signal_date", "symbol", "requested", "shares", "fee", "status")
    original_fills = [(legacy["date"], row["price"], *(row[key] for key in keys))
                      for legacy in old["days"] for row in legacy["fills"]]
    compared_fills = [(row["date"], book._f(row["reference_price"]) if row["reference_price"] is not None else None,
                       *(row[key] for key in keys)) for row in alternative["fills"]]
    mismatches = sum(a != b for a, b in zip(original_fills, compared_fills))
    mismatches += abs(len(original_fills) - len(compared_fills))
    return dict(label="决策账本原口径", initial_cash=BASELINE_CASH, params=ExecutionRequest().model_dump(),
                metrics=old["metrics"], days=days, receipts_compared=len(original_fills),
                receipt_mismatches=mismatches, max_equity_delta=_value(max_equity_delta),
                max_cash_delta=_value(max_cash_delta),
                matched=mismatches == 0 and max_equity_delta <= 1e-6 and max_cash_delta <= 1e-6)


def calculate(data_root: Path, params: ExecutionRequest) -> dict:
    raw, source = market.load_snapshot(data_root)
    frames, budgets, initial = book._normalize(raw, market.DEFAULT_BUDGETS, params.initial_cash)
    targets = _targets(frames, budgets)
    layers = _layers(params)
    stages = [_study(frames, targets, initial, layer) for layer in layers]
    selected = stages[-1]
    capacity = []
    unlimited = replace(layers[-1], participation=None)
    for capital in sorted({*CAPITALS, initial}):
        stress = selected if capital == initial else _study(frames, targets, capital, layers[-1])
        without_volume = _study(frames, targets, capital, unlimited)
        capacity.append(dict(initial_cash=capital, selected=capital == initial, **stress["metrics"],
                             unlimited_volume_return=without_volume["metrics"]["total_return"],
                             volume_drag_return=_value(without_volume["metrics"]["total_return"]
                                                       - stress["metrics"]["total_return"])))
    baseline = _baseline(frames, targets, selected, params)
    evidence = dict(
        source={**source, "warnings": [source["warnings"][0], source["warnings"][1]]},
        artifacts=[dict(name=str(path.as_posix()), sha256=sha) for path, sha in market.FILES.values()],
        instruments=market.INSTRUMENTS, registry=market.REGISTRY, budgets=budgets,
        target_batches=[dict(date=frames[index]["date"], weights=weights) for index, weights in targets.items()],
        method=[
            "同一已冻结信号带，各层按自身收盘权益与目标权重计算订单。理想层在信号日收盘以小数份额即时成交，仅作诊断。",
            "次开及延迟开盘诊断层使用信号日收盘委托份额，允许现金因跳空暂时为负。整手层起按 100 份取整、禁止借款及卖空。",
            "现金分红在执行前入账，开盘先卖后买，同方向按代码排序。延迟以交易日计，每批仅尝试一次。新信号取代还未到执行日的旧委托，单列撤单及期末待执行。",
            "整手层起按原账本以前收除息参考价判断涨跌停，同时检查开盘价及已知停牌状态。冻结样本缺文件、哈希不符或缺行情均阻断。",
            "先检查开盘可交易，再用执行日前 20 个完整交易日的日均量 × 参与率向下取整手，最后扣减持仓或现金不足部分。冻结成交量按大 QMT 原始手数处理。各原因份额按此顺序分配。",
            "成交以开盘价加减固定不利滑点作为成本记账价，费用按记账成交金额单边收取。滑点可减少可买整手数。日线不能验证开盘竞价深度、真实冲击或可成交量。",
            "容量对照保持资金、整手、可交易、延迟及费用和滑点相同，仅取消量能上限。最高委托参与率按执行日开盘前可得均量计算。",
            "拖累按上一层减本层计算，可为负。各层持仓、复利路径及后续委托不同。期末层差同时含直接约束影响和后续路径差。",
            "逐日账务残差对比权益变化与存量市值变化、分红、成交至收盘价差、费用和滑点。金额保留足够精度以观察原账本的微元舍入。",
        ],
        baseline={key: value for key, value in baseline.items() if key != "days"},
    )
    result = dict(version=1, mode="historical_execution_study", params=params.model_dump(),
                  evidence=evidence, stages=stages, bridge=_bridge(stages), capacity=capacity,
                  baseline=baseline, restriction_labels=REASONS)
    identity = json.dumps(result, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))
    result["run_id"] = hashlib.sha256(identity.encode()).hexdigest()
    return result


def build_router(runtime, data_root, store, research) -> APIRouter:
    router = APIRouter(prefix="/api/v2/validation")

    @router.get("/execution")
    def defaults():
        return JSONResponse(ExecutionRequest().model_dump(), headers={"Cache-Control": "no-store"})

    @router.post("/execution")
    def run(params: ExecutionRequest):
        try:
            return JSONResponse(calculate(data_root, params), headers={"Cache-Control": "no-store"})
        except market.SnapshotError as exc:
            raise HTTPException(409, str(exc)) from None
        except (ValueError, ArithmeticError, OSError):
            raise HTTPException(409, "冻结输入或执行账本无法核对，暂停模拟。") from None

    return router
