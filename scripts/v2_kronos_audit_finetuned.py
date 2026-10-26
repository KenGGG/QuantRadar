"""Independently verify actual trained checkpoints and all persisted accounts."""
import hashlib,json
from pathlib import Path
import v2_kronos_audit as accounts
ROOT=Path(__file__).resolve().parents[1];BASE=ROOT/'var/kronos'


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    trained=BASE/'finetune-v2';output=BASE/'reproduction/finetuned'
    config=json.loads((trained/'config.json').read_text(encoding='utf-8'))
    evidence=json.loads((trained/'evidence.json').read_text(encoding='utf-8'))
    assert not evidence['hardware_smoke']
    assert config['epochs']==10 and config['effective_batch']==30 and config['train_samples_per_epoch']==60000
    assert config['source_sha256']==digest(ROOT/'scripts/v2_kronos_train_full.py')
    assert config['panel_sha256']==digest(BASE/'panel/qualified-v1/manifest.json')
    selections={}
    for name in ['tokenizer','predictor']:
        rows=[r for r in evidence['epochs'] if r['component']==name]
        assert sorted(r['epoch'] for r in rows)==list(range(1,11)) and all(r['steps']==2000 for r in rows)
        choice=json.loads((trained/(name+'-selection.json')).read_text(encoding='utf-8'))
        assert choice['validation_loss']==min(r['validation_loss'] for r in rows)
        assert choice['validation_period']==['2023-01-01','2024-12-31']
        complete=json.loads((trained/(name+'-complete.json')).read_text(encoding='utf-8'))
        assert complete['weights_sha256']==digest(trained/name/'best/model.safetensors')
        selections[name]=choice
    accounts.OUT=output;accounts.main()
    audit=json.loads((output/'independent-audit.json').read_text(encoding='utf-8'))
    audit.update(training_epochs_checked=20,training_samples_per_component=600000,selected_checkpoints=selections,
        full_pipeline_executed=True,exact_published_return_claim=False)
    (output/'independent-audit.json').write_text(json.dumps(audit,indent=2),encoding='utf-8')
    print(json.dumps(audit),flush=True)


if __name__=='__main__':main()
