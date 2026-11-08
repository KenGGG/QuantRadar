import pytest
from quantradar2.qmt_history import IndexHistory, StHistory


def test_constituent_effective_date_and_future_ipo():
    history = IndexHistory([
        ['399317.SZ', '000001.SZ', '20050203', '1'],
        ['399317.SZ', '000002.SZ', '20200103', '1'],
        ['399317.SZ', '000001.SZ', '20200106', '-1'],
        ['399317.SZ', '000001.SZ', '20200108', '1'],
        ['000300.SH', '000003.SZ', '20050101', '1'],
    ], '399317.SZ')
    assert history.members('2019-12-31') == ['000001.SZ']
    assert history.members('20200103') == ['000001.SZ', '000002.SZ']
    assert history.members('20200106') == ['000002.SZ']
    assert history.members('20200108') == ['000001.SZ', '000002.SZ']
    with pytest.raises(ValueError, match='precedes'):
        history.members('20040101')


def test_st_transitions_end_exclusively_and_do_not_use_future_state():
    history = StHistory([
        ['600599.SH', '600599.SH', '20200506', '2', ''],
        ['600599.SH', '600599.SH', '20210520', '1', ''],
        ['600599.SH', '600599.SH', '20220520', '0', ''],
    ])
    assert not history.is_st('600599.SH', '20200505')
    assert history.status('600599.SH', '20200506') == '*ST'
    assert history.status('600599.SH', '20210520') == 'ST'
    assert not history.is_st('600599.SH', '20220520')
    assert not history.is_st('000001.SZ', '20200506')


def test_incomplete_and_conflicting_sources_fail_closed():
    with pytest.raises(ValueError, match='baseline'):
        IndexHistory([['399317.SZ', '000001.SZ', '20200101', '-1']], '399317.SZ')
    with pytest.raises(ValueError, match='Duplicate'):
        IndexHistory([['399317.SZ', '000001.SZ', '20200101', a] for a in ['1', '-1']], '399317.SZ')
    with pytest.raises(ValueError, match='Duplicate'):
        StHistory([['000001.SZ', '000001.SZ', '20200101', a] for a in ['1', '0']])
    with pytest.raises(ValueError, match='No historical'):
        IndexHistory([], '399317.SZ')


def test_file_provenance_and_invalid_dates(tmp_path):
    path = tmp_path / 'history.csv'
    path.write_text('399317.SZ,000001.SZ,20050203,1,\n', encoding='gb18030')
    history = IndexHistory.from_file(path, '399317.SZ')
    assert history.source['bytes'] == path.stat().st_size
    assert len(history.source['sha256']) == 64
    with pytest.raises(ValueError):
        history.members('20200230')
