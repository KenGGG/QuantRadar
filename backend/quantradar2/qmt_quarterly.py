"""Point-in-time single-quarter factors for the historical main-board profile.

Only a *previously announced* income statement, balance sheet and cash-flow
statement can release the same-period supplementary QMT 7008 values. Their
own timestamps can be placeholders. No order file or external prices needed.
"""
from __future__ import annotations

from datetime import date, timedelta
from itertools import groupby
from math import isfinite, isnan, nan
from struct import unpack_from

import numpy as np

from .hub_history import _FINANCE_LAYOUTS, _fields, _raw_day

PROFILE = 'main_board_quarterly'
FEATURES = [
    'valuation.pb_mrq', 'indicator.quarterly_roa', 'indicator.quarterly_roe',
    'indicator.quarterly_profit_growth', 'indicator.quarterly_adjusted_profit',
    'cash_flow.quarterly_operating_inflow', 'indicator.report_period',
    'indicator.publication_date',
]
LIMITATIONS = [
    '沪深主板按调仓当日历史成分、历史 ST 和停牌状态筛选。日线开盘价模拟盘中成交，收盘价估值。',
    '财报按三表实际公告日对齐，缺项不补零。7008 使用同报告期附表，QMT 当前文件不能恢复所有历史修订版本。',
    '单季 ROA 和 ROE 用期初期末均值，经营现金流入除以扣非归母净利润。PB 用最近一期每股净资产调整除权、分红与股本变动。',
    '停牌或缺失行情日禁止交易，以前收盘价估值。按前收盘、除权和 ST 状态估算涨跌停，未模拟逐笔流动性。',
]


def _num(value):
    return float(value) if isinstance(value, (int, float)) and isfinite(value) and abs(value) < 1e25 else nan


def _same(a, b):
    return isfinite(a) and isfinite(b) and abs(a - b) <= max(1.0, (abs(a) + abs(b)) * 2e-6)


def operating_cash(values):
    """920-byte DAT, zero-based value slots. Slot 44 is investing inflow."""
    if len(values) != 111:
        raise ValueError('Unsupported QMT 7003 layout')
    inflow, outflow, net = (_num(values[i]) for i in (30, 38, 39))
    if not all(map(isfinite, (inflow, outflow, net))):
        return nan, nan
    if abs(inflow - outflow - net) > max(1.0, 2e-6 * (abs(inflow) + abs(outflow) + abs(net))):
        return nan, nan
    return inflow, net


def checked_rows(table, path, parsed, earliest=None):
    """Read original timestamps, rejecting the parser's missing-date fallback."""
    raw = path.read_bytes()
    stride, offset, kind = _FINANCE_LAYOUTS[table]
    # Older issuers can end with a pre-1990 capital entry. The native reader
    # omits that out-of-range period. Permit only a single complete trailing
    # entry, never a missing record inside the series or a truncated file.
    if table == 7004 and parsed and len(raw) == stride * (len(parsed) + 1):
        tail_period, tail_announcement = unpack_from('<2q', raw, len(parsed) * stride + offset)
        if 0 < tail_period < 631_152_000_000:
            # The omitted period and its announcement can both predate
            # 1990. Never expose either as a usable historical filing.
            if not 0 < tail_announcement < 631_152_000_000:
                _raw_day(tail_announcement, 'announcement')
            raw = raw[:len(parsed) * stride]
    if len(raw) != stride * len(parsed):
        raise ValueError(f'Unexpected QMT {table} record size')
    for i, row in enumerate(parsed):
        start = i * stride
        period0, announced0 = unpack_from('<2q', raw, start + offset)
        try:
            period = _raw_day(period0, 'period').isoformat()
            announced = _raw_day(announced0, 'announcement').isoformat()
        except ValueError:
            continue
        if (row['file_type'] != table or row['report_date'][:10] != period
                or row['announce_date'][:10] != announced
                or row['data'].get('kind', 'capital') != kind):
            raise ValueError(f'Inconsistent QMT {table} report header')
        if table != 7004 and (announced < period or (earliest is not None and period < earliest)):
            continue
        yield max(announced, period), period, row, raw, start


def filing_releases(filings):
    """Fold equivalent day-level copies and mark unresolved versions as missing."""
    def key(filing):
        return filing[:3]

    def equivalent(left, right):
        if isinstance(left, tuple) and isinstance(right, tuple):
            return len(left) == len(right) and all(a == b or (isnan(a) and isnan(b))
                                                   for a, b in zip(left, right))
        return left == right

    for (day, table, period), versions in groupby(sorted(filings, key=key), key=key):
        _, _, _, first = next(versions)
        conflict = any(not equivalent(first, row[3]) for row in versions)
        yield day, table, period, None if conflict else first


def records(table, path, parsed, earliest):
    """Project validated filings to the inputs used by the quarterly profile."""
    result = {}
    signatures = {}
    for announced, period, row, raw, start in checked_rows(table, path, parsed, earliest):
        data = row['data']
        fields = _fields(data, table, raw, start)
        if table == 7001:
            values = (_num(fields.get('tot_assets')), _num(fields.get('tot_shrhldr_eqy_excl_min_int')))
        elif table == 7002:
            values = (_num(fields.get('net_profit_incl_min_int_inc')),
                      _num(fields.get('net_profit_excl_min_int_inc')))
        elif table == 7003:
            values = operating_cash(data['values'])
        elif table == 7008:
            # BPS for common equity, operating cash flow, parent profit, adjusted profit.
            values = tuple(_num(data['values'][j]) for j in (1, 23, 39, 40))
        elif table == 7004:
            values = (_num(fields.get('total_share')),)
            if not values[0] > 0:
                continue
        else:
            raise ValueError(f'Unexpected QMT financial table {table}')
        key = (announced, table, period)
        if key not in signatures:
            signatures[key] = fields
            result[key] = values
        elif signatures[key] != fields:
            result[key] = (nan,) * len(values)
    return [(*key, values) for key, values in result.items()]


def previous_quarter(period):
    return (date.fromisoformat(period).replace(day=1, month=int(period[5:7]) - 2)
            - timedelta(days=1)).isoformat()


def _quarter(visible, table, period, field):
    current = visible[table][period][1][field]
    return current if period.endswith('-03-31') else current - visible[table][previous_quarter(period)][1][field]


def _aligned(visible, period):
    # Ratios are not a primary announcement source. Make sure this is the same
    # statement version to the extent that the archived numbers can verify it.
    bps, cfo, parent, _ = visible[7008][period][1]
    return (_same(cfo, visible[7003][period][1][1])
            and _same(parent, visible[7002][period][1][1]) and isfinite(bps))


def _report(visible):
    # Never silently fall back to an older complete report when a newer
    # primary filing is visible but lacks the required cash-flow data.
    # Some cash statements appear one day *before* both primary statements.
    # Such a row cannot establish a new balance sheet or income period.
    period = max(max(visible[t], default='') for t in (7001, 7002))
    if not period or period[4:] not in {'-03-31', '-06-30', '-09-30', '-12-31'}:
        return None
    prior = previous_quarter(period)
    year_ago = str(int(period[:4]) - 1) + period[4:]
    required = [(t, period) for t in (7001, 7002, 7003, 7008)]
    required.extend(((7001, prior), (7002, year_ago)))
    if not period.endswith('-03-31'):
        required.extend((t, prior) for t in (7002, 7003, 7008))
        required.append((7002, previous_quarter(year_ago)))
    try:
        versions = [visible[t][p] for t, p in required]
        if any(values is None for _, values in versions):
            return None
        if not _aligned(visible, period) or (not period.endswith('-03-31') and not _aligned(visible, prior)):
            return None
        assets, equity = visible[7001][period][1]
        assets0, equity0 = visible[7001][prior][1]
        net = _quarter(visible, 7002, period, 0)
        parent = _quarter(visible, 7002, period, 1)
        old_net = _quarter(visible, 7002, year_ago, 0)
        inflow = _quarter(visible, 7003, period, 0)
        adjusted = _quarter(visible, 7008, period, 3)
        bps = visible[7008][period][1][0]
        publication = max(stamp for stamp, _ in versions)
    except KeyError:
        return None
    if not (assets + assets0 > 0 and equity + equity0 > 0 and old_net != 0 and bps > 0):
        return None
    values = (200 * net / (assets + assets0), 200 * parent / (equity + equity0),
              100 * (net - old_net) / abs(old_net), adjusted, inflow,
              int(period.replace('-', '')), int(publication.replace('-', '')))
    if not all(map(isfinite, values)):
        return None
    return period, bps, values


def book_value(period, bps, day, events, capitals):
    """Ex-date, not future-adjusted. Do not double count transfers in 7004."""
    share_factor = 1.0
    for event in events:
        if period < event['date'] <= day:
            allot = event['allot_num']
            factor = 1 + event['stock_bonus'] + event['stock_gift'] + allot
            if factor <= 0:
                return nan
            bps = (bps - event['interest'] + allot * event['allot_price']) / factor
            share_factor *= factor
    if capitals:
        latest = max(capitals)
        prior = max((d for d in capitals if d <= period), default=None)
        if prior and latest > period:
            # Issue/repurchase proceeds are unknown between filings. Use the
            # last published common book and effective outstanding share count.
            latest_values, prior_values = capitals[latest][1], capitals[prior][1]
            if latest_values is None or prior_values is None:
                return nan
            shares, original_shares = latest_values[0], prior_values[0]
            if not (shares > 0 and original_shares > 0):
                return nan
            ratio = shares / original_shares
            if share_factor == 1 or abs(ratio / share_factor - 1) < .01:
                bps *= share_factor / ratio
    return bps


def financial_series(filings, days, closes, events):
    """Sweep visible versions in publication order. Prices use the same as-of day."""
    out = np.full((len(days), len(FEATURES)), nan)
    releases = list(filing_releases(filings))
    actions = sorted(events, key=lambda r: r['date'])
    visible = {t: {} for t in (7001, 7002, 7003, 7004, 7008)}
    i = j = 0
    report = None
    bps = nan
    for n, day in enumerate(days):
        changed = False
        while i < len(releases) and releases[i][0] <= day:
            announcement, table, period, values = releases[i]
            visible[table][period] = (announcement, values)
            i += 1
            changed = True
        while j < len(actions) and actions[j]['date'] <= day:
            j += 1
            changed = True
        if changed:
            report = _report(visible)
            if report:
                period, raw_bps, values = report
                expire = (date.fromisoformat(period) + timedelta(days=240)).isoformat()
                bps = book_value(period, raw_bps, day, actions[:j], visible[7004])
        if report and day <= expire and bps > 0 and closes[n] > 0:
            out[n, 0] = closes[n] / bps
            out[n, 1:] = values
    return out
