"""Independently verify actual trained checkpoints and all persisted accounts."""
import hashlib,json
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.stats import spearmanr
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
    result=json.loads((output/'result.json').read_text(encoding='utf-8'))
    close=pd.read_csv(output/'bars.csv').set_index('date').close
    metrics_checked=0
    for variant in result['variants']:
        forecasts=pd.read_csv(output/'predictions'/(variant['id']+'.csv'))
        eligible=forecasts[(forecasts.signal_date>='2025-01-01')&(forecasts.target_date<='2025-09-30')]
        for metric in variant['metrics']:
            rows=eligible[eligible.horizon==metric['horizon']]
            truth=rows.target_date.map(close).to_numpy();anchor=rows.signal_date.map(close).to_numpy();prediction=rows.predicted_close.to_numpy()
            pr=prediction/anchor-1;ar=truth/anchor-1
            assert len(rows)==metric['observations']
            expected=dict(price_mae=np.mean(np.abs(prediction-truth)),return_mae=np.mean(np.abs(pr-ar)),
                direction_accuracy=np.mean((pr>0)==(ar>0)),price_spearman=spearmanr(prediction,truth).statistic,
                return_spearman=spearmanr(pr,ar).statistic)
            for key,value in expected.items():
                if metric[key] is None:assert not np.isfinite(value)
                else:assert abs(metric[key]-value)<1e-9,(variant['id'],key)
            metrics_checked+=1
    audit=json.loads((output/'independent-audit.json').read_text(encoding='utf-8'))
    audit.update(training_epochs_checked=20,training_samples_per_component=600000,selected_checkpoints=selections,
        full_pipeline_executed=True,metrics_horizons_checked=metrics_checked,exact_published_return_claim=False)
    (output/'independent-audit.json').write_text(json.dumps(audit,indent=2),encoding='utf-8')
    print(json.dumps(audit),flush=True)


if __name__=='__main__':main()
