"""SSE session eligibility in Beijing time."""

from datetime import datetime, time, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .. import qmt_files
from ..data_health import qmt_roots

try:
    CHINA = ZoneInfo("Asia/Shanghai")
except ZoneInfoNotFoundError:  # Windows without the tzdata package
    CHINA = timezone(timedelta(hours=8), "Asia/Shanghai")

# https://www.sse.com.cn/disclosure/dealinstruc/closed/c/c_20251222_10802510.shtml
# https://www.sse.com.cn/disclosure/dealinstruc/closed/c/c_20261224_10842072.shtml
CLOSED = {
    2026: [(101, 103), (215, 223), (404, 406), (501, 505), (619, 621), (925, 927), (1001, 1007)],
    2027: [(101, 103), (205, 213), (403, 405), (501, 505), (609, 609), (915, 915), (1001, 1007)],
}
CLOSE = time(15)
BLOCKED = "非交易日或尚未收盘（15:00 前），不允许推送飞书通知"
RULE = "仅在 A 股正常交易日收盘后（15:00 后）执行核验与飞书推送；周末及休市日不推送。"


def local_time(value=None):
    if value is None:
        return datetime.now(CHINA)
    return value.replace(tzinfo=CHINA) if value.tzinfo is None else value.astimezone(CHINA)


def daily_path(symbol):
    code, exchange = symbol.split(".")
    for root in qmt_roots():
        path = root / exchange / "86400" / f"{code}.DAT"
        if path.is_file():
            return path
    return None


@lru_cache(maxsize=4)
def _index_days(path, size, mtime):
    return frozenset(row["date"] for row in qmt_files.read_file(path))


def index_days():
    try:
        path = daily_path("000001.SH")
        if path:
            stat = path.stat()
            return _index_days(path, stat.st_size, stat.st_mtime_ns)
    except (OSError, ValueError, KeyError):
        pass
    return frozenset()


def is_session(day, observed=frozenset()):
    if day.weekday() >= 5 or day.year not in CLOSED:
        return False
    key = day.month * 100 + day.day
    if any(start <= key <= end for start, end in CLOSED[day.year]):
        return False
    stamp = day.isoformat()
    # Missing rows within the local index's coverage are additional closures.
    return not observed or stamp in observed or not min(observed) <= stamp <= max(observed)


def next_session(day, observed=frozenset()):
    for offset in range(1, 32):
        candidate = day + timedelta(days=offset)
        if is_session(candidate, observed):
            return candidate.isoformat()
    return None


def market_status(now: datetime | None = None):
    now = local_time(now)
    today = now.date()
    observed = index_days()
    trading = is_session(today, observed)
    closed = now.time() >= CLOSE
    if today.year not in CLOSED:
        reason = "交易所休市日历尚未更新"
    elif not trading:
        reason = "非交易日，跳过"
    elif not closed:
        reason = "尚未收盘，15:00 后可推送"
    else:
        reason = "当前为正常交易日盘后，可生成并推送投资建议"
    return dict(now=now.isoformat(), today=today.isoformat(), is_trading_day=trading,
                is_after_close=closed, can_push_now=trading and closed,
                next_trading_day=next_session(today, observed), reason=reason, rule_description=RULE)
