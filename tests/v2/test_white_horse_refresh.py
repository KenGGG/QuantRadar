"""File-only tests. Neither a data service nor a Feishu account is required."""
from copy import deepcopy
from datetime import date, timedelta

import pytest

from scripts.v2_white_horse_sessions import SYMBOLS, START, OVERLAP, END, observed
from scripts.v2_white_horse_refresh import (HEADERS, change_list, compare_export, coverage_rows,
                                             encode_records, export_records, preview)


def calendar_data():
    day, end = date.fromisoformat(START), date.fromisoformat(END)
    days = []
    while day <= end:
        if day.weekday() < 5:
            days.append(str(day))
        day += timedelta(days=1)
    return {s: [dict(date=d, open=10., low=9., high=11., close=10., amount=1000., volume=100.)
                for d in days] for s in SYMBOLS}, [d for d in days if d <= OVERLAP]


def test_session_window_uses_observed_dates():
    bars, prior = calendar_data()
    result = observed(bars, prior)
    assert len(result) == 41 and result[:21] == prior
    assert result[-2:] == ['2026-12-25', '2026-12-28']


@pytest.mark.parametrize('broken', ['overlap','sh','sz','all','price','zero','nan','inverted'])
def test_calendar_is_never_filled_on_disagreement(broken):
    bars, prior = calendar_data()
    if broken == 'overlap':
        prior.pop()
    if broken == 'sh':
        bars['000001.SH'].pop()
    if broken == 'sz':
        bars['399001.SZ'].pop(25)
    if broken == 'all':
        for d in bars.values():
            d.pop(26)
    if broken == 'price':
        bars['399300.SZ'][3]['close'] += .01
    if broken == 'zero':
        bars['000905.SH'][-1]['volume'] = 0
    if broken == 'nan':
        bars['000905.SH'][-1]['open'] = float('nan')
    if broken == 'inverted':
        bars['000905.SH'][-1]['low'] = 10.1
    with pytest.raises(ValueError):
        observed(bars, prior)


def fill(day, code, n, opening):
    quote = opening*(1.001 if n > 0 else .999)
    amount = quote*abs(n)
    fee = max(5.,amount*.00025)
    tax = amount*.001 if n < 0 else 0.
    return {'时间':day+' 09:31:00','标的':code,'数量':str(n),'价格':str(quote),
            '方向':'买入' if n > 0 else '卖出','commission':fee,'tax':tax,'cost':fee+tax}


def test_csv_display_rounding_is_separate_from_cost_basis():
    code = '600019.XSHG'
    fills = [fill('2021-10-18',code,25500,7.75),fill('2022-05-05',code,-25500,6.45)]
    got = export_records(fills, lambda s,d: 7.75 if d == '2021-10-18' else 6.45)
    assert tuple(got[0]) == HEADERS
    assert got[0]['成交价格'] == '7.7578'
    assert got[0]['盈利（%）'] == "'--"
    assert got[1]['盈利（%）'] == "'-17.06%"
    assert float(got[0]['佣金']) == pytest.approx(49.45565625)
    assert got[1]['合约/证券代码'] == '600019.SH'
    raw = encode_records(got)
    assert raw.startswith(b'"') and raw.count(b'\r\n') == 2 and not raw.endswith(b'\n')


def test_reference_never_overwrites_actual_data():
    fills = [fill('2022-05-05',s,100,5.) for s in ['600000.XSHG','600019.XSHG']]
    actual = export_records(fills, lambda *x: 5.)
    ref = deepcopy(actual[::-1])
    ordered, counts = compare_export(actual,ref)
    assert counts['comparisons'] == 22 and not counts['differences'] and ordered == ref
    ref[0]['交易成本'] = '999'
    ordered, counts = compare_export(actual,ref)
    assert counts['differences'][0]['field'] == '交易成本'
    assert ordered[0]['交易成本'] == '5.0'
    with pytest.raises(ValueError):
        compare_export(actual,ref+ref)


def test_rejects_unverifiable_exit_or_fees():
    trade = fill('2023-01-03','600019.XSHG',-100,10.)
    with pytest.raises(ValueError, match='full-lot'):
        export_records([trade], lambda *x: 10.)
    trade['cost'] = 0.
    with pytest.raises(ValueError, match='fill or fee'):
        export_records([trade], lambda *x: 10.)


def review():
    return dict(date='2026-11-02',asof='2026-10-30',temperature='cold',
                before={'600019.XSHG':200,'601668.XSHG':100},
                after={'600019.XSHG':200,'600028.XSHG':200})


def test_issues_suppress_changes_and_do_not_leak_instruments():
    t, seen = review(),set()
    result = preview(t,t['date'],['三季报覆盖不足'],seen)
    assert result['type'] == 'data_alert'
    msg = result['body']['content']['text']
    assert '三季报覆盖不足' in msg and '600028' not in msg and '601668' not in msg
    assert preview(t,t['date'],['三季报覆盖不足'],seen)['body'] is None
    assert preview(t,'2026-11-03',['三季报覆盖不足'],seen)['body'] is None
    t['after'] = t['before'].copy()
    assert preview(t,t['date'],[],set()) == dict(type='no_change',body=None)
    assert preview(t,t['date'],['数据过期'],set())['type'] == 'data_alert'


def test_local_preview_contains_no_delivery_destination():
    t, seen = review(),set()
    assert change_list(t) == {'601668.SH':-100,'600028.SH':200}
    result = preview(t,t['date'],[],seen)
    assert result['type'] == 'simulation'
    assert set(result['body']) == {'msg_type','content'}
    msg = result['body']['content']['text']
    assert '600019' not in msg and '601668.SH' in msg and '600028.SH' in msg and '历史' in msg
    assert preview(t,t['date'],[],seen)['type']=='duplicate'
    assert preview(None,t['date'],[],seen)['type']=='no_review'


def test_december_file_inventory_is_not_applied_to_november():
    physical = dict(asof='2026-11-30', rows=[{
        'code':'600019.SH','7001':'2026-09-30','7002':'2026-09-30',
        '7003':'2026-06-30','7008':'2026-06-30','missing':['7003','7008']}])
    periods = [['2026-11-02','2026-10-30','600019.SH','20260630'],
               ['2026-12-01','2026-11-30','600019.SH','缺失']]
    first, second = list(coverage_rows(physical, periods))
    assert first[4:8] == [''] * 4
    assert second[4:8] == ['2026-09-30','2026-09-30','2026-06-30','2026-06-30']
    assert second[-1] == '现金流量表、主要指标'
