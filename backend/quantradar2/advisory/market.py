"""Presentation data for a verified, dated simulation. Never used for order routing."""
from contextlib import suppress
from datetime import date, timedelta
from functools import lru_cache
from threading import Lock

from . import calendar_rules as calendar


_NAME_LOCK = Lock()


@lru_cache(maxsize=8)
def _day_names(runtime, day):
    # Cache successes separately. A missing instrument should not cause another
    # 300 RPC calls the following minute. No quotes enter the name cache.
    return {}


def quote_names(runtime, day, symbols):
    """Only instrument labels come from live QMT. Frozen values stay authoritative."""
    from ..data_service import connect

    if not symbols or not runtime.data_config.is_file():
        return {}
    requested = set(symbols)
    with _NAME_LOCK:
        cache = _day_names(runtime, day)
        missing = sorted(requested - cache.keys())
    names = {}
    if missing:
        client = None
        try:
            client = connect(runtime)
            raw = client._connection.request("admin.health", {}, timeout=5)
            health = raw.get("value", raw)
            if health.get("features") == ["data"] and health.get("backend_type") == "big_qmt":
                for symbol in missing:
                    try:
                        info = client.get_security_info(symbol, date=day)
                        name = info.get("InstrumentName")
                        if info.get("InstrumentID") == symbol[:6] and isinstance(name, str) and name.strip():
                            names[symbol] = " ".join(name.split())[:40]
                    except (KeyError, ValueError, TypeError, AttributeError):
                        continue
        except Exception:
            # An offline name service must not turn a verified plan into an alert.
            pass
        finally:
            if client is not None:
                with suppress(Exception):
                    client._connection.close()
    with _NAME_LOCK:
        for symbol, name in names.items():
            cache.setdefault(symbol, name)
        return {s: cache[s] for s in requested if s in cache}


def temperature(closes, prior):
    low, high = min(closes), max(closes)
    last, mean = closes[-1], sum(closes[-5:]) / 5
    height = (mean - low) / (high - low) if high > low else 0.5
    raw = (last - low) / (high - low) if high > low else 0.5
    rebound = max(closes[-60:]) / low
    if height < 0.20:
        state, reason = "cold", "近 5 日均值位置低于 20%"
    elif height > 0.90:
        state, reason = "hot", "近 5 日均值位置高于 90%"
    elif rebound > 1.20:
        state, reason = "warm", "处于中间区间，近 60 日最高收盘较区间低点反弹超过 20%"
    else:
        state, reason = prior, "处于中间区间，反弹条件未满足，沿用最近一次调仓温度"
    return dict(symbol="000300.SH", name="沪深 300", close=last, previous_close=closes[-2],
                change_pct=100 * (last / closes[-2] - 1), low=low, high=high, mean_5=mean,
                position_pct=height * 100, close_position_pct=raw * 100, rebound_pct=(rebound - 1) * 100,
                regime=state, prior=prior, reason=reason, sessions=len(closes))


def describe(runtime, day, stats, sessions, ranking, held, quotes, missing, audit, pool_size, next_day, provider, *, labels=None):
    from ..dynamic_prepared import qmt

    symbols = {r["symbol"] for r in ranking} | set(held) | set(missing)
    names = dict(quote_names(runtime, day, symbols) if labels is None else labels)
    for symbol in symbols - names.keys():
        with suppress(Exception):
            saved = provider.get_security_info(symbol, day).get("display_name")
            if saved and saved not in {symbol, qmt(symbol)}:
                names[symbol] = " ".join(saved.split())[:40]

    def label(symbol):
        return dict(symbol=qmt(symbol), name=names.get(symbol, qmt(symbol)))

    today = date.fromisoformat(day)
    upcoming = date(today.year + int(today.month == 12), today.month % 12 + 1, 1)
    rebalance_day = calendar.next_session(upcoming - timedelta(days=1), calendar.index_days())
    rows = []
    for rank, values in enumerate(ranking, 1):
        symbol = values["symbol"]
        rows.append(values | label(symbol) | dict(rank=rank, price=quotes[symbol], held=symbol in held))
    ranks = {r["symbol"]: r["rank"] for r in rows}
    holdings = [label(s) | dict(shares=held[s][0], price=quotes[s], rank=ranks.get(qmt(s))) for s in sorted(held)]
    return dict(as_of=day, index=stats | dict(start=sessions[0], end=sessions[-1]),
                pool_count=pool_size, complete_count=pool_size - len(missing),
                missing=[label(s) for s in missing], qualified_count=len(rows), ranking=rows,
                score_formula="单季 ROA" if stats["regime"] == "hot" else "单季 ROA ÷ PB",
                target_count=5, retention_limit=6, holdings=holdings, next_session=next_day,
                next_rebalance=next_day[:7] != day[:7] if next_day else None,
                next_rebalance_date=rebalance_day,
                last_rebalance=dict(date=audit["date"], complete=audit["complete"], pool=audit["pool"]),
                partial=bool(missing) or audit["pool"] != audit["complete"])


def index_line(d):
    stats = d["index"]
    label = {"cold": "冷", "warm": "温", "hot": "热"}[stats["regime"]]
    return (f"沪深 300  {stats['close']:,.2f}  {stats['change_pct']:+.2f}% · {label}市"
            f"\n220 日位置 {stats['position_pct']:.2f}% · 5 日均值 {stats['mean_5']:,.2f}")
