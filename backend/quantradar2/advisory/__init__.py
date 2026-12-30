"""Local White Horse advisory and execution tracking."""

PORTFOLIO_ID = "white-horse-default"
STRATEGY_ID = "c1ec21ec462248949dad7c4d2025cf4b"
REVISION_ID = "acbedb72742c4b99961ced276c0d6937"
BASELINE_ID = "4913f9ba8d5341c58138439fccd3b7c3"
STRATEGY_NAME = "白马冷热切换"
GROUP = "投资建议"


class Conflict(ValueError):
    """An advisory operation conflicts with the current state."""
