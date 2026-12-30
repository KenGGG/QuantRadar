from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
from struct import pack_into
from sys import float_info

import pytest

from quantradar2 import qmt_files
from quantradar2.hub_history import History, universe_at


def transitions(root: Path, table: int, content: str) -> Path:
    path = root / 'data' / f'SH_XXXXXX_{table}_86400000.csv'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode('gb18030'))
    return path


def timestamp(value: str | None) -> int:
    if value is None:
        return 0
    moment = datetime.fromisoformat(value).replace(tzinfo=qmt_files.CHINA)
    return int(moment.timestamp() * 1000)


def finance(root: Path, symbol: str, table: int, records: list) -> Path:
    code, market = symbol.split('.')
    path = root / 'datadir' / 'Finance' / market / '86400' / f'{code}_{table}.DAT'
    path.parent.mkdir(parents=True, exist_ok=True)
    size, offset, columns = {
        7001: (1264, 0, 156),
        7002: (664, 8, 80),
        7003: (920, 8, 111),
        7004: (56, 0, 4),
        7008: (344, 0, 41),
    }[table]
    raw = bytearray(size * len(records))
    for i, (period, published, values) in enumerate(records):
        header = i * size + offset
        pack_into('<2q', raw, header, timestamp(period), timestamp(published))
        pack_into(f'<{columns}d', raw, header + 16, *[values.get(j, float_info.max) for j in range(columns)])
    path.write_bytes(raw)
    return path


def test_index_and_st_effective_dates_and_cache_refresh(tmp_path):
    idx = transitions(tmp_path, 2012, '000300.SH,600001.SH,20200101,1,\n'
                      '000300.SH,000001.SZ,20200103,1,\n000300.SH,600001.SH,20200103,-1,\n')
    st = transitions(tmp_path, 2011, '600001.SH,600001.SH,20200103,2,\n600001.SH,600001.SH,20200106,0,\n')
    history = History(tmp_path)

    assert history.index_members('000300.SH', '2020-01-02') == ['600001.SH']
    assert history.index_members('000300.SH', '2020-01-03') == ['000001.SZ']
    assert history.st_status('600001.SH', '2020-01-02') == ''
    assert history.st_status('600001.SH', '2020-01-03') == '*ST'
    assert history.st_status('600001.SH', '2020-01-06') == ''
    assert history.st_status('000001.SZ', '2020-01-03') == ''

    for path, old, new in [(idx, b'000001.SZ', b'430017.BJ'), (st, b',2,', b',1,')]:
        stat = path.stat()
        path.write_bytes(path.read_bytes().replace(old, new))
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        assert path.stat().st_size == stat.st_size
    assert history.index_members('000300.SH', '2020-01-03') == ['430017.BJ']
    assert history.st_status('600001.SH', '2020-01-03') == 'ST'
    idx.unlink()
    with pytest.raises(ValueError, match='Cannot read'):
        history.index_members('000300.SH', '2020-01-03')


def test_missing_invalid_and_conflicting_transitions(tmp_path):
    history = History(tmp_path)
    with pytest.raises(ValueError, match='Cannot read'):
        history.st_status('600001.SH', '2024-01-02')
    transitions(tmp_path, 2011, '600001.SH,600001.SH,20200103,2,\n600001.SH,600001.SH,20200103,0,\n')
    with pytest.raises(ValueError, match='conflicting ST'):
        history.st_status('600001.SH', '2024-01-02')
    transitions(tmp_path, 2012, '000300.SH,600001.SH,20200103,1,\n')
    with pytest.raises(ValueError, match='precedes'):
        history.index_members('000300.SH', '2020-01-02')
    with pytest.raises(ValueError, match='No historical transitions'):
        history.index_members('399317.SZ', '2020-01-03')
    with pytest.raises(ValueError, match='symbol'):
        history.index_members('000300.XSHG', '2020-01-03')
    with pytest.raises(ValueError, match='symbol'):
        history.st_status('６00001.SH', '2020-01-03')
    with pytest.raises(ValueError, match='as_of'):
        history.st_status('600001.SH', '20200103')


def test_fundamentals_order_by_visible_period_then_revision(tmp_path):
    symbol = '000001.SZ'
    history = History(tmp_path)
    path = finance(tmp_path, symbol, 7002, [
        ('2023-12-31', '2024-09-10', {0: 101}),  # A late revision to an older report.
        ('2024-06-30', '2024-09-01', {0: 230}),
        ('2024-03-31', '2024-04-20', {0: 120}),
        ('2024-06-30', '2024-08-05T09:00:00', {0: 210}),
        ('2024-09-30', '2024-08-03', {0: 999}),  # A period after its purported announcement.
        ('2025-03-31', '2025-04-15', {0: 999}),
    ])
    with pytest.raises(ValueError, match='No visible'):
        history.fundamentals(symbol, '2024-04-20')
    assert history.fundamentals(symbol, '2024-08-05')['fields']['revenue_inc'] == 120
    assert history.fundamentals(symbol, '2024-08-06')['fields']['revenue_inc'] == 210
    assert history.fundamentals(symbol, '2024-09-01')['fields']['revenue_inc'] == 210
    selected = history.fundamentals(symbol, '2024-09-11')
    assert selected['fields']['revenue_inc'] == 230
    assert selected['report_date'] == '2024-06-30'
    assert selected['announce_date'] == '2024-09-01'
    assert selected['symbol'] == symbol and selected['table'] == 7002
    assert selected['fingerprint'] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert 'historical revision' in selected['warning']
    json.dumps(selected, allow_nan=False)


def test_same_day_financial_conflict_fails_when_visible(tmp_path):
    symbol = '600001.SH'
    records = [
        ('2024-03-31', '2024-04-20', {0: 1}),
        ('2024-06-30', '2024-08-20', {0: 2}),
        ('2024-06-30', '2024-08-20T17:00:00', {0: 3}),
    ]
    finance(tmp_path, symbol, 7002, records)
    history = History(tmp_path)
    assert history.fundamentals(symbol, '2024-08-20')['fields']['revenue_inc'] == 1
    with pytest.raises(ValueError, match='Conflicting QMT financial versions'):
        history.fundamentals(symbol, '2024-08-21')
    finance(tmp_path, symbol, 7002, [records[1], records[1]])
    assert history.fundamentals(symbol, '2024-08-21')['fields']['revenue_inc'] == 2


@pytest.mark.parametrize(('table', 'slots', 'expected'), [
    (7001, {0: 10, 1: float('inf'), 2: float('nan'), 3: 0},
     {'internal_shoule_recv': 10, 'fixed_capital_clearance': None,
      'should_pay_money': None, 'settlement_payment': 0}),
    (7003, {0: 100}, {'cash_received_ori_ins_contract_pre': 100}),
    (7004, {0: 200, 1: float('nan'), 2: 0, 3: float('inf')},
     {'total_share': 200, 'flow_share': None, 'restricted': 0, 'free_float_share': None}),
    (7008, {24: 4, 22: 3, 34: 500, 35: 600, 39: 5, 40: -6},
     {'pre_pay_operate_income__22': 3, 'pre_pay_operate_income__24': 4,
      'inc_net_profit__34': 500, 'adjusted_net_profit__35': 600,
      'inc_net_profit': 5, 'adjusted_net_profit': -6}),
])
def test_financial_table_mapping_with_finite_numbers_and_nulls(tmp_path, table, slots, expected):
    symbol = '430017.BJ'
    published = '2024-06-30' if table == 7004 else '2024-08-20'
    finance(tmp_path, symbol, table, [('2024-06-30', published, slots)])
    history = History(tmp_path)
    with pytest.raises(ValueError, match='No visible'):
        history.fundamentals(symbol, published, table)
    result = history.fundamentals(symbol, '2024-08-21', table)
    assert {field: result['fields'][field] for field in expected} == expected
    json.dumps(result, allow_nan=False)


def test_financial_missing_source_dates_values_and_layout(tmp_path):
    history = History(tmp_path)
    symbol = '600001.SH'
    with pytest.raises(ValueError, match='Cannot read'):
        history.fundamentals(symbol, '2024-08-21')
    with pytest.raises(ValueError, match='Unsupported QMT financial table'):
        history.fundamentals(symbol, '2024-08-21', 7005)

    finance(tmp_path, symbol, 7002, [('2024-06-30', None, {0: 3})])
    with pytest.raises(ValueError, match='invalid QMT announcement date'):
        history.fundamentals(symbol, '2024-08-21')
    finance(tmp_path, symbol, 7008, [('2024-06-30', '2024-06-30', {0: 3})])
    with pytest.raises(ValueError, match='Unverified QMT 7008 announcement date'):
        history.fundamentals(symbol, '2024-08-21', 7008)
    finance(tmp_path, symbol, 7004, [('2024-06-30', '2024-08-20', {})])
    with pytest.raises(ValueError, match='No usable QMT financial fields'):
        history.fundamentals(symbol, '2024-08-21', 7004)
    path = finance(tmp_path, symbol, 7002, [('2024-06-30', '2024-08-20', {0: 3})])
    path.write_bytes(path.read_bytes()[:-1])
    with pytest.raises(ValueError, match='layout'):
        history.fundamentals(symbol, '2024-08-21')


def test_financial_mutation_during_parser_is_rejected(tmp_path, monkeypatch):
    symbol = '600001.SH'
    records = [('2024-06-30', '2024-08-20', {0: 3})]
    finance(tmp_path, symbol, 7002, records)
    read_file = qmt_files.read_file

    def read_then_change(path, operation):
        rows = read_file(path, operation)
        finance(tmp_path, symbol, 7002, [('2024-06-30', '2024-08-20', {0: 4})])
        return rows

    monkeypatch.setattr(qmt_files, 'read_file', read_then_change)
    with pytest.raises(ValueError, match='changed during parse'):
        History(tmp_path).fundamentals(symbol, '2024-08-21')


def test_universe_includes_delisted_security_only_until_delisting_day():
    records = [
        dict(symbol='000001.SZ', kind='stock', listed='1991-04-03', delisted='2024-03-06'),
        dict(symbol='430017.BJ', kind='stock', listed='2024-03-06', delisted=None),
        dict(symbol='510300.SH', kind='etf', listed='2012-05-28', delisted=None),
    ]
    coverage = dict(coverage_start='2024-03-04', coverage_end='2024-03-07', complete=True)
    assert universe_at(records, '2024-03-04', 'stock', **coverage) == ['000001.SZ']
    assert universe_at(records, '2024-03-06', 'stock', **coverage) == ['430017.BJ']
    assert universe_at(records, '2024-03-07', 'etf', **coverage) == ['510300.SH']
    assert universe_at([], '2024-03-07', 'etf', **coverage) == []


def test_universe_rejects_unproven_coverage_and_conflicting_records():
    item = dict(symbol='000001.SZ', kind='stock', listed='2024-01-03', delisted=None)
    coverage = dict(coverage_start='2024-01-01', coverage_end='2024-12-31', complete=True)
    with pytest.raises(ValueError, match='proof'):
        universe_at([item], '2024-03-06', 'stock', **(coverage | {'complete': 1}))
    for day in ('2023-12-31', '2025-01-01'):
        with pytest.raises(ValueError, match='outside'):
            universe_at([item], day, 'stock', **coverage)
    with pytest.raises(ValueError, match='follow listing'):
        universe_at([item | {'delisted': '2024-01-03'}], '2024-03-06', 'stock', **coverage)
    with pytest.raises(ValueError, match='Conflicting'):
        universe_at([item, item | {'kind': 'etf'}], '2024-03-06', 'stock', **coverage)
    with pytest.raises(ValueError, match='incomplete'):
        universe_at([{k: v for k, v in item.items() if k != 'delisted'}], '2024-03-06', 'stock', **coverage)
    with pytest.raises(ValueError, match='listed'):
        universe_at([item | {'listed': '2024-02-30'}], '2024-03-06', 'stock', **coverage)
