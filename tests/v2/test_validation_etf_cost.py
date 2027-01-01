from dataclasses import replace
from hashlib import sha256

import pytest

from scripts import v2_etf_evidence as evidence


def source_for(*, open_rate=0.0003, close_rate=0.0003, minimum=5, spread=0.001):
    source = f"""# 固定参数说明：FixedSlippage(0.001), min_commission=5
def initialize(context):
    note = '中文价格'; set_slippage(FixedSlippage({spread!r}))
    set_order_cost(
        OrderCost(open_tax=0, close_tax=0, open_commission={open_rate!r},
                  close_commission={close_rate!r}, min_commission={minimum!r}),
        type='fund',
    )
    context.min_commission = 5

def another_setup():
    set_slippage(FixedSlippage(0.001))
    set_order_cost(OrderCost(open_commission=0.0003, min_commission=5), type='stock')
"""
    return source.replace('\n', '\r\n')


@pytest.mark.parametrize('multiplier', [1, 2, 3])
def test_explicit_costs_change_only_target_fields_and_keep_source_bytes(multiplier):
    original = source_for()
    digest = sha256(original.encode()).hexdigest()
    actual, receipt = evidence.configure_cost(original, evidence.CostScenario(multiplier))
    charges = dict(open_rate=0.0003 * multiplier, close_rate=0.0003 * multiplier,
                   minimum=5 * multiplier, spread=0.001 * multiplier)
    assert actual == source_for(**charges)
    assert sha256(original.encode()).hexdigest() == digest
    assert receipt['multiplier'] == multiplier
    assert receipt['units'] == dict(open_commission='notional_fraction', close_commission='notional_fraction',
                                    min_commission='CNY/order', fixed_slippage='CNY/share')
    observed = {}
    context = type('Context', (), {})()
    namespace = {
        'FixedSlippage': lambda spread: spread,
        'OrderCost': lambda **terms: terms,
        'set_slippage': lambda spread: observed.update(fixed_slippage=spread),
        'set_order_cost': lambda terms, type: observed.update(category=type, **terms),
    }
    exec(actual, namespace)
    namespace['initialize'](context)
    assert observed == dict(category='fund', open_tax=0, close_tax=0, **receipt['effective'])
    assert context.min_commission == 5


@pytest.mark.parametrize(('before', 'after', 'error'), [
    ('FixedSlippage(0.001)', 'PriceRelatedSlippage(0.001)', 'CNY/share'),
    ('FixedSlippage(0.001)', 'FixedSlippage(0.01)', 'fixed_slippage'),
    ('open_commission=0.0003', 'open_commission=0.0004', 'open_commission'),
    ('close_commission=0.0003', 'close_commission=3 / 10000', 'close_commission'),
    ('min_commission=5),\r\n', 'min_commission=6),\r\n', 'min_commission'),
    ('min_commission=5),\r\n', 'min_commission=5, min_commission=5),\r\n', 'OrderCost fields'),
    ('close_tax=0', 'close_tax=0.001', 'tax baseline'),
    ('type=\'fund\'', 'type=\'stock\'', 'fund OrderCost'),
    ('    context.min_commission = 5', '    set_slippage(FixedSlippage(0.001))', 'one direct set_slippage'),
    ("note = '中文价格'; set_slippage", 'if context: set_slippage', 'one direct set_slippage'),
])
def test_cost_contract_rejects_mismatches(before, after, error):
    source = source_for()
    assert before in source
    with pytest.raises(ValueError, match=error):
        evidence.configure_cost(source.replace(before, after), evidence.CostScenario(2))


@pytest.mark.parametrize('scenario', [
    evidence.CostScenario(True), evidence.CostScenario(0), evidence.CostScenario(4), evidence.CostScenario(2.0),
    replace(evidence.CostScenario(2), commission_unit='bps'),
    replace(evidence.CostScenario(2), minimum_unit='CNY/share'),
    replace(evidence.CostScenario(2), slippage_unit='notional_fraction'),
])
def test_unregistered_multipliers_and_unit_conversions_are_refused(scenario):
    with pytest.raises(ValueError, match='multiplier|units'):
        evidence.configure_cost(source_for(), scenario)


def test_submit_has_no_side_effect_on_revision_mismatch(tmp_path, monkeypatch):
    def revision_only(path, payload=None):
        assert path == f'/revisions/{evidence.ORIGINAL}'
        assert payload is None
        return {'source': source_for()}

    monkeypatch.setattr(evidence, 'api', revision_only)
    monkeypatch.setattr(evidence, 'OUT', tmp_path)
    with pytest.raises(ValueError, match=evidence.BASELINE_RUN):
        evidence.submit()
    assert list(tmp_path.iterdir()) == []


def test_submit_preflights_all_cost_scenarios_prior_to_any_submission(tmp_path, monkeypatch):
    class PreflightComplete(Exception):
        pass

    source = source_for()
    digest = sha256(source.encode()).hexdigest()
    monkeypatch.setattr(evidence, 'OUT', tmp_path)
    monkeypatch.setattr(evidence, 'ORIGINAL_SOURCE_SHA256', digest)

    def revision_only(path, payload=None):
        assert path == f'/revisions/{evidence.ORIGINAL}'
        assert payload is None
        return {'source': source}

    def check_manifest(manifest):
        assert manifest['baseline_run_id'] == evidence.BASELINE_RUN
        assert manifest['original_source_sha256'] == digest
        cases = {case['key']: case for case in manifest['cases']}
        assert len(cases) == 25
        assert cases['original_full']['source_sha256'] == digest
        assert cases['followup_original']['cost_scenario']['multiplier'] == 1
        assert cases['hold_512890']['cost_scenario']['multiplier'] == 1
        for multiplier in (2, 3):
            case = cases[f'cost_{multiplier}x']
            assert case['cost_scenario']['multiplier'] == multiplier
            assert case['source_sha256'] != digest
            assert case['cost_scenario']['effective']['min_commission'] == 5 * multiplier
        raise PreflightComplete

    monkeypatch.setattr(evidence, 'api', revision_only)
    monkeypatch.setattr(evidence, 'save', check_manifest)
    with pytest.raises(PreflightComplete):
        evidence.submit()
    assert list(tmp_path.iterdir()) == []
