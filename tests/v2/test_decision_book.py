"""工位 B 回归用例：单账户逐日模拟撮合（纯函数，不读文件/外部服务）。

覆盖 T+1、前缀一致、重复代码合并、现金与分红、部分/拒绝成交、
缺失与清仓区别、成本、无未来数据条件以及非法输入边界。
"""
import copy

import pytest

from quantradar2.decision_book import simulate

S = "510300.SH"


# ---------- 夹具 ----------

def bar(open=10.0, close=10.0, volume=100000, dividend=0):
    return {"open": open, "close": close, "volume": volume, "dividend": dividend}


def day(date, bars=None, signals=None, issues=None):
    return {
        "date": date,
        "bars": {S: bar()} if bars is None else bars,
        "signals": [] if signals is None else signals,
        "issues": [] if issues is None else issues,
    }


def warmup(n, **bar_kwargs):
    """n 个无信号的交易日，用于凑够 20 日量能历史。"""
    return [day("2026-01-%02d" % (i + 1), {S: bar(**bar_kwargs)}) for i in range(n)]


def sig(strategy, targets, reason="test"):
    return {"strategy": strategy, "targets": targets, "reason": reason}


# ---------- 结构 / 首日 ----------

def test_day_and_metric_keys_complete():
    result = simulate(warmup(2), {"rotation": 1.0})
    assert set(result) == {"days", "metrics"}
    assert len(result["days"]) == 2
    keys = {"date", "equity", "cash", "drawdown", "state", "issues",
            "signals", "positions", "orders", "fills"}
    for entry in result["days"]:
        assert set(entry) == keys
    assert set(result["metrics"]) == {"total_return", "max_drawdown", "fees", "fill_count"}


def test_first_day_empty_position_and_cash():
    result = simulate([day("2026-01-01", {S: bar()})], {"rotation": 1.0})
    entry = result["days"][0]
    assert entry["positions"] == []
    assert entry["equity"] == 100000.0
    assert entry["cash"] == 100000.0
    assert entry["state"] == "hold"
    assert entry["orders"] == [] and entry["fills"] == []
    assert result["metrics"]["total_return"] == 0.0


def test_empty_frames_returns_zero_metrics():
    result = simulate([], {"rotation": 1.0})
    assert result["days"] == []
    assert result["metrics"]["total_return"] == 0.0
    assert result["metrics"]["fill_count"] == 0


# ---------- T+1 / 信号与成交日期 ----------

def test_signal_fills_next_open_with_signal_date_and_no_same_day_round_trip():
    frames = warmup(21)
    frames[20]["signals"] = [sig("rotation", {S: 0.5})]           # 收盘计划：买
    frames.append(day("2026-01-22", {S: bar()},
                      [sig("rotation", {})]))                    # 买成交 + 收盘计划：卖
    frames.append(day("2026-01-23", {S: bar()}))                  # 卖成交
    result = simulate(frames, {"rotation": 1.0})
    d20, d21, d22 = result["days"][20], result["days"][21], result["days"][22]

    assert d20["state"] == "plan" and d20["fills"] == []          # 当日不下单成交
    assert d20["signals"] == frames[20]["signals"]                # 当日信号原样留痕
    buy = d21["fills"][0]
    assert buy["signal_date"] == frames[20]["date"]
    assert buy["requested"] == d20["orders"][0]["shares"] == 5000
    assert buy["shares"] == 5000 and buy["status"] == "filled"
    assert d21["orders"][0]["shares"] == -5000                    # 次日收盘才产生卖单
    sell = d22["fills"][0]
    assert sell["signal_date"] == frames[21]["date"]
    assert sell["shares"] == -5000                               # 最早 T+1 才可卖
    assert all(f["shares"] > 0 for f in d21["fills"])             # 当日只有买，无日内回转


# ---------- 部分成交 / 拒绝成交 ----------

def test_partial_fill_by_volume_cap():
    frames = warmup(22, volume=100)                               # 均量100手 -> 上限1手=100份
    frames[20]["signals"] = [sig("rotation", {S: 0.5})]           # 想买5000
    fill = simulate(frames, {"rotation": 1.0})["days"][21]["fills"][0]
    assert fill["status"] == "partial"
    assert fill["requested"] == 5000 and fill["shares"] == 100
    assert fill["reason"]


def test_reject_when_history_short():
    frames = warmup(6)
    frames[4]["signals"] = [sig("rotation", {S: 0.5})]
    fill = simulate(frames, {"rotation": 1.0})["days"][5]["fills"][0]
    assert fill["status"] == "rejected"
    assert "历史不足" in fill["reason"]
    assert fill["shares"] == 0 and fill["fee"] == 0.0


def test_reject_buy_on_ten_percent_up():
    frames = warmup(22)
    frames[20]["signals"] = [sig("rotation", {S: 0.5})]
    frames[21]["bars"][S]["open"] = 11.0                          # 前收10 -> 涨10%
    fill = simulate(frames, {"rotation": 1.0})["days"][21]["fills"][0]
    assert fill["status"] == "rejected" and "拒买" in fill["reason"]


def test_reject_sell_on_ten_percent_down():
    frames = warmup(21)
    frames[20]["signals"] = [sig("rotation", {S: 0.5})]           # T+1 买入5000
    frames.append(day("2026-01-22", {S: bar()},
                      [sig("rotation", {})]))                    # 买成交 + 收盘卖单
    frames.append(day("2026-01-23", {S: bar(open=9.0, close=10.0)}))  # 卖单开盘跌10%
    result = simulate(frames, {"rotation": 1.0})
    assert result["days"][21]["fills"][0]["status"] == "filled"
    fill = result["days"][22]["fills"][0]
    assert fill["status"] == "rejected" and "拒卖" in fill["reason"]
    assert fill["requested"] == -5000 and fill["shares"] == 0


@pytest.mark.parametrize(("opening", "status"), [(11.032, "filled"), (11.033, "rejected")])
def test_explicit_etf_price_tick_preserves_default_receipts(opening, status):
    frames = warmup(21)
    frames[-1]["bars"][S]["close"] = 10.03
    frames[-1]["signals"] = [sig("rotation", {S: 0.5})]
    frames.append(day("2026-01-22", {S: bar(open=opening)}))
    budgets = {"rotation": 1.0}
    default = simulate(frames, budgets)
    assert default["days"][-1]["fills"][0]["status"] == status
    assert simulate(frames, budgets, price_ticks={S: 0.001}) == default
    assert simulate(frames, budgets, price_ticks={"600000.SH": 0.01}) == default


@pytest.mark.parametrize(("opening", "status"), [(11.02, "filled"), (11.03, "rejected")])
def test_stock_tick_applies_to_exdividend_reference_and_limit(opening, status):
    symbol = "600000.SH"
    frames = [
        day(frame["date"], {symbol: frame["bars"][S]}) for frame in warmup(20)
    ]
    frames[-1]["bars"][symbol]["close"] = 10.095
    frames[-1]["signals"] = [sig("rotation", {symbol: 0.5})]
    frames.append(day("2026-01-21", {symbol: bar(open=opening, dividend=0.07)}))
    budgets = {"rotation": 1.0}
    # Exact reference 10.095 - 0.07 = 10.025 rounds to 10.03 before applying 10%.
    result = simulate(frames, budgets, price_ticks={symbol: "0.010"})
    fill = result["days"][-1]["fills"][0]
    assert fill["status"] == status


@pytest.mark.parametrize("ticks", [
    [], {S: 0}, {S: 0.005}, {S: True}, {S: None}, {S: float("inf")}, {S: "sNaN"}, {"": 0.01},
])
def test_reject_invalid_price_ticks_without_orders(ticks):
    with pytest.raises(ValueError, match="price_ticks"):
        simulate([], {"rotation": 1.0}, price_ticks=ticks)


def test_reject_missing_open_and_suspension():
    frames = warmup(22)
    frames[20]["signals"] = [sig("rotation", {S: 0.5})]
    frames[21]["bars"][S]["open"] = None
    fill = simulate(frames, {"rotation": 1.0})["days"][21]["fills"][0]
    assert fill["status"] == "rejected" and "开盘价" in fill["reason"]
    assert fill["price"] is None

    frames = warmup(22)
    frames[20]["signals"] = [sig("rotation", {S: 0.5})]
    frames[21]["bars"][S]["suspended"] = True                      # 开盘已知停牌
    fill = simulate(frames, {"rotation": 1.0})["days"][21]["fills"][0]
    assert fill["status"] == "rejected" and "停牌" in fill["reason"]


def test_suspension_known_at_open_not_inferred_from_today_volume():
    """当天整日成交量属事后信息：同开盘价下，零量与非零量回执必须一致。"""
    def receipt(today_volume):
        frames = warmup(22)
        frames[20]["signals"] = [sig("rotation", {S: 0.5})]
        frames[21]["bars"][S]["open"] = 10.0
        frames[21]["bars"][S]["volume"] = today_volume
        return simulate(frames, {"rotation": 1.0})["days"][21]["fills"][0]

    assert receipt(0) == receipt(100000)
    assert receipt(0)["status"] == "filled"                       # 零量本身不再拒单


def test_suspended_requires_strict_bool():
    for bad in (0, 1, "true", None):
        frames = warmup(2)
        frames[0]["bars"][S]["suspended"] = bad
        with pytest.raises(ValueError):
            simulate(frames, {"rotation": 1.0})


def test_partial_fill_not_chased():
    frames = warmup(23, volume=100)
    frames[20]["signals"] = [sig("rotation", {S: 0.5})]
    result = simulate(frames, {"rotation": 1.0})
    assert result["days"][21]["fills"][0]["status"] == "partial"
    assert result["days"][21]["orders"] == []                     # 无新信号，不补单
    assert result["days"][22]["fills"] == []                      # 未成交部分不自动追


# ---------- 现金 / 分红 ----------

def test_dividend_credited_before_fill():
    frames = warmup(21)
    frames[20]["signals"] = [sig("rotation", {S: 0.5})]           # 买入5000 @10
    frames.append(day("2026-01-22", {S: bar()}))                  # 买入成交
    frames.append(day("2026-01-23", {S: bar(close=10.0, dividend=0.5)}))
    result = simulate(frames, {"rotation": 1.0})
    cash_after_buy = 100000 - 50000 - 50
    assert result["days"][21]["cash"] == cash_after_buy
    assert result["days"][22]["fills"] == []
    assert result["days"][22]["cash"] == cash_after_buy + 5000 * 0.5


def test_exdividend_reference_affects_price_limit():
    frames = warmup(21)
    frames[20]["bars"][S]["close"] = 11.0
    frames[20]["signals"] = [sig("rotation", {S: 0.5})]           # 买单参考前收11
    frames.append(day("2026-01-22", {S: bar(open=11.0, close=10.0, dividend=1.0)}))
    # 前收11 - 今日分红1 = 除息参考价10，涨10%到11 => 开盘11拒买；
    # 若错误地用前收11做参考则上限12.1，会成交。
    fill = simulate(frames, {"rotation": 1.0})["days"][21]["fills"][0]
    assert fill["status"] == "rejected" and "拒买" in fill["reason"]


def test_no_borrow_and_no_short():
    frames = warmup(22)
    frames[20]["signals"] = [sig("rotation", {S: 1.0})]           # 想满仓，成本超现金
    result = simulate(frames, {"rotation": 1.0})
    fill = result["days"][21]["fills"][0]
    assert fill["status"] == "partial" and fill["shares"] == 9900  # 现金约束整手
    assert result["days"][21]["cash"] >= 0

    frames = warmup(22)
    frames[20]["signals"] = [sig("rotation", {S: 0.1})]           # 买1000
    frames[21]["signals"] = [sig("rotation", {})]                 # 清仓
    frames.append(day("2026-01-23", {S: bar()}))
    result = simulate(frames, {"rotation": 1.0})
    assert result["days"][22]["fills"][0]["shares"] == -1000
    assert all(p["shares"] >= 0 for d in result["days"] for p in d["positions"])


# ---------- 合并 / 净额 ----------

def test_combine_same_symbol_adds_in_parts_and_single_order():
    frames = warmup(21)
    frames[20]["signals"] = [sig("rotation", {S: 0.5}), sig("bond", {S: 0.5})]
    result = simulate(frames, {"rotation": 0.7, "trend": 0.0, "bond": 0.3})
    d20 = result["days"][20]
    position = d20["positions"][0]
    assert position["target"] == pytest.approx(0.5)               # 0.7*0.5 + 0.3*0.5
    assert position["parts"] == pytest.approx({"rotation": 0.35, "bond": 0.15})
    assert len(d20["orders"]) == 1
    assert d20["orders"][0]["shares"] == 5000                     # 同代码只出一条净额单


def test_opposing_strategy_demands_net_to_one_order():
    frames = warmup(22)
    frames[20]["signals"] = [sig("rotation", {S: 0.5}), sig("bond", {})]
    frames[21]["signals"] = [sig("rotation", {}), sig("bond", {S: 1.0})]
    result = simulate(frames, {"rotation": 0.7, "trend": 0.0, "bond": 0.3})
    assert result["days"][20]["orders"][0]["shares"] > 0          # 合并0.35 -> 买
    d21 = result["days"][21]
    assert len(d21["orders"]) == 1
    assert d21["orders"][0]["shares"] < 0                         # 需求转为0.30 -> 单条净卖


def test_zero_budget_signal_does_not_rebalance():
    frames = warmup(22)
    frames[20]["signals"] = [sig("trend", {S: 1.0})]              # 零预算策略
    result = simulate(frames, {"rotation": 0.7, "trend": 0.0, "bond": 0.3})
    assert result["days"][20]["orders"] == []
    assert result["days"][20]["state"] == "hold"


# ---------- 缺失与清仓区别 ----------

def test_issues_block_new_plan_but_existing_order_fills():
    frames = warmup(22)
    frames[20]["signals"] = [sig("rotation", {S: 0.5})]           # 昨日买单
    frames[21]["issues"] = ["数据不合格"]
    frames[21]["signals"] = [sig("rotation", {})]                 # 冻结，不应产生卖单
    result = simulate(frames, {"rotation": 1.0})
    d21 = result["days"][21]
    assert d21["state"] == "blocked"
    assert d21["issues"] == ["数据不合格"]
    assert d21["orders"] == []
    assert len(d21["fills"]) == 1 and d21["fills"][0]["status"] == "filled"
    assert d21["positions"][0]["shares"] == 5000                  # 仍持仓，未清仓


def test_empty_target_liquidates_while_no_signal_holds():
    frames = warmup(22)
    frames[20]["signals"] = [sig("rotation", {S: 0.5})]
    frames[21]["signals"] = [sig("rotation", {})]                 # 显式空目标 -> 退现金
    frames.append(day("2026-01-23", {S: bar()}))
    liquidating = simulate(frames, {"rotation": 1.0})
    assert liquidating["days"][21]["orders"][0]["shares"] == -5000
    assert liquidating["days"][22]["fills"][0]["shares"] == -5000
    assert liquidating["days"][22]["positions"] == []

    holding = copy.deepcopy(frames)
    holding[21]["signals"] = []                                   # 无信号 -> 不再平衡
    result = simulate(holding, {"rotation": 1.0})
    assert result["days"][21]["state"] == "hold"
    assert result["days"][21]["orders"] == []
    assert result["days"][22]["positions"][0]["shares"] == 5000


# ---------- 成本 / 回撤 / 无未来数据 ----------

def test_fees_and_total_return_include_cost():
    frames = warmup(22)
    frames[20]["signals"] = [sig("rotation", {S: 0.5})]
    metrics = simulate(frames, {"rotation": 1.0})["metrics"]
    assert metrics["fees"] == 50.0                                # 5000*10*0.001
    assert metrics["fill_count"] == 1
    assert metrics["total_return"] == pytest.approx(-0.0005)


def test_drawdown_does_not_force_liquidation():
    frames = warmup(22)
    frames[20]["signals"] = [sig("rotation", {S: 0.5})]
    frames.append(day("2026-01-23", {S: bar(open=5.0, close=5.0)}))
    result = simulate(frames, {"rotation": 1.0})
    assert result["days"][22]["orders"] == []                     # 无卖出信号
    assert result["days"][22]["positions"][0]["shares"] == 5000
    assert result["days"][22]["drawdown"] > 0.2                   # 只筛查，不强平


def test_no_future_data_in_fill_or_plan():
    frames = warmup(22)
    frames[20]["signals"] = [sig("rotation", {S: 0.5})]           # 索引20收盘计划
    baseline = simulate(frames, {"rotation": 1.0})

    altered = copy.deepcopy(frames)
    altered[21]["bars"][S]["close"] = 999.0                       # 成交日收盘/总量任意改
    altered[21]["bars"][S]["volume"] = 1
    result = simulate(altered, {"rotation": 1.0})
    assert result["days"][21]["fills"] == baseline["days"][21]["fills"]
    assert result["days"][20]["orders"] == baseline["days"][20]["orders"]

    altered2 = copy.deepcopy(frames)
    altered2[21]["bars"][S]["close"] = 1.0                        # 未来收盘价不影响过去计划
    assert simulate(altered2, {"rotation": 1.0})["days"][20]["orders"] == baseline["days"][20]["orders"]


# ---------- 前缀一致 / 确定性 / 非法输入 ----------

def test_prefix_consistency():
    frames = warmup(25)
    frames[20]["signals"] = [sig("rotation", {S: 0.5})]
    frames[22]["signals"] = [sig("rotation", {S: 0.3})]
    full = simulate(frames, {"rotation": 1.0})
    for size in (21, 23, 25):
        assert simulate(frames[:size], {"rotation": 1.0})["days"] == full["days"][:size]


def test_deterministic_and_inputs_untouched():
    frames = warmup(22)
    frames[20]["signals"] = [sig("rotation", {S: 0.5})]
    snapshot = copy.deepcopy(frames)
    budgets = {"rotation": 1.0}
    assert simulate(frames, budgets) == simulate(frames, budgets)
    simulate(frames, budgets)
    assert frames == snapshot
    assert budgets == {"rotation": 1.0}


def test_duplicate_signal_raise():
    frames = warmup(2)
    frames[1]["signals"] = [sig("rotation", {S: 0.5}), sig("rotation", {S: 0.3})]
    with pytest.raises(ValueError):
        simulate(frames, {"rotation": 1.0})


def test_missing_targets_field_raise():
    frames = warmup(2)
    frames[1]["signals"] = [{"strategy": "rotation", "reason": "no targets"}]
    with pytest.raises(ValueError, match="targets"):
        simulate(frames, {"rotation": 1.0})


def test_explicit_empty_targets_is_allowed_liquidation():
    frames = warmup(2)
    frames[1]["signals"] = [{"strategy": "rotation", "targets": {}, "reason": "cash"}]
    simulate(frames, {"rotation": 1.0})  # 不得抛错：{} 是显式清仓


def test_single_strategy_weight_sum_over_one_raise():
    frames = warmup(2)
    frames[1]["signals"] = [sig("rotation", {S: 0.6, "510500.SH": 0.5})]
    with pytest.raises(ValueError, match="权重和"):
        simulate(frames, {"rotation": 1.0})


def test_negative_weight_raise():
    frames = warmup(2)
    frames[1]["signals"] = [sig("rotation", {S: -0.1})]
    with pytest.raises(ValueError):
        simulate(frames, {"rotation": 1.0})


def test_nonfinite_field_raise():
    frames = warmup(2)
    frames[1]["bars"][S]["close"] = float("nan")
    with pytest.raises(ValueError):
        simulate(frames, {"rotation": 1.0})


def test_bad_budgets_raise():
    with pytest.raises(ValueError):
        simulate(warmup(2), {"rotation": 1.5})
    with pytest.raises(ValueError):
        simulate(warmup(2), {"rotation": 0.7, "bond": 0.7})


def test_descending_dates_raise():
    with pytest.raises(ValueError):
        simulate([day("2026-01-02"), day("2026-01-01")], {"rotation": 1.0})


def test_missing_holding_quote_raise_not_liquidate():
    frames = warmup(21)
    frames[20]["signals"] = [sig("rotation", {S: 0.5})]           # 买入后持仓
    frames.append(day("2026-01-22", {S: bar()}))                  # 买入成交，形成持仓
    frames.append({"date": "2026-01-23", "bars": {}, "signals": [], "issues": []})
    with pytest.raises(ValueError, match="缺持仓行情"):
        simulate(frames, {"rotation": 1.0})


def test_target_without_bar_blocks_without_selling_old_holdings():
    frames = warmup(21)
    frames[20]["signals"] = [sig("rotation", {S: 0.5})]           # 买入5000
    frames.append(day("2026-01-22", {S: bar()}))                  # 成交后持仓5000
    frames.append(day("2026-01-23", {S: bar()},
                      [sig("rotation", {"510500.SH": 1.0})]))    # 目标无对应bar
    result = simulate(frames, {"rotation": 1.0})
    d22 = result["days"][22]
    assert d22["state"] == "blocked"
    assert any("510500.SH" in i for i in d22["issues"])           # issues 写明代码
    assert d22["orders"] == []                                    # 不应用本次信号
    assert d22["positions"][0]["shares"] == 5000                  # 旧持仓未被卖掉
    assert d22["positions"][0]["target"] == 0.5                   # 合并权重保持上次


def test_stale_unfilled_target_from_other_strategy_blocks_recompute():
    """策略1旧买单未成交、标的今日缺行情；策略2发起重算仍须阻断且不应用任何信号。"""
    other = "510500.SH"
    budgets = {"rotation": 0.7, "trend": 0.0, "bond": 0.3}
    frames = warmup(21)
    frames[20]["signals"] = [sig("rotation", {S: 0.5})]           # 买单
    frames.append(day("2026-01-22", {other: bar()}))              # 标的缺bar，买单被拒
    frames.append(day("2026-01-23", {other: bar()},
                      [sig("bond", {other: 0.5})]))               # 仅策略2重算
    result = simulate(frames, budgets)
    assert result["days"][21]["fills"][0]["status"] == "rejected"

    d22 = result["days"][22]
    assert d22["state"] == "blocked"
    assert any(S in issue for issue in d22["issues"])             # 旧目标代码写明
    assert d22["orders"] == []                                    # 禁止新增单（含策略2）
    assert d22["fills"] == []
    assert all(p["symbol"] != other for p in d22["positions"])    # 策略2目标未被应用
    assert d22["positions"][0]["target"] == pytest.approx(0.35)   # 有效目标未更新
    assert d22["positions"][0]["parts"] == {"rotation": 0.35}

    # 对照：标的补回行情后，策略2本应产生订单，证明阻断确由缺行情引起。
    control = copy.deepcopy(frames)
    control[21]["bars"][S] = bar()
    control[22]["bars"][S] = bar()
    c22 = simulate(control, budgets)["days"][22]
    assert c22["state"] == "plan"
    assert any(o["symbol"] == other for o in c22["orders"])


def test_zero_budget_target_does_not_block_account():
    frames = warmup(21)
    frames[20]["signals"] = [
        sig("trend", {"999999.SH": 1.0}),                         # 零预算且目标无行情
        sig("rotation", {S: 0.5}),                                # 正预算更新
    ]
    result = simulate(frames, {"rotation": 0.7, "trend": 0.0, "bond": 0.3})
    d20 = result["days"][20]
    assert d20["state"] == "plan"
    assert d20["issues"] == []
    assert len(d20["orders"]) == 1 and d20["orders"][0]["symbol"] == S
    assert all(p["symbol"] != "999999.SH" for p in d20["positions"])


def test_nonfinite_computed_output_not_swallowed():
    from quantradar2.decision_book import _f
    for bad in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValueError, match="非有限"):
            _f(bad)


def test_order_reason_uses_percent_and_etf_unit():
    frames = warmup(21)
    frames[20]["signals"] = [sig("rotation", {S: 0.5})]
    reason = simulate(frames, {"rotation": 1.0})["days"][20]["orders"][0]["reason"]
    assert "50.00%" in reason and "0.00%" in reason
    assert "份" in reason and "股" not in reason
