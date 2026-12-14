from datetime import date, timedelta

import pytest

from quantradar2.hub_replay import replay
from quantradar2.hub_store import BarStore

STOCK = "600000.SH"
ETF = "510300.SH"
FILE = "qmt_file"
ONLINE = "qmt_online"


def bar(day, price=10, volume=200, **extra):
    return {
        "date": day, "open": price, "high": price, "low": price, "close": price,
        "volume": volume, "amount": 200_000, **extra,
    }


@pytest.fixture
def sample(tmp_path):
    store = BarStore(tmp_path / "replay.sqlite")
    dates = [date(2026, 1, 5) + timedelta(days=offset) for offset in range(39)]
    sessions = [day.isoformat() for day in dates if day.weekday() < 5][:26]
    rows = [
        bar(day, price=10 if index < 19 else 10.5 if index < 22 else 9.8)
        for index, day in enumerate(sessions)
    ]
    store.ingest(STOCK, "daily", FILE, rows, fingerprint="a" * 64)
    return store, sessions, rows


def test_replay_pins_old_version_after_correction(sample):
    store, sessions, rows = sample
    original = replay(store, STOCK, FILE, 1, sessions, kind="stock", actions=[])
    store.ingest(STOCK, "daily", FILE, [bar(sessions[19])], fingerprint="b" * 64)
    assert replay(store, STOCK, FILE, 1, sessions, kind="stock", actions=[]) == original
    updated = replay(store, STOCK, FILE, 2, sessions, kind="stock", actions=[])
    assert set(original) == {"symbol", "source", "version", "kind", "metrics", "days", "notes"}
    assert original["version"] == 1 and updated["version"] == 2
    assert original["days"][19]["orders"]
    assert updated["days"][19]["orders"] == []
    assert original["days"][20]["fills"] and updated["days"][20]["fills"] == []


def test_prefix_stability_and_next_session_execution(sample):
    store, sessions, _ = sample
    result = replay(store, STOCK, FILE, 1, sessions, kind="stock", actions=[])
    days = result["days"]
    for size in (1, 19, 20, 21, 24):
        prefix = replay(store, STOCK, FILE, 1, sessions[:size], kind="stock", actions=[])
        assert prefix["days"] == days[:size]
    assert days[0]["equity"] == days[0]["cash"] == 100_000
    assert all(day["orders"] == [] for day in days[:19])
    assert days[19]["signals"][0]["targets"] == {STOCK: 0.5}
    assert days[19]["fills"] == []
    first_fill = days[20]["fills"][0]
    assert first_fill["signal_date"] == sessions[19]
    assert first_fill["shares"] == 200
    assert first_fill["fee"] == 2.1
    assert days[22]["signals"][0]["targets"] == {}
    assert days[23]["fills"][0]["shares"] == -200


def test_online_volume_is_converted_to_lots_and_fill_ignores_same_day_volume(sample):
    store, sessions, rows = sample
    store.ingest(ETF, "daily", FILE, rows, fingerprint="a" * 64)
    online_rows = [dict(row, volume=row["volume"] * 100) for row in rows]
    online_rows[20]["volume"] = 1
    store.ingest(ETF, "daily", ONLINE, online_rows, fingerprint="b" * 64)
    file_result = replay(store, ETF, FILE, 1, sessions[:21], kind="etf", actions=[])
    online_result = replay(store, ETF, ONLINE, 1, sessions[:21], kind="etf", actions=[])
    assert online_result["days"] == file_result["days"]
    assert online_result["metrics"] == file_result["metrics"]
    assert online_result["days"][20]["fills"][0]["shares"] == 200


def test_float_price_at_rounded_stock_limit_is_in_scope(sample):
    store, sessions, _ = sample
    first, second = sessions[:2]
    store.ingest(
        STOCK, "daily", FILE,
        [bar(first, price=10.04999999), bar(second, price=11.06000001)],
        fingerprint="b" * 64,
    )
    result = replay(store, STOCK, FILE, 2, [first, second], kind="stock", actions=[])
    assert [day["date"] for day in result["days"]] == [first, second]


def test_stock_limit_up_blocks_pending_buy_and_one_tick_below_fills(sample):
    store, sessions, _ = sample
    sessions = sessions[:21]
    previous, today = sessions[-2:]
    prices = [bar(day, volume=10_000) for day in sessions[:-2]]
    prices += [bar(previous, price=10.03, volume=10_000), bar(today, price=11.03)]
    store.ingest(STOCK, "daily", FILE, prices, fingerprint="b" * 64)
    locked = replay(store, STOCK, FILE, 2, sessions, kind="stock", actions=[])
    blocked = locked["days"][-1]["fills"][0]
    assert blocked["signal_date"] == previous
    assert blocked["requested"] == locked["days"][-2]["orders"][0]["shares"] == 4_900
    assert blocked["status"] == "rejected" and "拒买" in blocked["reason"]
    assert blocked["price"] == 11.03 and blocked["shares"] == 0

    unlocked = dict(prices[-1], open=11.02, low=11.02)
    store.ingest(STOCK, "daily", FILE, [unlocked], fingerprint="c" * 64)
    fill = replay(store, STOCK, FILE, 3, sessions, kind="stock", actions=[])["days"][-1]["fills"][0]
    assert fill["status"] == "filled" and fill["price"] == 11.02 and fill["shares"] == 4_900


@pytest.mark.parametrize(("opening", "status", "shares"), [
    (8.96, "rejected", 0),
    (8.97, "filled", -4_900),
])
def test_stock_limit_down_blocks_pending_sell_at_rounded_price(sample, opening, status, shares):
    store, sessions, _ = sample
    sessions = sessions[:22]
    signal, buy_day, sell_day = sessions[-3:]
    prices = [bar(day, volume=10_000) for day in sessions[:-3]]
    prices += [
        bar(signal, price=10.03, volume=10_000),
        dict(bar(buy_day, price=10.03, volume=10_000), close=9.95, low=9.95),
        dict(bar(sell_day, price=8.96), open=opening, high=opening),
    ]
    store.ingest(STOCK, "daily", FILE, prices, fingerprint="b" * 64)
    days = replay(store, STOCK, FILE, 2, sessions, kind="stock", actions=[])["days"]
    assert days[-2]["fills"][0]["shares"] == 4_900
    assert days[-2]["orders"][0]["shares"] == -4_900
    sell = days[-1]["fills"][0]
    assert sell["signal_date"] == buy_day and sell["requested"] == -4_900
    assert (sell["price"], sell["status"], sell["shares"]) == (opening, status, shares)


@pytest.mark.parametrize("actions", [None, [{"date": "2026-01-05", "dividend": 0.2}], {}])
def test_rejects_unverified_or_nonempty_actions(sample, actions):
    store, sessions, _ = sample
    with pytest.raises(ValueError, match="corporate actions"):
        replay(store, STOCK, FILE, 1, sessions, kind="stock", actions=actions)


def test_rejects_calendar_missing_a_bar_or_omitting_a_stored_day(sample):
    store, sessions, rows = sample
    store.ingest(STOCK, "daily", ONLINE, rows[:5] + rows[6:], fingerprint="c" * 64)
    with pytest.raises(ValueError, match="sessions exactly"):
        replay(store, STOCK, ONLINE, 1, sessions, kind="stock", actions=[])
    with pytest.raises(ValueError, match="sessions exactly"):
        replay(store, STOCK, FILE, 1, sessions[:5] + sessions[6:], kind="stock", actions=[])


@pytest.mark.parametrize(("changes", "error"), [
    ({"volume": 0}, "volume"),
    ({"suspended": True}, "untradeable"),
    ({"is_st": True}, "ineligible"),
    ({"tradable": False}, "untradeable"),
    ({"dividend": 0.2}, "dividend"),
    ({"high": 12}, "price band"),
])
def test_rejects_untradeable_or_out_of_scope_bars(sample, changes, error):
    store, sessions, rows = sample
    store.ingest(STOCK, "daily", FILE, [dict(rows[5], **changes)], fingerprint="b" * 64)
    with pytest.raises(ValueError, match=error):
        replay(store, STOCK, FILE, 2, sessions, kind="stock", actions=[])


@pytest.mark.parametrize("version", [None, 0, True, 1.0, 2])
def test_rejects_missing_invalid_or_unknown_version(sample, version):
    store, sessions, _ = sample
    with pytest.raises(ValueError, match="version"):
        replay(store, STOCK, FILE, version, sessions, kind="stock", actions=[])


@pytest.mark.parametrize("sessions", [
    [], ["2026-01-06", "2026-01-05"], ["2026-01-05", "2026-01-05"],
    ["2026-02-30"], ["2026-1-5"],
])
def test_rejects_invalid_calendar(sample, sessions):
    store, _, _ = sample
    with pytest.raises(ValueError):
        replay(store, STOCK, FILE, 1, sessions, kind="stock", actions=[])


@pytest.mark.parametrize(("symbol", "source", "kind"), [
    ("920001.BJ", FILE, "stock"), ("300001.SZ", FILE, "stock"),
    (STOCK, "hithink", "stock"), (STOCK, FILE, "index"),
])
def test_rejects_unsupported_symbol_source_or_kind(sample, symbol, source, kind):
    store, sessions, _ = sample
    with pytest.raises(ValueError):
        replay(store, symbol, source, 1, sessions, kind=kind, actions=[])
