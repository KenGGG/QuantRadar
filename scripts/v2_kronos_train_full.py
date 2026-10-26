"""Full report-schedule training with historical panels and resumable CUDA state."""
import argparse,bisect,json,random,sys,time
from contextlib import nullcontext
from pathlib import Path
import numpy as np
import pandas as pd
ROOT=Path(__file__).resolve().parents[1];BASE=ROOT/'var/kronos'
sys.path[:0]=[str(ROOT/'backend'),str(BASE/'upstream')]
from quantradar2.kronos_research import digest,validate_bars


def write(path,value):
    temp=path.with_suffix(path.suffix+'.tmp')
    temp.write_text(json.dumps(value,indent=2,ensure_ascii=False,allow_nan=False),encoding='utf-8');temp.replace(path)


def arrays(frame):
    frame=validate_bars(frame)
    frame['amount']=frame.volume*frame[['open','high','low','close']].mean(axis=1)
    x=frame[['open','high','low','close','volume','amount']].to_numpy(dtype=np.float32)
    dates=pd.to_datetime(frame.date)
    t=np.column_stack([dates.dt.minute,dates.dt.hour,dates.dt.weekday,dates.dt.day,dates.dt.month]).astype(np.float32)
    return x,t


def load_panel(path):
    manifest=json.loads(path.read_text(encoding='utf-8'))
    if not manifest.get('historical_universe_qualified') or manifest.get('membership_policy')!='split_cutoff_historical_union':raise ValueError('Historical universe not qualified')
    if digest(path.parent/manifest['membership_path'])!=manifest['membership_sha256']:raise ValueError('Membership hash mismatch')
    pools={'train':[],'validation':[]}
    for item in manifest['series']:
        for split,lower,upper in [('train','2010-01-01','2022-12-31'),('validation','2023-01-01','2024-12-31')]:
            if split+'_path' not in item:continue
            file=path.parent/item[split+'_path']
            if digest(file)!=item[split+'_sha256']:raise ValueError('Panel hash mismatch')
            frame=pd.read_csv(file)
            if frame.date.min()<lower or frame.date.max()>upper:raise ValueError('Split leakage')
            # Do not repair inconsistent vendor OHLC by inventing high/low.
            # Split at invalid/zero-volume records; no window bridges a removed day.
            invalid=(frame.high<frame[['open','close','low']].max(axis=1))|(frame.low>frame[['open','close','high']].min(axis=1))|(frame.volume<=0)
            cuts=[-1]+np.flatnonzero(invalid.to_numpy()).tolist()+[len(frame)]
            for left,right in zip(cuts,cuts[1:]):
                segment=frame.iloc[left+1:right]
                if len(segment)>=256:pools[split].append(arrays(segment))
    if not all(pools.values()):raise ValueError('No eligible windows')
    return pools,manifest


class Windows:
    def __init__(self,series):
        self.series=series;self.cumulative=np.cumsum([len(x)-255 for x,_ in series]).tolist();self.count=self.cumulative[-1]

    def batch(self,count,rng,device):
        import torch
        values=[];stamps=[]
        for _ in range(count):
            p=rng.randrange(self.count);i=bisect.bisect_right(self.cumulative,p);begin=p-(self.cumulative[i-1] if i else 0)
            x,t=self.series[i];window=x[begin:begin+256];past=window[:250]
            values.append(np.clip((window-past.mean(axis=0))/(past.std(axis=0)+1e-5),-5,5));stamps.append(t[begin:begin+256])
        return torch.from_numpy(np.array(values)).to(device),torch.from_numpy(np.array(stamps)).to(device)


def loss_for(component,model,tokenizer,x,stamp,validation=False):
    import torch
    import torch.nn.functional as F
    if component=='tokenizer':
        (pre,full),bsq,_,_=model(x)
        return F.mse_loss(full,x) if validation else (F.mse_loss(pre,x)+F.mse_loss(full,x)+bsq)/2
    with torch.no_grad():s1,s2=tokenizer.encode(x,half=True)
    # Official upstream default: sampled sibling tokens, not teacher forcing.
    a,b=model(s1[:,:-1],s2[:,:-1],stamp[:,:-1])
    return model.head.compute_loss(a,b,s1[:,1:],s2[:,1:])[0]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--panel',type=Path,default=BASE/'panel/qualified-v1/manifest.json')
    parser.add_argument('--smoke',action='store_true')
    parser.add_argument('--microbatch',type=int,default=30,choices=[1,2,3,5,6,10,15,30])
    parser.add_argument('--precision',choices=['fp32','bf16'],default='bf16');parser.add_argument('--resume',action='store_true')
    args=parser.parse_args()
    import torch
    from model import Kronos,KronosTokenizer
    torch.set_num_threads(8);torch.manual_seed(100);torch.cuda.manual_seed_all(100)
    torch.backends.cuda.matmul.allow_tf32=False;torch.backends.cudnn.allow_tf32=False
    if not torch.cuda.is_available():raise RuntimeError('CUDA required')
    if args.precision=='bf16' and not torch.cuda.is_bf16_supported():raise RuntimeError('BF16 unavailable')
    if args.smoke:
        frame=pd.read_csv(BASE/'reproduction/bars.csv');frame=frame[frame.date<='2022-12-31']
        pools={'train':[arrays(frame)],'validation':[arrays(frame)]};manifest={'source':'hardware smoke only, not constituent training'}
    else:pools,manifest=load_panel(args.panel)
    output=BASE/('full-training-smoke' if args.smoke else 'finetune-v2');output.mkdir(exist_ok=True)
    train,valid=Windows(pools['train']),Windows(pools['validation'])
    config=dict(panel_sha256=digest(args.panel) if not args.smoke else None,source_sha256=digest(Path(__file__)),
        microbatch=args.microbatch,effective_batch=30,precision=args.precision,seed=100,epochs=10,train_samples_per_epoch=60000,
        validation_samples=6000,lookback=250,horizon=5,window=256,torch=torch.__version__,gpu=torch.cuda.get_device_name(0),
        train_windows=train.count,validation_windows=valid.count,normalization='mean/std strictly past250, population std,clip5',
        sampler='uniform over all valid windows with replacement; no window crosses inconsistent OHLC or zero-volume record',tokenizer_lr=.0002,predictor_lr=.00001,
        schedule='OneCycleLR,pct_start0.03,div_factor10',betas=[.9,.95],weight_decay=.1,
        upstream_revision=json.loads((BASE/'upstream-identity.json').read_text())['sha'])
    if (output/'config.json').exists() and json.loads((output/'config.json').read_text(encoding='utf-8'))!=config:raise ValueError('Existing training identity differs')
    write(output/'config.json',config);write(output/'panel-manifest.json',manifest)
    evidence=json.loads((output/'evidence.json').read_text(encoding='utf-8')) if (output/'evidence.json').exists() else dict(hardware_smoke=args.smoke,epochs=[])
    def amp():return torch.autocast('cuda',dtype=torch.bfloat16) if args.precision=='bf16' else nullcontext()
    tokenizer=KronosTokenizer.from_pretrained(str(BASE/'models/Kronos-Tokenizer-base'),local_files_only=True).to('cuda')
    for component in ['tokenizer','predictor']:
        complete=output/(component+'-complete.json')
        if complete.exists():
            if component=='tokenizer':tokenizer=KronosTokenizer.from_pretrained(str(output/'tokenizer/best'),local_files_only=True).to('cuda')
            print(component,'already complete',flush=True);continue
        model=tokenizer if component=='tokenizer' else Kronos.from_pretrained(str(BASE/'models/Kronos-base'),local_files_only=True).to('cuda')
        lr=.0002 if component=='tokenizer' else .00001
        optimizer=torch.optim.AdamW(model.parameters(),lr=lr,betas=(.9,.95),weight_decay=.1)
        steps,epochs=(2,1) if args.smoke else (2000,10)
        scheduler=torch.optim.lr_scheduler.OneCycleLR(optimizer,max_lr=lr,steps_per_epoch=steps,epochs=epochs,pct_start=.03,div_factor=10) if not args.smoke else None
        checkpoint=output/(component+'-last.pt');start_epoch,start_step,best=0,0,float('inf');rng=random.Random(100)
        if checkpoint.exists():
            if not args.resume:raise ValueError('Interrupted training exists: pass --resume')
            state=torch.load(checkpoint,map_location='cpu',weights_only=False)
            model.load_state_dict(state['model']);optimizer.load_state_dict(state['optimizer']);scheduler.load_state_dict(state['scheduler'])
            start_epoch,start_step,best=state['epoch'],state['step'],state['best'];rng.setstate(state['sampler_rng'])
            torch.set_rng_state(state['torch_rng']);torch.cuda.set_rng_state_all(state['cuda_rng']);del state
        began_component=time.monotonic()
        def save_checkpoint(epoch,step):
            temp=checkpoint.with_suffix('.pt.tmp')
            torch.save(dict(model=model.state_dict(),optimizer=optimizer.state_dict(),scheduler=scheduler.state_dict(),epoch=epoch,step=step,best=best,
                sampler_rng=rng.getstate(),torch_rng=torch.get_rng_state(),cuda_rng=torch.cuda.get_rng_state_all()),temp);temp.replace(checkpoint)
        for epoch in range(start_epoch,epochs):
            model.train();began=time.monotonic();losses=[]
            if component=='predictor':tokenizer.eval()
            first=start_step if epoch==start_epoch else 0
            if first==0:rng.seed(100+epoch*10000)
            for step in range(first,steps):
                optimizer.zero_grad(set_to_none=True);total=0.
                for _ in range(30//args.microbatch):
                    x,stamp=train.batch(args.microbatch,rng,'cuda')
                    with amp():loss=loss_for(component,model,tokenizer,x,stamp)
                    if not torch.isfinite(loss):raise ValueError('Non-finite training loss')
                    (loss/(30//args.microbatch)).backward();total+=float(loss.detach())/(30//args.microbatch)
                torch.nn.utils.clip_grad_norm_(model.parameters(),2. if component=='tokenizer' else 3.);optimizer.step()
                if scheduler:scheduler.step()
                losses.append(total)
                if step%100==0 or step==steps-1:
                    progress=dict(stage='training',component=component,epoch=epoch+1,epochs=epochs,step=step+1,steps=steps,loss=total,
                        lr=optimizer.param_groups[0]['lr'],elapsed_component_seconds=time.monotonic()-began_component,gpu_peak_bytes=torch.cuda.max_memory_allocated(),updated_at=time.time())
                    write(output/'progress.json',progress);print(json.dumps(progress),flush=True)
                if not args.smoke and (step+1)%1000==0:save_checkpoint(epoch,step+1)
            model.eval();vrng=random.Random(100);vloss=[]
            cpu_rng=torch.get_rng_state();cuda_rng=torch.cuda.get_rng_state_all();torch.manual_seed(100);torch.cuda.manual_seed_all(100)
            with torch.no_grad():
                for _ in range(2 if args.smoke else 6000//args.microbatch):
                    x,stamp=valid.batch(args.microbatch,vrng,'cuda')
                    with amp():loss=loss_for(component,model,tokenizer,x,stamp,validation=True)
                    vloss.append(float(loss))
            torch.set_rng_state(cpu_rng);torch.cuda.set_rng_state_all(cuda_rng);validation=float(np.mean(vloss))
            if not np.isfinite(validation):raise ValueError('Non-finite validation loss')
            if not args.smoke and validation<best:
                best=validation;model.save_pretrained(str(output/component/'best'))
                write(output/(component+'-selection.json'),dict(epoch=epoch+1,validation_loss=best,validation_period=['2023-01-01','2024-12-31']))
            row=dict(component=component,epoch=epoch+1,steps=steps,train_loss=float(np.mean(losses)) if losses else None,validation_loss=validation,
                seconds=time.monotonic()-began,gpu_peak_bytes=torch.cuda.max_memory_allocated())
            evidence['epochs']=[r for r in evidence['epochs'] if not (r['component']==component and r['epoch']==epoch+1)]+[row]
            write(output/'evidence.json',evidence);print('EPOCH',json.dumps(row),flush=True)
            if not args.smoke:save_checkpoint(epoch+1,0)
        if not args.smoke:
            write(complete,dict(component=component,epochs=10,best_validation_loss=best,weights_sha256=digest(output/component/'best/model.safetensors')))
            if component=='tokenizer':tokenizer=KronosTokenizer.from_pretrained(str(output/'tokenizer/best'),local_files_only=True).to('cuda')
        del optimizer,model;torch.cuda.empty_cache()
    write(output/'progress.json',dict(stage='complete',hardware_smoke=args.smoke,updated_at=time.time()))
    print('HARDWARE_SMOKE_ONLY' if args.smoke else 'FULL_TRAINING_COMPLETE',flush=True)


if __name__=='__main__':main()
