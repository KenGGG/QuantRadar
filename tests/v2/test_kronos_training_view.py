import json
from quantradar2.kronos_training_view import extend_result


def test_training_view_keeps_controls_and_does_not_claim_unfinished_run(tmp_path):
    root=tmp_path/'reproduction/finetuned';root.mkdir(parents=True)
    (root/'result.json').write_text(json.dumps(dict(status='finetuned_fixed_complete',variants=[dict(id='finetuned-fixed')],full_pipeline_executed=False)),encoding='utf-8')
    result=extend_result(dict(variants=[dict(id='base')]),tmp_path)
    assert [r['id'] for r in result['variants']]==['finetuned-fixed','base']
    assert not result['full_pipeline_executed']
    assert result['training']['config'] is None


def test_training_view_omits_bulk_stock_series(tmp_path):
    path=tmp_path/'panel/qualified-v1';path.mkdir(parents=True)
    (path/'manifest.json').write_text(json.dumps(dict(series=[dict(symbol='x')],coverage=dict(readable_stocks=1000))),encoding='utf-8')
    result=extend_result({},tmp_path)
    assert 'series' not in result['training']['panel']
    assert result['training']['panel']['coverage']['readable_stocks']==1000
