"""Fresh GPU spot replay and future-price perturbation for all 14 model assets."""
import os
os.environ.setdefault('HF_HUB_OFFLINE','1')
os.environ.setdefault('CUBLAS_WORKSPACE_CONFIG',':4096:8')
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
sys.path.insert(0,str(ROOT/'var/kronos/upstream'))
import pandas as pd
import numpy as np
from quantradar2.kronos_canonical import PredictionStore,PREDICTED

OUT=ROOT/'var/china-etf-policy/kronos-same-data-v1'


def read(path):return json.loads(path.read_text(encoding='utf-8'))


def main():
    import torch
    from model import Kronos,KronosTokenizer,KronosPredictor
    if not torch.cuda.is_available():raise RuntimeError('GPU replay requires CUDA')
    torch.set_num_threads(8);torch.backends.cuda.matmul.allow_tf32=False
    torch.backends.cudnn.allow_tf32=False;torch.use_deterministic_algorithms(True)
    protocol=read(OUT/'protocol.json');checks=[]
    def compare(a,b):
        assert [r['sample_id'] for r in a]==[r['sample_id'] for r in b]
        assert [r['seed'] for r in a]==[r['seed'] for r in b]
        difference=float(np.max(np.abs(pd.DataFrame(a)[PREDICTED].to_numpy()-pd.DataFrame(b)[PREDICTED].to_numpy())))
        assert difference==0.,difference
        return difference
    for kind in protocol['models']:
        identity=read(OUT/'models'/kind/'identity.json')
        token=ROOT/'var/kronos'/('finetune-v2/tokenizer/best' if kind=='trained' else 'models/Kronos-Tokenizer-base')
        model=ROOT/'var/kronos'/('finetune-v2/predictor/best' if kind=='trained' else 'models/Kronos-base')
        for directory,key in [(model,'model_sha256'),(token,'tokenizer_sha256')]:
            assert hashlib.sha256((directory/'model.safetensors').read_bytes()).hexdigest()==identity['weights'][key]
        predictor=KronosPredictor(Kronos.from_pretrained(str(model),local_files_only=True).eval(),
            KronosTokenizer.from_pretrained(str(token),local_files_only=True).eval(),device='cuda',max_context=512)
        for item in protocol['inputs']:
            symbol=item['symbol'];source=OUT/'models'/kind/symbol
            assert (source/'complete.json').is_file()
            frame=pd.read_csv(OUT/'inputs'/(symbol+'.csv'))
            decisions=pd.read_csv(source/'decisions.csv')
            indices=decisions['index'].iloc[[0,len(decisions)//2,-1]].astype(int).tolist()
            reference=PredictionStore(None,frame,identity['weights'],protocol['experiment_seed'],source,
                identity['runtime'],symbol=symbol)
            fresh=PredictionStore(predictor,frame,identity['weights'],protocol['experiment_seed'],
                OUT/'gpu-replay'/kind/symbol/'fresh',identity['runtime'],symbol=symbol)
            values=[]
            for index in indices:
                values.append(compare(reference.sample(index,protocol['configuration']),
                                      fresh.sample(index,protocol['configuration'])))
            index=indices[1];changed=frame.copy()
            changed.loc[index+1:,['open','high','low','close','volume','amount']]*=7
            future=PredictionStore(predictor,changed,identity['weights'],protocol['experiment_seed'],
                OUT/'gpu-replay'/kind/symbol/'future',identity['runtime'],symbol=symbol)
            error=compare(reference.sample(index,protocol['configuration']),future.sample(index,protocol['configuration']))
            assert reference.neural_calls==0
            checks.append(dict(model=kind,symbol=symbol,indices=indices,
                fresh_prediction_errors=values,future_perturbation_error=error,
                neural_calls=fresh.neural_calls+future.neural_calls))
        del predictor;torch.cuda.empty_cache()
    result=dict(passed=True,model_assets=14,fresh_replay_points=42,future_perturbation_points=14,
        exact_numeric_agreement=True,checks=checks,
        script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    (OUT/'gpu-replay.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k!='checks'}))


if __name__=='__main__':main()
