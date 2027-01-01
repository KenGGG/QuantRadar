import hashlib
import json
import math
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from quantradar2.decision_market import FILES
from quantradar2.runtime import ROOT, Runtime
from quantradar2.storage import Store
from quantradar2.validation_book import build_router


@pytest.fixture
def harness(tmp_path):
    runtime = Runtime(tmp_path / 'runtime', tmp_path / 'unused.env')
    store = Store(runtime.root / 'metadata.sqlite3')
    app = FastAPI()
    app.include_router(build_router(runtime, tmp_path / 'var', store, None))
    return TestClient(app), runtime, store


def make_run(harness, records=None, positions=None, *, status='SUCCEEDED', register=True, extras=None):
    _, runtime, store = harness
    strategy = store.save_strategy('研究策略', 'pass')
    run = store.create_run(strategy['revision_id'], {'strategy_name': '研究策略', 'start_date': '2025-01-01',
                                                     'extras': extras or {}})
    run_id = run['id']
    folder = runtime.run_dir(run_id)
    folder.mkdir(parents=True)
    entries = []
    for name, content in [('daily_records.csv', records), ('daily_positions.csv', positions)]:
        if content is not None:
            raw = content.encode('utf-8')
            (folder / name).write_bytes(raw)
            entries.append(dict(name=name, bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest()))
    if register:
        store.register_artifacts(run_id, entries)
    if status != 'QUEUED':
        store.transition(run_id, 'RUNNING')
        store.transition(run_id, status)
    return run_id


def daily(data):
    return 'date,total_value\n' + ''.join(f'{day},{nav}\n' for day, nav in data)


def payload(a, b, **kwargs):
    return dict(dict(allocations=[dict(source_id=a, weight=0.5), dict(source_id=b, weight=0.5)],
                     initial_cash=1000, frequency='none', transfer_fee_bps=0), **kwargs)


PATH = '/api/v2/validation/book'
TWO = [('2026-01-02', 100), ('2026-01-05', 110)]


def test_common_observations_bridge_gaps_and_ignore_outside_history(harness):
    client, *_ = harness
    a = make_run(harness, daily([('2025-12-31', 1), ('2026-01-02 15:00:00', 100),
                                ('2026-01-05', 500), ('2026-01-07T15:00:00', 130), ('2026-01-08', 1)]))
    b = make_run(harness, daily([('2026-01-02', 200), ('2026-01-06', 500), ('2026-01-07', 190)]))
    response = client.post(PATH, json=payload(a, b, frequency='daily'))
    assert response.status_code == 200, response.text
    report = response.json()
    assert report['alignment'] == dict(start='2026-01-02', end='2026-01-07', observations=2,
                                       overlap_start='2026-01-02', overlap_end='2026-01-07',
                                       excluded_dates=['2026-01-05', '2026-01-06'], excluded_by_source={a: 1, b: 1})
    assert [row['date'] for row in report['trades']] == ['2026-01-02', '2026-01-07']
    assert [row['equity'] for row in report['days']] == pytest.approx([1000, 1125])
    assert report['correlation']['matrix'] == [[None, None], [None, None]]


def test_no_initial_lookahead_when_appending_unseen_future(harness):
    client, *_ = harness
    dates = ['2025-12-30', '2025-12-31', '2026-01-02', '2026-01-05', '2026-02-02']
    prices = ([100, 110, 90, 96, 110], [100, 97, 112, 110, 90])
    short = [make_run(harness, daily(list(zip(dates, nav))[:3])) for nav in prices]
    long = [make_run(harness, daily(zip(dates, nav))) for nav in prices]
    for frequency, expected in [('monthly', [dates[i] for i in (0, 2, 4)]),
                                ('weekly', [dates[i] for i in (0, 3, 4)])]:
        first = client.post(PATH, json=payload(*short, frequency=frequency, transfer_fee_bps=10)).json()
        extended = client.post(PATH, json=payload(*long, frequency=frequency, transfer_fee_bps=10)).json()
        assert first['days'] == extended['days'][:3]
        assert first['trades'] == [row for row in extended['trades'] if row['date'] <= dates[2]]
        assert [row['date'] for row in extended['trades']] == expected


def test_fee_uses_one_way_transfer_and_post_fee_weights(harness):
    client, *_ = harness
    a = make_run(harness, daily([('2026-01-02', 100), ('2026-01-05', 200)]))
    b = make_run(harness, daily([('2026-01-02', 100), ('2026-01-05', 50)]))
    body = payload(a, b, transfer_fee_bps=100, frequency='daily')
    for item in body['allocations']:
        item['weight'] = 0.4
    result = client.post(PATH, json=body).json()
    assert result['days'][0]['equity'] == pytest.approx(1000 / 1.008)
    assert result['days'][0]['reserve_cash'] == pytest.approx(result['days'][0]['equity'] * 0.2)
    assert [sleeve['before_weight'] for sleeve in result['days'][0]['sleeves']] == [0, 0]
    assert [sleeve['before_weight'] for sleeve in result['days'][1]['sleeves']] == pytest.approx([.8 / 1.2, .2 / 1.2])
    for day, trade in zip(result['days'], result['trades'], strict=True):
        incoming = sum(n for n in trade['transfers'] if n > 0)
        outgoing = -sum(n for n in trade['transfers'] if n < 0)
        assert trade['turnover'] == pytest.approx(max(incoming, outgoing))
        assert trade['fee'] == pytest.approx(max(incoming, outgoing) * .01)
        assert [row['actual_weight'] for row in day['sleeves']] == pytest.approx([.4, .4])
        assert day['reserve_cash'] + sum(row['value'] for row in day['sleeves']) == pytest.approx(day['equity'])
    summary = result['summary']
    assert summary['fees'] == pytest.approx(sum(row['fee'] for row in result['trades']))
    assert sum(summary['return_contributions']) + summary['fee_return_contribution'] == pytest.approx(summary['total_return'])


def test_drawdown_contributions_add_and_correlation_uses_matching_returns(harness):
    client, *_ = harness
    dates = ['2026-01-02', '2026-01-05', '2026-01-06']
    a = make_run(harness, daily(zip(dates, [100, 150, 90])))
    b = make_run(harness, daily(zip(dates, [100, 80, 100])))
    result = client.post(PATH, json=payload(a, b)).json()
    s = result['summary']
    assert (s['peak'], s['trough']) == (dates[1], dates[2])
    assert s['drawdown_contributions'] == pytest.approx([300 / 1150, -100 / 1150])
    assert s['return_contributions'] == pytest.approx([-0.05, 0])
    assert sum(s['drawdown_contributions']) + s['fee_drawdown_contribution'] == pytest.approx(s['max_drawdown'])
    assert result['correlation']['matrix'][0] == pytest.approx([1, -1])


def test_holdings_match_value_and_latest_coverage(harness):
    client, runtime, _ = harness
    records = ('date,total_value,cash,positions_value\n'
               '2026-01-02,100,100,0\n2026-01-05,100,40,60\n2026-01-06,100,40,60\n')
    a = make_run(harness, records, 'date,code,amount,value\n2026-01-05,510300.XSHG,5,60\n')
    b = make_run(harness, records, 'date,code,amount,value\n2026-01-05,510300.SH,10,40\n2026-01-05,510500.SH,10,20\n'
                                  '2026-01-06,510300.SH,10,60\n')
    response = client.post(PATH, json=payload(a, b))
    assert response.status_code == 200, response.text
    result = response.json()
    overlap, = result['holdings_overlap']
    assert overlap == dict(left=a, right=b, observations=2, mean_weight=0.2, latest=None)
    assert result['correlation']['matrix'] == [[None, None], [None, None]]
    assert [row['total_cash'] for row in result['days']] == pytest.approx([1000, 400, 400])
    assert [source['common_position_observations'] for source in result['sources']] == [2, 3]
    (runtime.run_dir(b) / 'daily_positions.csv').write_bytes(b'tampered')
    result = client.post(PATH, json=payload(a, b)).json()
    assert result['holdings_overlap'][0]['mean_weight'] is None
    assert '哈希' in result['sources'][1]['evidence']['positions_note']


def test_catalog_requires_success_and_registered_nav_and_does_not_depend_on_snapshot(harness):
    client, runtime, _ = harness
    good = make_run(harness, daily(TWO))
    bad = make_run(harness, daily(TWO), status='FAILED')
    unlisted = make_run(harness, daily(TWO), register=False)
    catalog = client.get(PATH + '/sources').json()
    assert [item['id'] for item in catalog['runs']] == [good]
    assert not catalog['fixed_etf']['available']
    assert client.post(PATH, json=payload(good, bad)).status_code == 409
    assert client.post(PATH, json=payload(good, unlisted)).status_code == 409
    assert client.post(PATH, json=payload(good, 'e' * 32)).status_code == 404
    assert client.post(PATH, json=payload(good, 'fixed-etf:bond')).status_code == 503
    path = runtime.run_dir(good) / 'daily_records.csv'
    path.write_bytes(path.read_bytes().replace(b'110', b'120'))  # Same byte count, wrong hash.
    assert '哈希' in client.post(PATH, json=payload(good, bad)).json()['detail']


def test_allocation_does_not_reopen_strategy_schedule(harness):
    client, _, store = harness
    a = make_run(harness, daily(TWO), extras={'schedule': ['0' * 70_000]})
    b = make_run(harness, daily(TWO))
    packed, = store.inputs.directory.iterdir()
    packed.unlink()
    assert client.post(PATH, json=payload(a, b)).status_code == 200


@pytest.mark.parametrize('value', ['0', '-1', 'NaN', 'Infinity', ''])
def test_invalid_nav_is_refused(harness, value):
    client, *_ = harness
    good = make_run(harness, daily(TWO))
    bad = make_run(harness, daily([('2026-01-02', value), TWO[1]]))
    response = client.post(PATH, json=payload(good, bad))
    assert response.status_code == 409
    assert '权益须为有限正值' in response.json()['detail']


@pytest.mark.parametrize('data', [
    [('2026-02-30', 100), TWO[1]], [('20260102', 100), TWO[1]],
    [('2026-01-02T15:00:00+08:00', 100), TWO[1]],
    [TWO[0], ('2026-01-02 16:00:00', 100)], list(reversed(TWO)),
])
def test_invalid_duplicate_and_unordered_dates_are_refused(harness, data):
    client, *_ = harness
    good = make_run(harness, daily(TWO))
    bad = make_run(harness, daily(data))
    assert client.post(PATH, json=payload(good, bad)).status_code == 409


def test_invalid_inputs_and_short_overlap(harness):
    client, *_ = harness
    a = make_run(harness, daily(TWO))
    b = make_run(harness, daily([TWO[-1], ('2026-01-06', 110)]))
    assert client.post(PATH, json=payload(a, b)).status_code == 422
    assert client.post(PATH, json=payload(a, a)).status_code == 422
    assert client.post(PATH, json=payload(a, '../../outside.csv')).status_code == 422
    assert client.post(PATH, json=payload(a, b, initial_cash=True)).status_code == 422
    assert client.post(PATH, json=payload(a, b, transfer_fee_bps=-1)).status_code == 422
    assert client.post(PATH, json=payload(a, b, path='outside.csv')).status_code == 422
    body = payload(a, b, initial_cash=math.inf)
    assert client.post(PATH, content=json.dumps(body), headers={'content-type': 'application/json'}).status_code == 422


def test_percent_inputs_tolerate_binary_rounding(harness):
    client, *_ = harness
    a, b = [make_run(harness, daily(TWO)) for _ in range(2)]
    response = client.post(PATH, json=payload(a, b, allocations=[dict(source_id=a, weight=.71 / 100),
                                                                 dict(source_id=b, weight=99.29 / 100)]))
    assert response.status_code == 200, response.text
    assert response.json()['days'][0]['reserve_cash'] == pytest.approx(0)


def test_frozen_three_etf_route_replays_real_inputs_and_capacity_pressure(harness):
    data_root = ROOT / 'var'
    if any(not (data_root / path).is_file() for path, _ in FILES.values()):
        pytest.skip('Pinned BigQMT snapshot is not installed locally')
    _, runtime, store = harness
    app = FastAPI()
    app.include_router(build_router(runtime, data_root, store, None))
    client = TestClient(app)
    catalog = client.get(PATH + '/sources').json()
    assert catalog['fixed_etf']['available'] and not catalog['runs']
    allocations = [dict(source_id=row['id'], weight=1 / 3) for row in catalog['fixed_etf']['choices']]
    results = []
    for cash in (100_000, 100_000_000):
        response = client.post(PATH, json=dict(initial_cash=cash, allocations=allocations,
                                              frequency='monthly', transfer_fee_bps=10))
        assert response.status_code == 200, response.text
        result = response.json()
        assert result['alignment']['observations'] > 20 and not result['alignment']['excluded_dates']
        assert any(pair['mean_weight'] > 0 for pair in result['holdings_overlap'])
        assert result['summary']['fees'] > 0
        for row in result['sources']:
            assert row['evidence']['snapshot']['hash'] == catalog['fixed_etf']['evidence']['hash']
        results.append(result)
    fills = [sum(row['evidence']['reference_fill_counts']['partial'] for row in result['sources']) for result in results]
    assert fills[1] > fills[0]
    assert results[1]['summary']['total_return'] != results[0]['summary']['total_return']


def test_daily_path_cannot_escape_registered_directory(harness, tmp_path, monkeypatch):
    client, runtime, _ = harness
    a, b = [make_run(harness, daily(TWO)) for _ in range(2)]
    path = runtime.run_dir(a) / 'daily_records.csv'
    outside = tmp_path / 'outside.csv'
    outside.write_bytes(path.read_bytes())
    path.unlink()
    try:
        path.symlink_to(outside)
    except OSError:
        # Windows developer mode or administrator rights may be needed to create symlinks.
        resolve = Path.resolve

        def redirect(current, strict=False):
            return resolve(outside if current == path else current, strict=strict)

        monkeypatch.setattr(Path, 'resolve', redirect)
        path.write_bytes(outside.read_bytes())
    response = client.post(PATH, json=payload(a, b))
    assert response.status_code == 409
    assert '登记目录' in response.json()['detail']
