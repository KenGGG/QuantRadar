"""Comparison families. Percentages use whole numbers, expenses use fractions."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Rule:
    key: str
    name: str
    family: str
    loss: int = 0
    trail: int = 0
    streak: int = 0
    run_loss: int = 0
    vol_stop: int = 0
    half: bool = False
    variant: str = "base"
    equal: int = 0
    cap: int = 0
    account: int = 0
    vol_target: int = 0
    trend: int = 0

    @property
    def reference(self):
        return "eq100" if self.key != "eq100" and self.reweight else "hold"

    @property
    def reweight(self):
        return bool(self.equal or self.account or self.vol_target or self.trend)

    @property
    def individual(self):
        return bool(self.loss or self.trail or self.streak or self.vol_stop or self.run_loss)


@dataclass(frozen=True)
class Execution:
    names: int = 5
    frequency: str = "M"
    skip_lots: tuple = ()
    cost: float = 1.0
    lag: int = 0
    shift: int = 0
    stop_lag: int = 0
    extra_sell_slip: float = 0.0
    cooldown: int = 0
    count_entry: bool = False
    cash_on_exit: bool = True
    reserve: bool = False
    confirm: int = 1
    actual_tax: bool = False
    dividend_tax: float = 0.0
    # 0 means no participation constraint. Volume based on prior sessions only.
    adv_cap: float = 0.0


HOLD = Rule("hold", "不止损", "基准")
RULES = [HOLD]
RULES.extend(
    Rule(f"loss{x}", f"持仓亏损 {x}%", "成本止损", loss=x) for x in (3, 5, 7, 8, 10, 12, 15, 18, 20)
)
RULES.extend(Rule(f"trail{x}", f"高点回落 {x}%", "移动止损", trail=x) for x in (5, 8, 10, 12, 15, 20, 25))
RULES.extend(Rule(f"down{x}", f"连跌 {x} 天", "连续下跌", streak=x) for x in (2, 3, 4, 5, 6, 7, 8))
RULES.extend(
    Rule(f"both{x}_{y}", f"连跌 {x} 天且亏 {y}%", "连跌加亏损", streak=x, loss=y)
    for x in (3, 5)
    for y in (5, 8)
)
RULES.extend(Rule(f"volstop{x}", f"亏损达入场波动 {x} 倍", "波动止损", vol_stop=x) for x in (3, 4, 5))
RULES.extend(
    Rule(f"half{x}", f"亏 {x}% 减半一次", "个股减半", loss=x, half=True) for x in (5, 8, 10, 12, 15)
)
RULES.extend(Rule(f"eq{x}", f"月调等权 {x}%", "固定仓位", equal=x) for x in (100, 90, 80, 70, 60))
RULES.extend(Rule(f"cap{x}", f"月初单股上限 {x}%", "个股上限", cap=x) for x in (20, 25, 30))
RULES.extend(Rule(f"dd{x}", f"账户回撤 {x}% 降半仓", "组合回撤", account=x) for x in (8, 10, 12, 15))
RULES.extend(Rule(f"target{x}", f"目标波动 {x}%", "波动控仓", vol_target=x) for x in (12, 15, 18, 20))
RULES.extend(Rule(f"ma{x}", f"指数低于 {x} 日线半仓", "趋势控仓", trend=x) for x in (120, 200))
RULES.extend(Rule(f"sector{x}", f"每行业最多入围 {x} 只", "选股约束", variant=f"sector{x}") for x in (1, 2))
RULES.append(Rule("cashflow", "增加近四季经营净现金流为正", "选股约束", variant="cfo_pos"))
INDEX = {r.key: r for r in RULES}
if len(INDEX) != len(RULES):
    raise AssertionError("Policy keys must be unique")
