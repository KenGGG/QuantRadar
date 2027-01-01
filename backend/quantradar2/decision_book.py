"""工位 B：单账户逐日模拟撮合（纯函数，不读文件、不访问任何外部服务）。

接口与逐字段语义取自 ops/qrd1/contract.md「仓位及统一账户」段：
    simulate(frames, budgets, initial_cash=100000) -> {"days": [...], "metrics": {...}}

时间顺序（每一天）：
    1) 校验；2) 权益分红到账；3) 上个计划的开盘撮合；4) 收盘估值；5) 收盘生成新计划。
收盘计划只用当日及以前已知的数据；开盘撮合只用开盘价、今日分红、开盘已知的 suspended
标记、前收和前 20 个完整交易日成交量，绝不使用当日收盘价或当日总量。所有金额为元、
份额为整数（ETF 用“份”）、收益/回撤为小数。
计算全程为普通 float，输出统一保留 6 位小数（价格阈值用 Decimal 按 0.001 元四舍五入）。
"""
from __future__ import annotations

import math
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

__all__ = ["simulate"]

LOT = 100                 # 一手 100 份，买入整手
FEE_RATE = 0.001          # 单边千一
PRICE_LIMIT = 0.10        # 开盘相对前收除息参考价涨跌 10% 拒买/拒卖
STOCK_PRICE_TICK = Decimal("0.01")
ETF_PRICE_TICK = Decimal("0.001")
_PRICE_TICKS = (STOCK_PRICE_TICK, ETF_PRICE_TICK)
HISTORY = 20              # 前 20 个完整交易日
VOLUME_FRACTION = 0.01    # 均量 1% 向下取整手
SCALE = 6                 # 输出精度


# ---------- 确定性辅助 ----------

def _finite(value):
    """只接受有限实数（bool 不算数值）。"""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _r3(value):
    """按 0.001 元四舍五入（ROUND_HALF_UP，而非银行家舍入）。"""
    if not _finite(value):
        _bad("价格阈值计算出现非有限值")
    return float(Decimal(str(value)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))


def round_to_price_tick(value, tick):
    """按已校验的价格档四舍五入，保留 Decimal 供边界比较。"""
    try:
        return Decimal(str(value)).quantize(tick, rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise ValueError("decision_book: 价格无法按指定档位取整") from exc


def price_limit_bounds(previous_close, dividend, tick):
    """按价格档计算除息参考价与上下限，返回 (跌停价, 涨停价)。"""
    reference = round_to_price_tick(Decimal(str(previous_close)) - Decimal(str(dividend)), tick)
    limit = Decimal(str(PRICE_LIMIT))
    return (
        round_to_price_tick(reference * (1 - limit), tick),
        round_to_price_tick(reference * (1 + limit), tick),
    )


def _f(value):
    """输出用：有限数保留 6 位小数；非有限计算结果一律拒绝，不得吞为 0。"""
    value = float(value)
    if not math.isfinite(value):
        _bad("计算结果非有限，不得静默归零")
    return round(value, SCALE)


def _bad(reason):
    raise ValueError("decision_book: " + reason)


# ---------- 输入规范化 / 校验（非法输入直接 ValueError，绝不静默忽略） ----------

def _check_budgets(budgets):
    if not isinstance(budgets, dict):
        _bad("budgets 必须为字典")
    result = {}
    total = 0.0
    for name, weight in budgets.items():
        if not isinstance(name, str) or not name:
            _bad("策略名必须非空字符串")
        if not _finite(weight) or weight < 0.0 or weight > 1.0:
            _bad("预算必须在 [0,1] 内：%s" % name)
        result[name] = float(weight)
        total += float(weight)
    if total > 1.0 + 1e-9:
        _bad("预算之和不得超过 1")
    return result


def _check_price_ticks(price_ticks):
    if price_ticks is None:
        return {}
    if not isinstance(price_ticks, dict):
        _bad("price_ticks 必须为按标的代码索引的字典")
    result = {}
    for symbol, value in price_ticks.items():
        if not isinstance(symbol, str) or not symbol:
            _bad("price_ticks 标的代码必须为非空字符串")
        try:
            tick = Decimal(str(value))
        except InvalidOperation:
            _bad("price_ticks 档位必须为 0.01 或 0.001")
        if not tick.is_finite() or tick not in _PRICE_TICKS:
            _bad("price_ticks 档位必须为 0.01 或 0.001")
        result[symbol] = _PRICE_TICKS[_PRICE_TICKS.index(tick)]
    return result


def _check_bar(symbol, raw):
    if not isinstance(symbol, str) or not symbol:
        _bad("标的代码必须非空字符串")
    if not isinstance(raw, dict):
        _bad("bars[%s] 必须为字典" % symbol)
    close = raw.get("close")
    if not _finite(close) or close <= 0:
        _bad("收盘价必须为正有限数：%s" % symbol)
    opening = raw.get("open")
    if opening is not None and (not _finite(opening) or opening < 0):
        _bad("开盘价必须为非负有限数或缺失：%s" % symbol)
    volume = raw.get("volume", 0)
    if not _finite(volume) or volume < 0:
        _bad("成交量必须为非负有限数：%s" % symbol)
    dividend = raw.get("dividend", 0)
    if not _finite(dividend) or dividend < 0:
        _bad("分红必须为非负有限数：%s" % symbol)
    # 停牌是开盘即已知的状态，严格布尔；不得用当天整日成交量事后推断。
    suspended = raw.get("suspended", False)
    if not isinstance(suspended, bool):
        _bad("suspended 必须为严格布尔值：%s" % symbol)
    return {
        "open": float(opening) if opening is not None else None,
        "close": float(close),
        "volume": float(volume),
        "dividend": float(dividend),
        "suspended": suspended,
    }


def _check_signals(raw):
    if not isinstance(raw, list):
        _bad("signals 必须为数组")
    result = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict):
            _bad("单条 signal 必须为字典")
        name = item.get("strategy")
        if not isinstance(name, str) or not name:
            _bad("strategy 必须非空字符串")
        if name in seen:
            _bad("同一交易日出现重复信号：%s" % name)
        seen.add(name)
        if "targets" not in item:
            _bad("信号缺少 targets 字段：%s（显式空字典 {} 才表示退到现金）" % name)
        raw_targets = item["targets"]
        if not isinstance(raw_targets, dict):
            _bad("targets 必须为字典：%s" % name)
        targets = {}
        for symbol, weight in raw_targets.items():
            if not isinstance(symbol, str) or not symbol:
                _bad("目标标的代码必须非空字符串")
            if not _finite(weight) or weight < 0:
                _bad("目标权重必须为非负有限数：%s/%s" % (name, symbol))
            targets[symbol] = float(weight)
        if sum(targets.values()) > 1.0 + 1e-9:
            _bad("单策略目标权重和不得超过 1：%s" % name)
        reason = item.get("reason", "")
        if not isinstance(reason, str):
            reason = str(reason)
        result.append({"strategy": name, "targets": targets, "reason": reason})
    return result


def _normalize(frames, budgets, initial_cash):
    budgets = _check_budgets(budgets)
    if not _finite(initial_cash) or initial_cash < 0:
        _bad("initial_cash 必须为非负有限数")
    if not isinstance(frames, (list, tuple)):
        _bad("frames 必须为数组")

    normalized = []
    previous_date = None
    for frame in frames:
        if not isinstance(frame, dict):
            _bad("单日 frame 必须为字典")
        date = frame.get("date")
        if not isinstance(date, str) or not date:
            _bad("date 必须非空字符串")
        if previous_date is not None and date <= previous_date:
            _bad("frames 必须按交易日严格升序")
        previous_date = date

        raw_bars = frame.get("bars", {})
        if not isinstance(raw_bars, dict):
            _bad("bars 必须为字典")
        bars = {s: _check_bar(s, b) for s, b in raw_bars.items()}

        signals = _check_signals(frame.get("signals", []))

        issues = frame.get("issues", [])
        if not isinstance(issues, list):
            _bad("issues 必须为数组")
        issues = [str(x) for x in issues]

        normalized.append({"date": date, "bars": bars, "signals": signals, "issues": issues})
    return normalized, budgets, float(initial_cash)


# ---------- 组合目标 ----------

def _combine(latest, budgets):
    """同代码相加；零预算策略不贡献；只保留正权重。"""
    combined = {}
    for name, targets in latest.items():
        weight = budgets.get(name, 0.0)
        if weight <= 0:
            continue
        for symbol, target_weight in targets.items():
            combined[symbol] = combined.get(symbol, 0.0) + weight * target_weight
    return {s: w for s, w in combined.items() if w > 1e-12}


def _parts(latest, budgets, symbol):
    """各策略对该标的的加权后贡献（只列正贡献，便于审计）。"""
    result = {}
    for name, targets in latest.items():
        weight = budgets.get(name, 0.0)
        contribution = weight * targets.get(symbol, 0.0)
        if weight > 0 and contribution > 1e-12:
            result[name] = _f(contribution)
    return result


# ---------- 开盘撮合 ----------

def _rejected(order, price, reason):
    return {
        "signal_date": order["plan_date"],
        "symbol": order["symbol"],
        "requested": order["shares"],
        "shares": 0,
        "price": None if price is None or not _finite(price) else _f(price),
        "fee": 0.0,
        "status": "rejected",
        "reason": reason,
    }


def _open_quote(frames, index, symbol, buying, price_ticks):
    """返回开盘价、可交易检查代码及旧账本文案。"""
    bar = frames[index]["bars"].get(symbol)
    if bar is None:
        return None, "missing_bar", "缺当日行情，不能成交"
    opening = bar["open"]
    if opening is None or not _finite(opening) or opening <= 0:
        return opening, "missing_open", "缺开盘价，不得成交"
    if bar["suspended"]:
        return opening, "suspended", "开盘已知停牌，不得成交"

    # 前收除息参考价：前一日收盘价减去今日每股分红。
    if index == 0:
        return opening, "missing_reference", "无前收参考价"
    previous = frames[index - 1]["bars"].get(symbol)
    if previous is None:
        return opening, "missing_reference", "缺前收参考价"
    tick = price_ticks.get(symbol)
    if tick is None:
        # 保留旧调用方的千分价格档及原有浮点运算顺序。
        reference = _r3(previous["close"] - bar["dividend"])
        boundary = _r3(reference * (1.0 + PRICE_LIMIT if buying else 1.0 - PRICE_LIMIT))
        comparison_price = opening
    else:
        lower, upper = price_limit_bounds(previous["close"], bar["dividend"], tick)
        boundary = upper if buying else lower
        comparison_price = round_to_price_tick(opening, tick)
    if buying and comparison_price >= boundary:
        return opening, "limit_up", "开盘涨幅达 10%，拒买"
    if (not buying) and comparison_price <= boundary:
        return opening, "limit_down", "开盘跌幅达 10%，拒卖"
    return opening, None, None


def _lagged_volumes(frames, index, symbol):
    """只取执行日开盘前已结束的交易日。"""
    window = frames[max(0, index - HISTORY):index]
    volumes = []
    for day in window:
        day_bar = day["bars"].get(symbol)
        if day_bar is None:
            break
        volumes.append(day_bar["volume"])
    return volumes


def _fill(order, frames, index, cash, shares, price_ticks):
    """撮合一条昨日收盘订单。输入为当前现金/持仓，返回 (fill, cash, shares, fee)。"""
    symbol = order["symbol"]
    requested = order["shares"]
    buying = requested > 0
    magnitude = abs(requested)
    opening, code, reason = _open_quote(frames, index, symbol, buying, price_ticks)
    if code is not None:
        return _rejected(order, opening, reason), cash, shares, 0.0

    # 量能上限：前 20 个完整交易日均量的 1%，向下取整手（含卖出）。缺历史则拒绝。
    volumes = _lagged_volumes(frames, index, symbol)
    if len(volumes) < HISTORY:
        return _rejected(order, opening, "历史不足 20 个完整交易日"), cash, shares, 0.0
    cap_lots = math.floor((sum(volumes) / HISTORY) * VOLUME_FRACTION)
    if cap_lots <= 0:
        return _rejected(order, opening, "量能上限不足一手"), cash, shares, 0.0
    cap_shares = cap_lots * LOT

    if buying:
        affordable_lots = math.floor(cash / (opening * (1.0 + FEE_RATE)) / LOT)
        filled = min(magnitude, cap_shares, affordable_lots * LOT)
        if filled <= 0:
            return _rejected(order, opening, "现金不足，不得借贷"), cash, shares, 0.0
    else:
        held = shares.get(symbol, 0)
        if held <= 0:
            return _rejected(order, opening, "无可卖持仓，不得卖空"), cash, shares, 0.0
        filled = min(magnitude, cap_shares, held)
        if filled <= 0:
            return _rejected(order, opening, "无可卖持仓"), cash, shares, 0.0

    fee = round(filled * opening * FEE_RATE, SCALE)
    filled_shares = filled if buying else -filled
    if buying:
        cash = round(cash - filled * opening - fee, SCALE)
        shares[symbol] = shares.get(symbol, 0) + filled
    else:
        cash = round(cash + filled * opening - fee, SCALE)
        remaining = held - filled
        if remaining:
            shares[symbol] = remaining
        else:
            shares.pop(symbol, None)

    status = "filled" if filled == magnitude else "partial"
    reason = "成交" if status == "filled" else "部分成交（量能/现金上限），未成交部分不追"
    result = {
        "signal_date": order["plan_date"],
        "symbol": symbol,
        "requested": requested,
        "shares": filled_shares,
        "price": _f(opening),
        "fee": fee,
        "status": status,
        "reason": reason,
    }
    return result, cash, shares, fee


# ---------- 收盘计划 ----------

def _make_orders(combined, shares, equity, bars):
    """按最新合并权重重置组合；同标的只出一条净额订单，先卖后买。"""
    orders = []
    for symbol in sorted(set(combined) | set(shares)):
        day_bar = bars.get(symbol)
        if day_bar is None:
            _bad("目标标的缺当日行情，不得静默跳过：%s" % symbol)
        close = day_bar["close"]
        target_weight = combined.get(symbol, 0.0)
        desired = int(math.floor(target_weight * equity / close / LOT)) * LOT
        current = shares.get(symbol, 0)
        delta = desired - current
        if delta == 0:
            continue
        current_weight = current * close / equity if equity > 0 else 0.0
        verb = "买入" if delta > 0 else "卖出"
        reason = "目标%.2f%%，当前%.2f%%，%s至%d份" % (
            target_weight * 100.0, current_weight * 100.0, verb, desired)
        orders.append({"symbol": symbol, "shares": delta, "reason": reason})
    orders.sort(key=lambda o: (o["shares"] > 0, o["symbol"]))
    return orders


def _positions(combined, shares, equity, bars, latest, budgets):
    result = []
    for symbol in sorted(set(combined) | set(shares)):
        held = shares.get(symbol, 0)
        day_bar = bars.get(symbol)
        close = day_bar["close"] if day_bar is not None else 0.0
        weight = held * close / equity if (held > 0 and equity > 0 and close > 0) else 0.0
        result.append({
            "symbol": symbol,
            "shares": held,
            "weight": _f(weight),
            "target": _f(combined.get(symbol, 0.0)),
            "parts": _parts(latest, budgets, symbol),
        })
    return result


# ---------- 主入口 ----------

def simulate(frames, budgets, initial_cash=100000, *, price_ticks=None):
    """逐日模拟撮合，返回 {days, metrics}。

    price_ticks 可按代码指定股票 0.01 或 ETF 0.001 的价格档。
    未指定档位的代码沿用原千分价格比较。
    """
    price_ticks = _check_price_ticks(price_ticks)
    frames, budgets, initial_cash = _normalize(frames, budgets, initial_cash)

    cash = initial_cash
    shares = {}                       # symbol -> 正整份额
    latest = {}                       # strategy -> 最新有效目标（显式 {} 表示退到现金）
    combined = {}                     # 最近合并权重
    pending = []                      # 昨日收盘生成、今日开盘执行的订单
    peak = initial_cash
    total_fees = 0.0
    fill_count = 0
    days = []

    for index, frame in enumerate(frames):
        date = frame["date"]
        bars = frame["bars"]
        blockers = list(frame["issues"])

        # 已持有标的必须有当日行情，否则属于非法输入，不得当作清仓。
        for symbol, held in shares.items():
            if held > 0 and symbol not in bars:
                _bad("缺持仓行情：%s 于 %s" % (symbol, date))

        # 1) 权益事件：同日分红到账后才成交。
        for symbol, held in shares.items():
            if held > 0:
                cash = round(cash + held * bars[symbol]["dividend"], SCALE)

        # 2) 上个信号的开盘执行（先卖后买）。
        fills = []
        for order in pending:
            fill, cash, shares, fee = _fill(order, frames, index, cash, shares, price_ticks)
            fills.append(fill)
            total_fees = round(total_fees + fee, SCALE)
            if fill["status"] in ("filled", "partial") and fill["shares"] != 0:
                fill_count += 1
        pending = []

        # 3) 收盘估值。
        equity = cash + sum(held * bars[symbol]["close"] for symbol, held in shares.items())
        peak = max(peak, equity)
        drawdown = (peak - equity) / peak if peak > 0 else 0.0

        # 4) 收盘生成新计划。先以候选状态合并权重，核对全部实际需交易标的：
        #    任一正预算目标缺当日行情则 blocked（issues 写明代码、禁止新增单、
        #    不更新有效目标）。零预算策略不贡献合并权重，不会阻断账户。
        #    仅看当前 signals 不足：其他策略上次未成交买单留下的旧目标同样在候选合并中。
        today_orders = []
        extra_issues = []
        if blockers:
            state = "blocked"
        else:
            candidate_latest = dict(latest)
            positive_update = False
            for signal in frame["signals"]:
                name = signal["strategy"]
                candidate_latest[name] = dict(signal["targets"])
                if budgets.get(name, 0.0) > 0:
                    positive_update = True
            if positive_update:
                candidate_combined = _combine(candidate_latest, budgets)
                missing = sorted(s for s in candidate_combined if s not in bars)
                if missing:
                    state = "blocked"
                    extra_issues = ["目标标的缺当日行情：" + "、".join(missing)]
                else:
                    latest = candidate_latest
                    combined = candidate_combined
                    today_orders = _make_orders(combined, shares, equity, bars)
                    pending = [dict(o, plan_date=date) for o in today_orders]
                    state = "plan" if today_orders else "hold"
            else:
                # 无正预算更新：不重算，沿用上次合并权重（零预算信号仅记录目标）
                latest = candidate_latest
                state = "hold"

        days.append({
            "date": date,
            "equity": _f(equity),
            "cash": _f(cash),
            "drawdown": _f(drawdown),
            "state": state,
            "issues": list(blockers) + extra_issues,
            "signals": [dict(s, targets=dict(s["targets"])) for s in frame["signals"]],
            "positions": _positions(combined, shares, equity, bars, latest, budgets),
            "orders": [dict(o) for o in today_orders],
            "fills": fills,
        })

    final_equity = days[-1]["equity"] if days else initial_cash
    return {
        "days": days,
        "metrics": {
            "total_return": _f((final_equity - initial_cash) / initial_cash) if initial_cash > 0 else 0.0,
            "max_drawdown": _f(max((d["drawdown"] for d in days), default=0.0)),
            "fees": _f(total_fees),
            "fill_count": fill_count,
        },
    }
