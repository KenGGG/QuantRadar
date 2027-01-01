"""The execution audit must not change a native request or cause another price read."""
from types import SimpleNamespace
from unittest.mock import Mock

import pandas as pd

from quantradar2 import compat_engine as compat


def test_volume_evidence_is_bounded_signed_and_resets(monkeypatch):
    settings = SimpleNamespace(options={"use_real_price": True})
    monkeypatch.setattr(compat, "get_settings", lambda: settings)
    native = compat.BacktestEngine
    monkeypatch.setattr(native, "load_strategy", lambda self: None)
    monkeypatch.setattr(native, "_calculate_order_amount", lambda self, o, p: o.requested)
    engine = object.__new__(compat.JoinQuantBacktestEngine)
    engine.context = SimpleNamespace(current_dt=pd.Timestamp("2025-05-16 09:31"))
    engine.load_strategy()
    settings.options["order_volume_ratio"] = 0.01
    source = SimpleNamespace(get_price=Mock(return_value=pd.DataFrame({"volume": [30000]})))
    monkeypatch.setattr(compat, "_get_default_provider", lambda: source)
    for requested, expected in ((0, 0), (-400, -300), (300, 300), (100, 100)):
        order = SimpleNamespace(security="510300.XSHG", requested=requested)
        assert engine._calculate_order_amount(order, 4) == expected
    assert source.get_price.call_count == 3
    audit = engine.volume_audit
    assert audit["checks"] == 3 and audit["limited"] == 1
    assert audit["examples"] == [dict(
        decision_time="2025-05-16 09:31:00", symbol="510300.XSHG",
        requested=-400, daily_volume=30000, adjustment="none",
        ratio=0.01, limit=300, after_cap=-300,
    )]
    source.get_price.return_value = pd.DataFrame({"volume": [0]})
    for _ in range(205):
        assert engine._calculate_order_amount(order, 4) == 0
    assert audit["limited"] == 206 and audit["zero_limit"] == 205
    assert len(audit["examples"]) == 200 and audit["omitted"] == 6
    engine.load_strategy()
    assert engine.volume_audit["checks"] == 0 and not engine.volume_audit["examples"]
