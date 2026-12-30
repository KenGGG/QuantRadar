"""Unadjusted research inputs. Every remote request is explicit and read-only."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, time
import hashlib
import json
import math
import os
from pathlib import Path
import re

from . import qmt_files
from .data_health import CHINA, qmt_roots
from .data_service import connect


SOURCES = ('qmt_file', 'qmt_online', 'hithink')
FIELDS = ('open', 'high', 'low', 'close', 'volume', 'amount')
NOTES = {
    'qmt_file': '本地 DAT 原价。成交量、成交额保留解析器原值，未经核对不可当作股数或元。',
    'qmt_online': '大 QMT 只读服务，未复权。数量与金额保留服务原值，停牌与无记录需另核。',
    'hithink': '同花顺本地 MarketDB 原始日线。数量与成交额沿用原库口径，不自动请求远端。',
}


class Missing(ValueError):
    """Absence of evidence is different from an empty market."""


def symbol_of(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError('请输入六位代码和交易所。')
    value = value.strip().upper()
    if not re.fullmatch(r'[0-9]{6}\.(?:SH|SZ|BJ|XSHG|XSHE|XBJE)', value):
        raise ValueError('证券代码格式应为 600519.SH 或 000001.XSHE。')
    return value.replace('.XSHG', '.SH').replace('.XSHE', '.SZ').replace('.XBJE', '.BJ')


def jq_symbol(value: str) -> str:
    return symbol_of(value).replace('.SH', '.XSHG').replace('.SZ', '.XSHE').replace('.BJ', '.XBJE')


def iso(value) -> str:
    try:
        return date.fromisoformat(str(value)).isoformat()
    except (TypeError, ValueError):
        raise ValueError('日期无效，请用 YYYY-MM-DD。') from None


def period(start, end, frequency='daily', *, limit=3660, closed=True):
    a, b = map(lambda x: date.fromisoformat(iso(x)), (start, end))
    if frequency not in ('daily', 'minute'):
        raise ValueError('仅支持日线或一分钟线。')
    span = (b-a).days+1
    if span < 1 or span > (1 if frequency == 'minute' else limit):
        raise ValueError(f'起止时间错误。日线最多 {limit} 个自然日，分钟线只支持单日。')
    now = datetime.now(CHINA)
    if closed and (b > now.date() or (b == now.date() and now.time() < time(15, 5))):
        raise ValueError('只允许读取已收盘的历史区间，请于北京时间收盘五分钟后更新。')
    return a.isoformat(), b.isoformat()


def digest(payload) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _stamp(raw, frequency):
    if frequency == 'daily':
        return iso(str(raw).split(' ')[0].split('T')[0])
    s = str(raw)
    if re.fullmatch(r'[0-9]{14}', s):
        dt = datetime.strptime(s, '%Y%m%d%H%M%S')
    else:
        dt = datetime.fromisoformat(s)
    if dt.tzinfo:
        dt = dt.astimezone(CHINA)
    return dt.strftime('%Y-%m-%d %H:%M:%S')


def validated(rows, start, end, frequency):
    before = ''
    clean = []
    for row in rows:
        stamp = _stamp(row['time'] if frequency == 'minute' else row['date'], frequency)
        if stamp[:10] != iso(row['date']) or not start <= stamp[:10] <= end or stamp <= before:
            raise ValueError('行情越界、时间重复或逆序，已停止本次读取。')
        before = stamp
        values = {}
        for key in FIELDS:
            v = row.get(key)
            if isinstance(v, bool) or v is None:
                raise ValueError(f'{stamp} 缺少有效的 {key}。')
            values[key] = float(v)
            if not math.isfinite(values[key]) or values[key] < 0:
                raise ValueError(f'{stamp} 的 {key} 非法。')
        o, h, lo, c = (values[k] for k in FIELDS[:4])
        if not 0 < lo <= min(o,c) <= max(o,c) <= h:
            raise ValueError(f'{stamp} 价格关系异常，请核对停牌或源文件。')
        values['date'] = stamp[:10]
        if frequency == 'minute':
            values['time'] = stamp
        clean.append(values)
    if not clean:
        raise Missing('该区间没有可核验的记录。请检查日期、证券代码和本地下载范围。')
    return clean


def verify_calendar(calendar, start, end, roots):
    """Cross-check service dates against the local CSI 300 history, including edges."""
    paths = [root/'SH'/'86400'/'000300.DAT' for root in roots]
    checked = False
    for path in paths:
        if not path.is_file():
            continue
        rows = qmt_files.read_file(path, 'daily')
        dates = [r['date'] for r in rows]
        if not dates or dates[0] > start or dates[-1] < end:
            raise Missing('本地沪深 300 日线未覆盖请求起止日，无法验证日历是否截断。')
        expected = [d for d in dates if start <= d <= end]
        if expected != calendar or not expected:
            raise Missing('只读服务日历与本地沪深 300 交易日期不一致，未保存快照。')
        checked = True
    if not checked:
        raise Missing('请补齐本地沪深 300 指数日线以独立核对交易日历。')
    return dict(benchmark='000300.SH', calendar_sha256=digest(calendar))


def local_bars(symbol, start, end, frequency, roots):
    code, market = symbol_of(symbol).split('.')
    file = Path(market) / ('60' if frequency == 'minute' else '86400') / (code+'.DAT')
    candidates = []
    for root in roots:
        path = root / file
        if not path.is_file():
            continue
        before = path.stat()
        rows = qmt_files.read_file(path, frequency)
        selected = [r for r in rows if start <= r['date'] <= end]
        if not selected:
            continue
        after = path.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise ValueError('读取期间文件发生变动，请重试。')
        candidates.append(validated(selected, start, end, frequency))
    if not candidates:
        raise Missing('指定区间没有本地行情。请在大 QMT 补齐下载，或显式切换至只读服务。')
    # Do not silently splice two local roots with different data or coverage.
    if any(part != candidates[0] for part in candidates[1:]):
        raise ValueError('大 QMT 两个本地目录中的记录或覆盖范围不一致，需先核验。')
    return candidates[0]


@contextmanager
def provider(runtime):
    try:
        client = connect(runtime)
    except Exception:
        raise Missing('无法连接本机大 QMT 只读服务。请确认服务及本地配置。') from None
    try:
        yield client
    except Missing:
        raise
    except Exception:
        raise Missing('本机只读服务未给出有效回执，未改用其他来源。') from None
    finally:
        client._connection.close()


def online_bars(client, symbol, start, end, frequency):
    if symbol_of(symbol).endswith('.BJ'):
        raise Missing('当前只读服务仅验证沪深证券，北交所请查本地数据。')
    try:
        df = client.get_price(jq_symbol(symbol), start_date=start,
                              end_date=end+(' 15:00:00' if frequency == 'minute' else ''),
                              frequency=frequency, fields=[*FIELDS[:5], 'money'], fq='none', skip_paused=True)
        rows = []
        for stamp, row in df.iterrows():
            when = _stamp(stamp, frequency)
            rows.append(dict(date=when[:10], time=when, amount=row['money'],
                             **{k: row[k] for k in FIELDS[:5]}))
    except Exception:
        raise Missing('只读服务未能返回可解析的行情，请检查标的和权限。') from None
    return validated(rows, start, end, frequency)


def fetch(runtime, symbol, frequency, source, start, end, *, roots=None):
    symbol = symbol_of(symbol)
    start, end = period(start, end, frequency)
    if source == 'qmt_file':
        return local_bars(symbol, start, end, frequency, roots if roots is not None else qmt_roots())
    if source == 'qmt_online':
        with provider(runtime) as client:
            return online_bars(client, symbol, start, end, frequency)
    raise Missing('同花顺只读取另行导入的本地授权副本。此页不会联网消耗额度。')


def compare(offline, online):
    """Price parity at native precision. Unit hypotheses are diagnostics only."""
    left, right = ({r['date']:r for r in side} for side in (offline, online))
    differences, issues = [], []
    matched = 0
    ratios = {'volume': [], 'amount': []}
    for d in sorted(left.keys() | right.keys()):
        a, b = left.get(d), right.get(d)
        if not a or not b:
            differences.append(dict(date=d, field='缺少交易日', offline=a and a['close'], online=b and b['close']))
            continue
        same = True
        for k in FIELDS[:4]:
            if not math.isclose(a[k], b[k], abs_tol=1e-7, rel_tol=0):
                differences.append(dict(date=d, field=k, offline=a[k], online=b[k]))
                same = False
        matched += int(same)
        for k in ratios:
            if a[k] > 0 and b[k] > 0:
                ratios[k].append(b[k]/a[k])
            elif a[k] != b[k]:
                differences.append(dict(date=d, field=k, offline=a[k], online=b[k]))
    if differences:
        issues.append('日期、原始价格或零成交记录存在差异。请核对来源及精度，禁止自动替代。')
    notes = ['匹配数仅统计同一交易日的四价一致。数量与金额倍率仅供诊断，不自动换算。']
    for key,label in [('volume','成交量'), ('amount','成交额')]:
        v = ratios[key]
        if v:
            notes.append(f'{label}在线值 / 离线值为 {min(v):.7g} 至 {max(v):.7g}，共 {len(v)} 天。')
            if not any(all(math.isclose(x, scale, rel_tol=1e-5) for x in v) for scale in (1, 100)):
                issues.append(label+'倍率不稳定或未识别，暂不支持统一口径。')
        else:
            issues.append(label+'没有可比较的非零样本。')
    return dict(matched=matched, issues=issues, differences=differences, notes=notes)


def inventory(roots=None):
    roots = qmt_roots() if roots is None else roots
    result = []
    for m in ('SH','SZ','BJ'):
        for freq, folder in [('daily',Path(m)/'86400'), ('minute',Path(m)/'60'),
                             ('finance',Path('Finance')/m/'86400')]:
            pattern = r'[0-9]{6}_700[1-8]\.dat' if freq == 'finance' else r'[0-9]{6}\.dat'
            count = 0
            for root in roots:
                if (root/folder).is_dir():
                    with os.scandir(root/folder) as files:
                        count += sum(1 for p in files if re.fullmatch(pattern,p.name,re.I) and p.is_file())
            result.append(dict(market=m,frequency=freq,files=count))
    return result
