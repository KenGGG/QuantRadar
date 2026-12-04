import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quantradar2 import policy_flow as pf
from quantradar2.report_reproduction import CHINA_REPORT_IDS, catalog, detail, evidence_path, source_path

ROOT = Path(__file__).resolve().parents[2]


def test_five_reports_have_no_implied_strategy_results():
    records = {r['id']: r for r in catalog(ROOT)['items']}
    for identity in CHINA_REPORT_IDS:
        row = records[identity]
        assert row['actual_return'] is None and not row['audit_passed']
        assert '未通过' in row['study']['status_label']
        report = detail(ROOT, identity)
        assert len(report['steps']) >= 4 and len(report['evidence_files']) == 4
        assert evidence_path(ROOT, identity, 0).is_file()
        with pytest.raises(KeyError):
            evidence_path(ROOT, identity, -1)


def test_pdf_source_is_allowlisted_and_hash_checked(tmp_path):
    folder = tmp_path / 'docs/research/china-etf-policy'
    folder.mkdir(parents=True)
    pdf = tmp_path / 'source.pdf'
    pdf.write_bytes(b'%PDF-local-test')
    (folder / 'sources.json').write_text(json.dumps([dict(id='funding-timing',
        source_path=str(pdf), sha256=hashlib.sha256(pdf.read_bytes()).hexdigest())]))
    assert source_path(tmp_path, 'funding-timing') == pdf
    with pytest.raises(KeyError):
        source_path(tmp_path, '../../anything')
    pdf.write_bytes(b'changed')
    with pytest.raises(ValueError, match='changed'):
        source_path(tmp_path, 'funding-timing')


def test_publication_vintages_do_not_leak_future_revisions():
    frame = pd.DataFrame([dict(observation_date='2020-03-31', available_at=a,
        security='A', value=v, revision_id=str(v)) for a, v in
        [('2020-04-30T18:00:00+08:00', 10), ('2020-08-30T18:00:00+08:00', 20)]])
    assert pf.published_asof(frame, '2020-04-30T15:00:00+08:00').empty
    result = pf.published_asof(frame, '2020-05-06T15:00:00+08:00')
    assert list(result.value) == [10]
    with pytest.raises(ValueError, match='timezone'):
        pf.published_asof(frame, '2020-05-06')


def test_flow_uses_shares_not_asset_growth_and_keeps_gaps():
    out = pf.etf_net_flow([100, 100, 110, np.nan, 130], [1, 2, 2, 3, 3])
    assert out.iloc[1] == 0 and out.iloc[2] == 20
    assert out.iloc[[0, 3, 4]].isna().all()
    with pytest.raises(ValueError, match='dates'):
        pf.etf_net_flow(pd.Series([1, 2], index=[1, 2]), pd.Series([1, 2]))


def test_regime_and_signals_are_invariant_to_future_data():
    values = pd.Series(100 + np.arange(900) * .01 + np.sin(np.arange(900) / 13))
    changed = values.copy()
    changed.iloc[800:] *= 100
    for compute in [pf.default_price_signals, lambda x: pf.national_team_timing(x, 100)]:
        pd.testing.assert_frame_equal(compute(values).iloc[:800], compute(changed).iloc[:800])
    percentile = pf.rolling_percentile(pd.Series([1, 2, 3, 2, 0]), 3)
    assert percentile.iloc[:3].isna().all()
    assert percentile.iloc[3] == pytest.approx(2 / 3)


def test_regime_is_median_centered_and_rank_sign_changes():
    x = pd.Series([1, 2, 8, 3, 4, 5, 6.])
    result = pf.national_team_timing(x, 3, slope_window=2)
    assert result.zscore.iloc[2] == pytest.approx((8 - 2) / np.std([1, 2, 8], ddof=1))
    assert result.slope.iloc[3] == pytest.approx(result.zscore.iloc[3] - result.zscore.iloc[2])
    assert pf.national_team_composite([100, 10], [10, 9], [1, 1], True).iloc[0] > .5
    assert pf.national_team_composite([100, 10], [10, 9], [1, 1], False).iloc[1] > .5


def test_account_cannot_earn_signal_day_or_next_close_move():
    metrics, ledger = pf.diagnostic_account([100, 200, 400, 800], [1, 1, 0, 0], cost_bps=10)
    assert ledger.held_weight.tolist() == [0, 0, 1, 1]
    # Independent cash reconstruction: buy fractional units at day1 close;
    # sell day3 close. This reference does not use account vector operations.
    cash, units = 1., 0.
    reference = []
    for i, price in enumerate([100, 200, 400, 800]):
        if i == 1:
            units = cash * .999 / price
            cash = 0.
        if i == 3:
            cash = units * price * .999
            units = 0.
        reference.append(cash + units * price)
    np.testing.assert_allclose(ledger.nav, reference, atol=1e-12)
    assert metrics['execution'].startswith('next-close')


def test_input_preflight_never_promotes_empty_or_schema_only_data(tmp_path):
    from quantradar2.policy_intake import inspect_inputs
    result = inspect_inputs(tmp_path)
    assert not result['optimization_allowed'] and len(result['datasets']) == 9
    assert all(r['status'] == 'missing' for r in result['datasets'])
    (tmp_path / 'index_wind.csv').write_text('observation_date,close\n2020-01-01,1\n')
    result = inspect_inputs(tmp_path)
    row = next(r for r in result['datasets'] if r['dataset'] == 'index_wind')
    assert row['status'] == 'invalid'
    (tmp_path / 'index_wind.csv').write_text(
        'observation_date,available_at,security,close,source,revision_id\n'
        '2020-01-01,2020-01-01T18:00:00+08:00,A,1,fixture,1\n')
    row = next(r for r in inspect_inputs(tmp_path)['datasets'] if r['dataset'] == 'index_wind')
    assert row['status'] == 'schema_checked_unqualified' and not row['qualified']


def test_all_technical_defaults_are_causal_and_keep_original_five():
    close = pd.Series(100 + np.arange(240) / 15 + 15 * np.sin(np.arange(240) / 9))
    frame = pd.DataFrame(dict(close=close, high=close+2, low=close-2))
    options = dict(macd_dea='sma', cci_deviation='absolute')
    signals = pf.default_technical_signals(frame, **options)
    assert len(signals.columns) == 14
    pd.testing.assert_frame_equal(signals[list(pf.default_price_signals(close))],
                                  pf.default_price_signals(close))
    changed = frame.copy()
    changed.iloc[180:] *= 3
    pd.testing.assert_frame_equal(signals.iloc[:180],
        pf.default_technical_signals(changed, **options).iloc[:180])
    assert signals.iloc[100:].notna().all().all()
    assert set(signals.stack().unique()) <= {0., 1.}


def test_technical_momentum_and_ohlc_failure_conventions():
    close = pd.Series(np.arange(1., 121.))
    frame = pd.DataFrame(dict(close=close, high=close+1, low=close-.5))
    signals = pf.default_technical_signals(frame, macd_dea='ema', cci_deviation='absolute')
    # Strictly rising price: rolling RSI=100 and CMO=100; both must be long.
    assert signals.RSI.iloc[-1] == signals.CMO.iloc[-1] == 1
    assert signals.DMA.iloc[-1] == 0  # constant MA difference is not increasing
    frame.loc[25, 'high'] = frame.loc[25, 'close'] - 1
    with pytest.raises(ValueError, match='Inconsistent OHLC'):
        pf.default_technical_signals(frame, macd_dea='ema', cci_deviation='absolute')
    with pytest.raises(ValueError, match='Explicit'):
        pf.default_technical_signals(frame, macd_dea='unspecified', cci_deviation='absolute')


def test_100k_account_cash_units_and_fees_reconstruct_independently():
    result, ledger = pf.capitalized_diagnostic_account([100, 200, 400, 800],
        [1, 1, 0, 0], initial_cash=100000, cost_bps=10)
    np.testing.assert_allclose(ledger.cash_cny, [100000, 0, 0, 399200.4])
    np.testing.assert_allclose(ledger.units, [0, 499.5, 499.5, 0])
    np.testing.assert_allclose(ledger.fee_cny, [0, 100, 0, 399.6])
    np.testing.assert_allclose(ledger.equity_cny,
        ledger.cash_cny + ledger.units * ledger.close, atol=1e-8)
    assert result['initial_cash'] == 100000 and result['final_equity'] == pytest.approx(399200.4)
    assert not result['integer_lots'] and not result['minimum_commission_applied']
    _, scaled = pf.capitalized_diagnostic_account([100, 200, 400, 800],
        [1, 1, 0, 0], initial_cash=200000, cost_bps=10)
    np.testing.assert_allclose(scaled.equity_cny, ledger.equity_cny * 2)
    np.testing.assert_array_equal(scaled.nav, ledger.nav)
    with pytest.raises(ValueError, match='Initial cash'):
        pf.capitalized_diagnostic_account([1, 2], [0, 1], initial_cash=float('nan'))
