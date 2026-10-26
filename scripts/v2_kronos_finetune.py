"""Single-GPU tokenizer -> predictor training with report hyperparameters.

Requires an audited historical constituent panel; never substitutes index bars.
The --hardware-smoke option only tests backprop capacity on historical index
bars and never writes model checkpoints or feeds the research forecasts.
"""
import argparse
import hashlib
import json
from pathlib import Path
import random
import sys
import time
import numpy as np
import pandas as pd
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'backend'),str(ROOT/'var/kronos/upstream')]
from quantradar2.kronos_research import digest, validate_bars
BASE=ROOT/'var/kronos'


def panel_windows(path):
    manifest=json.loads(path.read_text(encoding='utf-8'))
    if manifest.get('historical_universe_qualified') is not True:
        raise ValueError('Historical constituent universe is not qualified')
    if not manifest.get('adjustment') or not manifest.get('source'):
        raise ValueError('Panel source/adjustment required')
    membership=path.parent/manifest['membership_path']
    if digest(membership)!=manifest['membership_sha256']:raise ValueError('Membership hash mismatch')
    members=pd.read_csv(membership,dtype={'symbol':str})
    if not {'symbol','from','to'}<=set(members):raise ValueError('Membership requires symbol/from/to')
    pools={'train':[],'validation':[]}
    for item in manifest['series']:
        file=path.parent/item['path']
        if digest(file)!=item['sha256']:raise ValueError('Series hash mismatch')
        frame=validate_bars(pd.read_csv(file));frame['amount']=frame.volume*frame[['open','high','low','close']].mean(axis=1)
        intervals=members[members.symbol==item['symbol']]
        for split,lower,upper in [('train','2010-01-01','2022-12-31'),('validation','2023-01-01','2024-12-31')]:
            subset=frame[(frame.date>=lower)&(frame.date<=upper)].reset_index(drop=True)
            ends=[i for i in range(254,len(subset)) if any(r['from']<=subset.date.iloc[i]<=r['to'] for _,r in intervals.iterrows())]
            if ends:pools[split].append((item['symbol'],subset,ends))
    if not all(pools.values()):raise ValueError('Train/validation panel lacks eligible 255-session windows')
    return pools,manifest


def tensor_batch(pool,count,rng,device):
    import torch
    from model.kronos import calc_time_stamps
    xs,stamps=[],[]
    for _ in range(count):
        _,frame,ends=rng.choice(pool);end=rng.choice(ends)
        window=frame.iloc[end-254:end+1]
        values=window[['open','high','low','close','volume','amount']].to_numpy(dtype=np.float32)
        values=np.clip((values-values.mean(axis=0))/(values.std(axis=0)+1e-5),-5,5)
        xs.append(values);stamps.append(calc_time_stamps(pd.to_datetime(window.date).reset_index(drop=True)).to_numpy(dtype=np.float32))
    return torch.from_numpy(np.array(xs)).to(device),torch.from_numpy(np.array(stamps)).to(device)


def loss_for(component,model,tokenizer,x,stamp):
    import torch
    import torch.nn.functional as F
    if component=='tokenizer':
        (pre,all_),bsq,_,_=model(x)
        return (F.mse_loss(pre,x)+F.mse_loss(all_,x)+bsq)/2
    with torch.no_grad():s1,s2=tokenizer.encode(x,half=True)
    logits1,logits2=model(s1[:,:-1],s2[:,:-1],stamp=stamp[:,:-1],use_teacher_forcing=True,s1_targets=s1[:,1:])
    loss,_,_=model.head.compute_loss(logits1,logits2,s1[:,1:],s2[:,1:])
    return loss


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--panel',type=Path)
    parser.add_argument('--hardware-smoke',action='store_true')
    parser.add_argument('--microbatch',type=int,default=2,choices=[1,2,3,5,6,10,15,30])
    args=parser.parse_args()
    import torch
    from model import Kronos,KronosTokenizer
    torch.set_num_threads(8);torch.manual_seed(20251011)
    if not torch.cuda.is_available():raise RuntimeError('CUDA GPU required for this training entry')
    device='cuda';rng=random.Random(20251011)
    if args.hardware_smoke:
        bars=validate_bars(pd.read_csv(BASE/'reproduction/bars.csv'))
        bars=bars[bars.date<='2022-12-31'].reset_index(drop=True)
        bars['amount']=bars.volume*bars[['open','high','low','close']].mean(axis=1)
        pools={'train':[('INDEX_CAPACITY_TEST_ONLY',bars,list(range(254,len(bars))))]}
        manifest={'source':'index hardware test; not constituent training'}
    else:
        if args.panel is None:raise ValueError('--panel with audited constituent manifest is required')
        pools,manifest=panel_windows(args.panel)
    output=BASE/('hardware-smoke' if args.hardware_smoke else 'finetune')
    output.mkdir(exist_ok=True)
    tokenizer=KronosTokenizer.from_pretrained(str(BASE/'models/Kronos-Tokenizer-base'),local_files_only=True).to(device)
    evidence=[]
    for component in ['tokenizer','predictor']:
        model=tokenizer if component=='tokenizer' else Kronos.from_pretrained(str(BASE/'models/Kronos-base'),local_files_only=True).to(device)
        optimizer=torch.optim.AdamW(model.parameters(),lr=.0002 if component=='tokenizer' else .00001,betas=(.9,.95),weight_decay=.1)
        steps=1 if args.hardware_smoke else 2000
        epochs=1 if args.hardware_smoke else 10
        scheduler=torch.optim.lr_scheduler.OneCycleLR(optimizer,max_lr=.0002 if component=='tokenizer' else .00001,
                    steps_per_epoch=steps,epochs=epochs,pct_start=.03,div_factor=10) if not args.hardware_smoke else None
        best=float('inf')
        for epoch in range(epochs):
            began=time.monotonic();model.train()
            if component=='predictor':tokenizer.eval()
            losses=[]
            for step in range(steps):
                optimizer.zero_grad(set_to_none=True);batchloss=0.
                accumulation=1 if args.hardware_smoke else 30//args.microbatch
                for _ in range(accumulation):
                    x,stamp=tensor_batch(pools['train'],args.microbatch,rng,device)
                    loss=loss_for(component,model,tokenizer,x,stamp)
                    if not torch.isfinite(loss):raise ValueError('Non-finite loss')
                    (loss/accumulation).backward();batchloss+=float(loss.detach())/accumulation
                torch.nn.utils.clip_grad_norm_(model.parameters(),2. if component=='tokenizer' else 3.)
                optimizer.step()
                if scheduler:scheduler.step()
                losses.append(batchloss)
                if step%20==0:print(component,epoch+1,step+1,batchloss,flush=True)
            validation=None
            if not args.hardware_smoke:
                model.eval();vrng=random.Random(12345);vloss=[]
                with torch.no_grad():
                    for _ in range(6000//args.microbatch):
                        x,stamp=tensor_batch(pools['validation'],args.microbatch,vrng,device)
                        vloss.append(float(loss_for(component,model,tokenizer,x,stamp)))
                validation=float(np.mean(vloss))
                if validation<best:
                    best=validation;model.save_pretrained(str(output/component/'best'))
                torch.save(dict(model=model.state_dict(),optimizer=optimizer.state_dict(),scheduler=scheduler.state_dict(),epoch=epoch+1),output/(component+'-last.pt'))
            row=dict(component=component,epoch=epoch+1,steps=steps,microbatch=args.microbatch,
                effective_batch=args.microbatch if args.hardware_smoke else 30,train_loss=float(np.mean(losses)),validation_loss=validation,
                seconds=time.monotonic()-began,gpu_peak_bytes=torch.cuda.max_memory_allocated())
            evidence.append(row);(output/'evidence.json').write_text(json.dumps(dict(hardware_smoke=args.hardware_smoke,
                manifest=manifest,validation_samples=6000 if not args.hardware_smoke else 0,epochs=evidence),indent=2),encoding='utf-8')
        if component=='tokenizer' and not args.hardware_smoke:
            tokenizer=KronosTokenizer.from_pretrained(str(output/'tokenizer/best'),local_files_only=True).to(device)
        del optimizer,model
        torch.cuda.empty_cache()
    print('Hardware smoke only; no checkpoints saved.' if args.hardware_smoke else 'Training completed.',flush=True)


if __name__=='__main__':main()
