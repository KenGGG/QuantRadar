"""Offline same-data Kronos comparison. No training, orders or parameter search."""
import os
os.environ.setdefault('HF_HUB_OFFLINE', '1')
os.environ.setdefault('CUBLAS_WORKSPACE_CONFIG', ':4096:8')
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'backend'))
sys.path.insert(0, str(ROOT/'scripts'))
import pandas as pd
import numpy as np
from quantradar2.kronos_comparison import CONFIG, SEED, common_accounts, signals_from_sampler
from quantradar2.kronos_canonical import PredictionStore, POLICY, write_json, PREDICTED
from quantradar2.kronos_research import validate_bars
from v2_china_policy_reproduce import audit_account

SOURCE = ROOT/'var/china-etf-policy/capital-100k-v1/inputs'
OUT = ROOT/'var/china-etf-policy/kronos-same-data-v1'
SYMBOLS = ['000300.SH','000016.SH','000905.SH','399006.SZ','399001.SZ','000688.SH','000852.SH']
TRACKED = [Path(__file__).resolve(),ROOT/'backend/quantradar2/kronos_comparison.py',
    ROOT/'backend/quantradar2/kronos_canonical.py',ROOT/'backend/quantradar2/policy_flow.py',
    ROOT/'scripts/v2_china_policy_reproduce.py']


def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(path.read_text(encoding='utf-8'))


def prepare():
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'inputs').mkdir(exist_ok=True)
    inputs=[]
    for symbol in SYMBOLS:
        src=SOURCE/(symbol+'.csv');dst=OUT/'inputs'/src.name
        bars=validate_bars(pd.read_csv(src))
        if dst.exists() and dst.read_bytes()!=src.read_bytes():raise ValueError('Frozen input differs')
        dst.write_bytes(src.read_bytes())
        inputs.append(dict(symbol=symbol,source=str(src),sha256=digest(src),rows=len(bars),
            data_start=bars.date.iloc[0],common_start=bars.date.iloc[249],end=bars.date.iloc[-1]))
    protocol=dict(version=1,inputs=inputs,models=['trained','base'],primary='trained',
        configuration=CONFIG,experiment_seed=SEED,initial_cash=100000,costs_each_side_bps=[0,20],
        threshold=.005,entry='next session close',exit='forecast target fifth close',
        reforecast='at each flat decision close; skip ignored in-position forecasts',
        controls=['MA20','BUY_HOLD'],common_sample='same source bytes; start after 250 input sessions',
        excluded=dict(symbol='000001.SH',reason='same previous OHLC rejection; no data repair'),
        weights_available_at_simulated_dates=False,
        trained_period='2010-2022 constituents; validation 2023-2024',
        pretrained_training_overlap='not independently established',
        evidence_kind='retrospective frozen-weight diagnostic; not point-in-time out-of-sample',
        integer_lots=False,minimum_commission=False,model_selection_by_results=False,
        original_report_reproduction=False,etf_qualified=False,
        code_sha256={str(p.relative_to(ROOT)):digest(p) for p in TRACKED})
    path=OUT/'protocol.json'
    if path.exists() and read(path)!=protocol:raise ValueError('Experiment identity changed; use a new version directory')
    write_json(path,protocol)
    print(json.dumps(dict(stage='prepared',symbols=len(inputs),rows=sum(r['rows'] for r in inputs))),flush=True)


def run(kind,smoke=False):
    protocol=read(OUT/'protocol.json')
    for rel,sha in protocol['code_sha256'].items():
        if digest(ROOT/rel)!=sha:raise ValueError('Frozen code identity changed: '+rel)
    import torch
    sys.path.insert(0,str(ROOT/'var/kronos/upstream'))
    from model import Kronos,KronosTokenizer,KronosPredictor
    if not torch.cuda.is_available():raise RuntimeError('CUDA unavailable; no silent CPU fallback')
    torch.set_num_threads(8);torch.backends.cuda.matmul.allow_tf32=False
    torch.backends.cudnn.allow_tf32=False;torch.use_deterministic_algorithms(True)
    base=ROOT/'var/kronos'
    tokenizer_dir=base/('finetune-v2/tokenizer/best' if kind=='trained' else 'models/Kronos-Tokenizer-base')
    model_dir=base/('finetune-v2/predictor/best' if kind=='trained' else 'models/Kronos-base')
    weights=dict(model_sha256=digest(model_dir/'model.safetensors'),tokenizer_sha256=digest(tokenizer_dir/'model.safetensors'))
    predictor=KronosPredictor(Kronos.from_pretrained(str(model_dir),local_files_only=True).eval(),
        KronosTokenizer.from_pretrained(str(tokenizer_dir),local_files_only=True).eval(),device='cuda',max_context=512)
    runtime=dict(policy=POLICY,torch=torch.__version__,cuda=torch.version.cuda,
        gpu=torch.cuda.get_device_name(0),precision='FP32 deterministic; TF32 disabled',
        numpy=np.__version__,pandas=pd.__version__,code_sha256=protocol['code_sha256'])
    root=OUT/('smoke' if smoke else 'models')/kind;root.mkdir(parents=True,exist_ok=True)
    identity=dict(weights=weights,runtime=runtime)
    if (root/'identity.json').exists() and read(root/'identity.json')!=identity:raise ValueError('Model/runtime identity changed')
    write_json(root/'identity.json',identity)
    for input_row in protocol['inputs']:
        symbol=input_row['symbol'];directory=root/symbol;directory.mkdir(exist_ok=True)
        if not smoke and (directory/'complete.json').exists():continue
        path=OUT/'inputs'/(symbol+'.csv')
        if digest(path)!=input_row['sha256']:raise ValueError('Input snapshot changed')
        bars=validate_bars(pd.read_csv(path))
        store=PredictionStore(predictor,bars,weights,SEED,directory,runtime,symbol=symbol)
        started=time.monotonic()
        def progress(**data):
            value=dict(stage='inference',model=kind,symbol=symbol,**data,
                elapsed_seconds=time.monotonic()-started,neural_calls=store.neural_calls,cache_hits=store.cache_hits)
            write_json(OUT/'progress.json',value)
            if data['forecasts']%50==0:print(json.dumps(value),flush=True)
        if smoke:
            rows=store.sample(249,CONFIG)
            # A fresh GPU call with future prices changed must be identical.
            changed=bars.copy();changed.loc[250:,['open','high','low','close','volume','amount']]*=7
            other=PredictionStore(predictor,changed,weights,SEED,directory/'future-check',runtime,symbol=symbol)
            again=other.sample(249,CONFIG)
            assert [r['seed'] for r in rows]==[r['seed'] for r in again]
            assert np.array_equal(pd.DataFrame(rows)[PREDICTED],pd.DataFrame(again)[PREDICTED])
            result=dict(passed=True,model=kind,symbol=symbol,calls=2,elapsed_seconds=time.monotonic()-started,
                        future_price_invariance=True,weights=weights)
            write_json(directory/'smoke.json',result);print(json.dumps(result),flush=True)
            break
        state,decisions,predictions=signals_from_sampler(bars,lambda i:store.sample(i,CONFIG),progress)
        decisions.to_csv(directory/'decisions.csv',index=False,float_format='%.17g')
        PredictionStore._save(directory/'predictions.csv',predictions.to_dict('records'))
        accounts=[];audits=[]
        for summary,ledger in common_accounts(bars,state):
            error=audit_account(ledger,summary['cost_bps'])
            if error>1e-8:raise ValueError('Independent cash audit failed')
            filename=f"{summary['strategy']}-{summary['cost_bps']}bp.csv"
            ledger.to_csv(directory/filename,index=False,float_format='%.17g')
            accounts.append(summary)
            audits.append(dict(account=filename,max_normalized_error=error))
        result=dict(symbol=symbol,model=kind,accounts=accounts,independent_audits=audits,
            decisions=len(decisions),entries=int(decisions.enter.sum()),
            elapsed_seconds=time.monotonic()-started,neural_calls=store.neural_calls,
            cache_hits=store.cache_hits,same_data_sha256=input_row['sha256'],
            common_start=input_row['common_start'],end=input_row['end'],
            retrospective_only=True,etf_qualified=False)
        write_json(directory/'result.json',result)
        write_json(directory/'complete.json',dict(result_sha256=digest(directory/'result.json')))
        print(json.dumps(dict(stage='symbol_complete',model=kind,symbol=symbol,decisions=len(decisions),
            elapsed_seconds=result['elapsed_seconds'],accounts=accounts)),flush=True)
    del predictor;torch.cuda.empty_cache()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepare',action='store_true')
    parser.add_argument('--model',choices=['trained','base','both'])
    parser.add_argument('--smoke',action='store_true')
    args=parser.parse_args()
    if args.prepare:prepare()
    if args.model:
        for kind in (['trained','base'] if args.model=='both' else [args.model]):run(kind,args.smoke)
