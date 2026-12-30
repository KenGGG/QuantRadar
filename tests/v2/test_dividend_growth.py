"""Self-contained screen and budget regressions. No local data, network or broker."""

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pandas as pd
import pytest

_spec = spec_from_file_location(
    "dividend_growth_rules",
    Path(__file__).resolve().parents[2] / "scripts" / "dividend_growth" / "rules.py",
)
rules = module_from_spec(_spec)
_spec.loader.exec_module(rules)


def panel():
    return pd.DataFrame(
        [
            {
                "code": f"{i:06d}.XSHE",
                "dy": 101 - i,
                "pe": 10.0,
                "q_roe": 4.0,
                "q_revenue": 7.0,
                "q_growth": 20.0,
                "q_parent": 15.0,
                "peg": 0.5,
            }
            for i in range(1, 101)
        ]
    )


def top(df, case="base"):
    return rules.select_stocks(df, case).code.head(10).tolist()


@pytest.mark.parametrize(
    "column,value",
    [
        ("pe", 0),
        ("pe", 25),
        ("q_roe", 3.0),
        ("q_revenue", 5.0),
        ("q_growth", 11.0),
        ("q_growth", 125.0),
        ("q_revenue", float("nan")),
        ("q_growth", float("nan")),
        ("dy", 0),
    ],
)
def test_strict_boundaries_and_undefined_values(column, value):
    frame = panel()
    frame.loc[0, column] = value
    assert frame.code[0] not in top(frame)


def test_yield_cut_precedes_growth_gates_and_uses_payers():
    frame = panel()
    frame.loc[80:, "dy"] = 0.0
    frame.loc[0, "q_revenue"] = 0.0
    assert top(frame) == frame.code.iloc[1:8].tolist()
    assert top(frame, "whole_pool") == frame.code.iloc[1:10].tolist()
    assert top(frame, "yield15") == frame.code.iloc[1:11].tolist()


def test_peg_is_recomputed_from_growth_in_percentage_points():
    frame = panel()
    frame.loc[0, ["pe", "q_growth", "peg"]] = [10.0, 150.0, 0.5]
    frame.loc[1, ["pe", "q_growth", "peg"]] = [24.0, 12.0, 0.5]
    assert top(frame) == frame.code.iloc[2:10].tolist()
    assert frame.code[0] in top(frame, "no_peg_floor")
    assert frame.code[1] in top(frame, "no_peg_ceiling")
    assert frame.code[1] not in top(frame, "no_peg_floor")


def test_adding_parent_gate_preserves_other_gates_and_denominator():
    frame = panel()
    frame.loc[0, ["q_growth", "q_parent"]] = [11.5402, 10.4089]
    frame.loc[1, ["q_growth", "q_parent"]] = [20.0, 180.0]
    frame.loc[2, ["q_growth", "q_parent"]] = [9.0, 20.0]
    assert top(frame)[:2] == frame.code.iloc[:2].tolist()
    assert top(frame, "parent_dual")[0] == frame.code[1]
    assert frame.code[1] not in top(frame, "peg_parent")
    assert frame.code[2] not in top(frame, "parent_dual")
    assert top(frame, "dual_wide") == [frame.code[1], *frame.code.iloc[3:12]]


def test_order_is_deterministic_and_skip_nan_parent():
    frame = panel()
    frame.loc[:2, "dy"] = 100.0
    frame.loc[0, "q_parent"] = float("nan")
    assert top(frame) == top(frame.sample(frac=1.0, random_state=14))
    assert frame.code[0] not in top(frame, "parent_dual")


def test_revenue_sorts_only_after_eligibility():
    frame = panel()
    frame.loc[[4, 35], "q_revenue"] = [100.0, 200.0]
    assert top(frame, "rev_rank")[0] == frame.code[4]
    assert frame.code[35] not in top(frame, "rev_rank")


@pytest.mark.parametrize(
    "price,cash", [(10, 1005), (10, 1007), (6.78, 50000), (56.15, 158000), (10000, 300)]
)
def test_lots_include_impact_and_minimum_commission(price, cash):
    def spend(shares):
        value = shares * price * 1.001
        return value + max(5.0, value * 0.00025) if shares else 0.0

    amount = rules.order_lot(price, cash)
    assert amount >= 0 and amount % 100 == 0
    assert spend(amount) <= cash < spend(amount + 100)


def test_policy_and_first_midmonth_entry():
    assert rules.should_rotate("2021-10-15", "2021-10-14", "2021-10-15", "base")
    assert not rules.should_rotate("2021-10-18", "2021-10-15", "2021-10-15", "base")
    assert rules.should_rotate("2021-11-01", "2021-10-29", "2021-10-15", "base")
    assert not rules.should_rotate("2021-11-01", "2021-10-29", "2021-10-15", "quarter")
    assert rules.policy("base") == (10, 10, 0.98)
    assert rules.policy("strict_exit") == (10, 10, 1.0)
    assert rules.policy("buffer15") == (10, 15, 0.98)
    assert rules.policy("no_exit") == (10, 10, 0.0)
