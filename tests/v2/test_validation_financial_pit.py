from types import SimpleNamespace

import numpy as np
import pytest

from quantradar2 import data_health, dynamic_prepared as dynamic, qmt_files, qmt_quarterly as quarterly
from quantradar2.hub_history import History
from test_data_health import bars
from test_hub_history import finance, transitions
from test_white_horse_quarterly import filings


Q1 = '2024-03-31'
Q2 = '2024-06-30'


def report(table, period, date, **fields):
    return dict(file_type=table, report_date=period, announce_date=date,
                data=dict(kind='report', column_names=list(fields), values=list(fields.values())))


def balance(period, date, equity):
    return report(7001, period, date, tot_shrhldr_eqy_excl_min_int=equity)


def income(period, date, revenue, parent):
    return report(7002, period, date, revenue_inc=revenue,
                  net_profit_incl_min_int_inc=parent + 5, net_profit_excl_min_int_inc=parent)


def cash(period, date, amount):
    return report(7003, period, date, net_cash_flows_oper_act=amount)


def ratios(period, date, parent, adjusted, roe):
    row = report(7008, period, date)
    data = row['data']
    data.update(kind='ratios', column_names=[f'slot{i}' for i in range(41)], values=[None] * 41)
    data['column_names'][16] = 'equity_roe'
    data['values'][16], data['values'][39], data['values'][40] = roe, parent, adjusted
    return row


def series(days, *rows):
    tables = {}
    for row in rows:
        tables.setdefault(row['file_type'], []).append(row)
    values = dynamic.financial_series(tables, days, [10.] * len(days))
    return dict(zip(dynamic.FEATURES, values.T))


def test_pre_1990_capital_tail_keeps_valid_newer_rows_only(tmp_path):
    current = (Q1, '2024-04-12', {0: 2e8})
    old = ('1989-12-28', '1989-12-23', {0: 1e8})
    path = finance(tmp_path, '000004.SZ', 7004, [current, old])
    parsed = qmt_files.read_file(path, 'finance')
    assert len(parsed) == 1
    assert [(d, p) for d, p, *_ in quarterly.checked_rows(7004, path, parsed)] == [('2024-04-12', Q1)]
    for malformed in ([old, current], [current, old, old], [current, (old[0], None, old[2])]):
        finance(tmp_path, '000004.SZ', 7004, malformed)
        with pytest.raises(ValueError):
            list(quarterly.checked_rows(7004, path, parsed))
    path.write_bytes(path.read_bytes()[:-1])
    with pytest.raises(ValueError):
        list(quarterly.checked_rows(7004, path, parsed))


def test_late_capital_notice_cannot_replace_a_newer_effective_date():
    def shares(period, announced, count):
        return dict(file_type=7004, report_date=period, announce_date=announced,
                    data=dict(kind='capital', total_share=count))

    newest = '2024-05-01'
    days = ['2024-05-02', '2024-05-10', '2024-06-01', '2024-06-02', '2024-06-03', '2024-06-04']
    filings = [
        income(Q1, '2024-04-01', 100., 20.), balance(Q1, '2024-04-02', 1e9),
        shares(newest, '2024-05-02', 2e8), shares(Q1, '2024-06-01', 1e8),
        shares(Q1, '2024-06-02', 1.1e8), shares(Q1, '2024-06-02', 1.2e8),
        shares(newest, '2024-06-03', 2.1e8), shares(newest, '2024-06-03', 2.2e8),
        shares(newest, '2024-06-04', 2.3e8),
    ]
    for order in (filings, reversed(filings)):
        result = series(days, *order)
        np.testing.assert_equal(result['valuation.capitalization'], [20000.] * 4 + [np.nan, 23000.])
        np.testing.assert_equal(result['valuation.market_cap'], [20.] * 4 + [np.nan, 23.])
        np.testing.assert_allclose(result['valuation.pb_ratio'], [2.] * 4 + [np.nan, 2.3])


def test_dynamic_prepare_validates_dat_and_keeps_inclusive_close_date(tmp_path, monkeypatch):
    symbol = '600001.SH'
    days = ['2024-07-01', '2024-08-02', '2024-08-05', '2024-08-06', '2024-08-20', '2024-09-02']
    transitions(tmp_path, 2012, f'000300.SH,{symbol},20240101,1\n')
    transitions(tmp_path, 2011, f'{symbol},{symbol},20240101,0\n')
    bars(tmp_path / 'datadir', '600001', days)
    path = finance(tmp_path, symbol, 7002, [
        (Q2, '2024-09-02', {0: 230}),
        (Q2, None, {0: 999}),  # Native reader fills the missing date with period end.
        (Q2, '2024-08-05T17:00:00', {0: 210}),
        (Q1, '2024-08-20', {0: 140}),
        (Q2, '2024-08-05', {0: 210}),
        (Q1, '2024-04-20', {0: 120}),
        ('2024-09-30', '2024-09-01', {0: 888}),
    ])
    assert qmt_files.read_file(path, 'finance')[1]['announce_date'][:10] == Q2
    monkeypatch.setattr(dynamic, 'qmt_roots', lambda: [tmp_path / 'datadir'])
    monkeypatch.setattr(data_health, 'connect', lambda _: SimpleNamespace(
        get_trade_days=lambda *_: days, _connection=SimpleNamespace(close=lambda: None),
    ))

    def actions(_symbols, _root, directory):
        dynamic.dump(directory / 'corporate-actions.json', {'rows': []})
        return {'files': {}}

    monkeypatch.setattr(dynamic, '_events', actions)
    request = dict(execution_model=dynamic.MODEL, start_date=days[0], end_date=days[-1])
    plan = dict(indexes=['000300.XSHG'], securities=[])
    prepared, cache = tmp_path / 'prepared', tmp_path / 'cache'
    receipt = dynamic.prepare(request, plan, prepared, cache, {'fixture': True})
    provider = dynamic.DynamicProvider(prepared, {'fixture': True})
    pos = provider.dataset['features'].index('income.operating_revenue')
    indices = [provider.dataset['financial_calendar'].index(d) for d in days]
    np.testing.assert_equal(provider.financial[0, indices, pos], [120, 120, 210, 210, 210, 230])
    assert set(provider.dataset['source_spec']['financial_code']) == {'qmt_quarterly.py', 'hub_history.py'}
    replay = tmp_path / 'replay'
    assert dynamic.prepare(request, plan, replay, cache, {'fixture': True}) == {
        'cache_hit': True, 'dataset_key': receipt['dataset_key'],
    }
    np.testing.assert_equal(dynamic.DynamicProvider(replay).financial, provider.financial)

    # Data-hub as_of denotes a pre-open day, with a strict prior-date cutoff.
    finance(tmp_path, symbol, 7002, [(Q1, '2024-04-20', {0: 120}), (Q2, '2024-08-05T17:00:00', {0: 210})])
    assert History(tmp_path).fundamentals(symbol, '2024-08-05')['fields']['revenue_inc'] == 120
    assert History(tmp_path).fundamentals(symbol, '2024-08-06')['fields']['revenue_inc'] == 210


def test_generic_auxiliary_tables_wait_for_their_own_inputs_and_do_not_mask_income():
    days = ['2024-08-04', '2024-08-05', '2024-08-07', '2024-08-20', '2024-09-01', '2024-09-05']
    base = [income(Q2, '2024-08-05', 210., 30.), balance(Q2, '2024-08-07', 200.),
            ratios(Q2, Q2, 30., 20., 10.)]
    complete = [*base, cash(Q2, '2024-08-20', 21.), income(Q2, '2024-09-01', 230., 40.),
                ratios(Q2, '2024-09-05', 40., 38., 9.)]
    output = series(days, *reversed(complete))
    np.testing.assert_equal(output['income.operating_revenue'], [np.nan, 210, 210, 210, 230, 230])
    np.testing.assert_equal(output['indicator.adjusted_profit'], [np.nan, np.nan, 20, 20, np.nan, 38])
    np.testing.assert_equal(output['cash_flow.net_operate_cash_flow'], [np.nan] * 3 + [21, 21, 21])
    np.testing.assert_allclose(output['indicator.ocf_to_revenue'], [np.nan] * 3 + [10, 2100 / 230, 2100 / 230])
    truncated = series(days[:3], *base)
    for key, data in truncated.items():
        np.testing.assert_equal(output[key][:3], data)
    future_placeholder = series(days, complete[0], complete[1], ratios(Q2, Q2, 40., 38., 9.), complete[4])
    np.testing.assert_equal(future_placeholder['indicator.adjusted_profit'], [np.nan] * 4 + [38, 38])
    orphan = series(days, ratios(Q2, Q2, 30., 20., 10.), cash(Q2, '2024-08-20', 21.))
    assert np.isnan(orphan['indicator.adjusted_profit']).all()


@pytest.mark.parametrize('reverse', [False, True])
def test_generic_same_day_conflict_is_order_independent_and_later_revision_recovers(reverse):
    days = ['2024-08-06', '2024-08-20', '2024-08-21', '2024-08-22']
    first = income(Q2, '2024-08-05', 210., 30.)
    base = [first, first, balance(Q2, '2024-08-05', 200.), cash(Q2, '2024-08-06', 21.)]
    conflicting = [income(Q2, '2024-08-20', 230., 40.), income(Q2, '2024-08-20T18:00:00', 250., 40.)]
    rows = [*base, *conflicting, income(Q2, '2024-08-22', 240., 40.)]
    result = series(days, *(reversed(rows) if reverse else rows))
    np.testing.assert_equal(result['income.operating_revenue'], [210, np.nan, np.nan, 240])
    np.testing.assert_equal(result['balance.equities_parent_company_owners'], [200] * 4)
    np.testing.assert_equal(result['cash_flow.net_operate_cash_flow'], [21] * 4)
    np.testing.assert_equal(result['indicator.ocf_to_revenue'], [10, np.nan, np.nan, 8.75])


def test_general_roe_fallback_uses_only_the_visible_previous_year_balance():
    days = ['2024-08-06', '2024-08-08', '2024-08-10', '2024-08-11']
    previous_year = '2023-12-31'
    result = series(days, balance(Q2, '2024-08-05', 300.), income(Q2, '2024-08-05', 210., 30.),
                    ratios(Q2, Q2, 30., 20., None), balance(previous_year, '2024-08-08', 100.),
                    balance(previous_year, '2024-08-10', 200.), balance(previous_year, '2024-08-11', 300.))
    np.testing.assert_allclose(result['indicator.inc_return'], [np.nan, 10., 8., 20 / 3])
    np.testing.assert_equal(result['income.operating_revenue'], [210] * 4)


def test_cash_versions_cannot_establish_a_new_period_or_mask_visible_revenue():
    days = ['2024-08-20', '2024-08-21', '2024-10-26', '2024-10-27']
    q3 = '2024-09-30'
    output = series(days, income(Q2, '2024-08-05', 210., 30.), balance(Q2, '2024-08-05', 200.),
                    cash(Q2, '2024-08-20', 21.), cash(Q2, '2024-08-20T18:00:00', 28.),
                    cash(Q2, '2024-08-21', 42.), cash(q3, '2024-10-26', 44.), balance(q3, '2024-10-26', 250.),
                    income(q3, '2024-10-27', 440., 45.))
    np.testing.assert_equal(output['income.operating_revenue'], [210, 210, 210, 440])
    np.testing.assert_equal(output['cash_flow.net_operate_cash_flow'], [np.nan, 42, 42, 44])
    np.testing.assert_equal(output['indicator.ocf_to_revenue'], [np.nan, 20, 20, 10])


def test_white_horse_conflict_and_old_period_correction_are_visible_only_at_cutoff():
    days = ['2024-08-27', '2024-08-28', '2024-09-03', '2024-09-04', '2024-09-05']
    reports = filings()
    first = ('2024-09-03', 7001, Q1, (1200., 500.))
    second = ('2024-09-03', 7001, Q1, (1300., 500.))
    resolved = ('2024-09-04', 7001, Q1, (1400., 600.))
    prior_year = ('2024-09-05', 7002, '2023-06-30', (40., 30.))

    def factors(rows, through=5):
        return quarterly.financial_series(rows, days[:through], [9.] * through, [])

    baseline = factors(reports)
    new = factors([resolved, first, *reports, prior_year, second])
    np.testing.assert_equal(new, factors([second, prior_year, *reversed(reports), first, resolved]))
    np.testing.assert_equal(new[:2], baseline[:2])
    np.testing.assert_equal(new[:2], factors(reports, through=2))
    assert np.isnan(new[2]).all()
    np.testing.assert_allclose(new[3], [1.8, 1.6, 2.5, 300., 10., 80., 20240630, 20240904])
    assert new[4, 3] == 100. and new[4, -1] == 20240905


def test_raw_white_horse_duplicates_and_conflicts_use_all_statement_fields(tmp_path):
    base = (Q2, '2024-08-05T09:00:00', {0: 210, 1: 20})
    equivalent = (Q2, '2024-08-05T17:00:00', base[2])
    conflict = (Q2, '2024-08-05T17:00:00', {0: 999, 1: 20})

    def projected(rows):
        path = finance(tmp_path, '600001.SH', 7002, rows)
        return quarterly.records(7002, path, qmt_files.read_file(path, 'finance'), '2024-01-01')

    single = projected([base])
    duplicate = projected([equivalent, base, base])
    assert len(single) == len(duplicate) == 1 and single[0][:3] == duplicate[0][:3]
    np.testing.assert_equal(single[0][3], duplicate[0][3])
    ambiguous = projected([conflict, base])
    assert len(ambiguous) == 1 and np.isnan(ambiguous[0][3]).all()


def test_raw_ratio_placeholder_is_distinct_from_parser_date_fallback(tmp_path):
    path = finance(tmp_path, '600001.SH', 7008, [
        (Q2, None, {39: 40, 40: 38}),
        (Q2, Q2, {39: 30, 40: 20}),
    ])
    parsed = qmt_files.read_file(path, 'finance')
    assert [row['announce_date'][:10] for row in parsed] == [Q2, Q2]
    checked = [row for _, _, row, _, _ in quarterly.checked_rows(7008, path, parsed)]
    assert checked == [parsed[1]]
    assert quarterly.records(7008, path, parsed, '2024-01-01')[0][3][2:] == (30., 20.)


def test_raw_supplement_with_future_cash_revision_requires_both_visible_anchors(tmp_path):
    raw_rows = {
        7001: [(Q2, '2024-08-05', {106: 200})],
        7002: [(Q2, '2024-08-05', {0: 210, 25: 30, 41: 35})],
        7003: [(Q2, '2024-08-18', {30: 50, 38: 30, 39: 80, 44: 800}),
               (Q2, '2024-08-20', {30: 50, 38: 30, 39: 20, 44: 810}),
               (Q2, '2024-09-01', {30: 80, 38: 40, 39: 40, 44: 900})],
        7008: [(Q2, Q2, {16: 10, 23: 40, 39: 30, 40: 20})],
    }
    tables = {}
    for table, rows in raw_rows.items():
        path = finance(tmp_path, '600001.SH', table, rows)
        parsed = qmt_files.read_file(path, 'finance')
        tables[table] = [row for _, _, row, _, _ in quarterly.checked_rows(table, path, parsed)]
    days = ['2024-08-05', '2024-08-18', '2024-08-20', '2024-09-01']
    result = dynamic.financial_series(tables, days, [10.] * len(days))
    np.testing.assert_equal(result[:, dynamic.FEATURES.index('income.operating_revenue')], [210] * len(days))
    np.testing.assert_equal(result[:, dynamic.FEATURES.index('indicator.adjusted_profit')], [np.nan] * 3 + [20])
    np.testing.assert_equal(result[:, dynamic.FEATURES.index('cash_flow.net_operate_cash_flow')], [np.nan, np.nan, 20, 40])
    np.testing.assert_allclose(result[:, dynamic.FEATURES.index('indicator.ocf_to_revenue')],
                               [np.nan, np.nan, 2000 / 210, 4000 / 210])
