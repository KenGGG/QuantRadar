import json
from quantradar2.kronos_revision import apply_revision,export_groups,evidence_files,published


def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value),encoding='utf-8')


def test_repair_keeps_old_values_until_audited(tmp_path):
    write(tmp_path/'reproduction-v3/progress.json',dict(stage='inference'))
    write(tmp_path/'reproduction-v3/published-result.json',dict(revision='canonical-v3',full_pipeline_executed=True,audit=dict(passed=False),variants=[]))
    original=dict(variants=[dict(id='base',label='Old',accounts=[])])
    result=apply_revision(original,tmp_path)
    assert result['status']=='repair_in_progress' and result['variants'][0]['id']=='base'
    assert result['variants'][0]['label'].startswith('旧随机协议') and published(tmp_path) is None


def test_audited_revision_archives_instead_of_overwriting_old_variants(tmp_path):
    new=dict(revision='canonical-v3',full_pipeline_executed=True,audit=dict(passed=True),variants=[dict(id='finetuned-rolling',label='Repaired')],
        environment=dict(weights='new'),protocol=dict(revision='v3'),rolling_selection=[dict(month='new')],
        inference_repair=dict(primary_seed=20251011),seed_stability=dict(seeds=[20251011,20251012]))
    write(tmp_path/'reproduction-v3/progress.json',dict(stage='complete'));write(tmp_path/'reproduction-v3/published-result.json',new)
    old_variant=dict(id='base',label='Old',accounts=[dict(total_return=.1)])
    result=apply_revision(dict(variants=[old_variant],environment=dict(parameters=100)),tmp_path)
    assert [v['id'] for v in result['variants']]==['finetuned-rolling','legacy-base']
    assert old_variant['id']=='base' and old_variant['label']=='Old'
    assert result['environment']['parameters']==100 and result['environment']['weights']=='new'
    assert result['inference_repair']['status']=='audited'
    assert export_groups(tmp_path)[2]==(tmp_path/'reproduction','legacy')


def test_cache_and_weights_are_not_exported(tmp_path):
    write(tmp_path/'cache/sensitive.json',dict(rows=[]));write(tmp_path/'result.json',dict(passed=True));write(tmp_path/'accounts/daily.csv',dict(a=1))
    (tmp_path/'model.safetensors').write_bytes(b'large');(tmp_path/'token.env').write_text('private')
    files={p.relative_to(tmp_path).as_posix() for p in evidence_files(tmp_path)}
    assert files=={'result.json','accounts/daily.csv'}
