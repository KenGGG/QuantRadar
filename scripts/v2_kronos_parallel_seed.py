"""独立进程运行预先声明的次要seed，完成后原子交接；不写其他在途任务。"""
import os
os.environ.setdefault('CUBLAS_WORKSPACE_CONFIG',':4096:8')
import argparse,sys
from pathlib import Path
import v2_kronos_reproduce_v3 as runner


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--seed',type=int,required=True,choices=runner.SEEDS);parser.add_argument('--model',choices=['trained','base'],default='trained');args=parser.parse_args()
    assert args.model=='base' and args.seed==runner.SEEDS[0] or args.model=='trained' and args.seed in runner.SEEDS[1:]
    root=runner.OUT.resolve();identity=runner.read(root/'inference-identity.json');runtime=identity['runtime']
    assert runner.engine.digest(Path(runner.__file__))==identity['runner_sha256']
    assert runner.engine.digest(runner.ROOT/'backend/quantradar2/kronos_canonical.py')==runtime['inference_code_sha256']
    work=root/'parallel'/('seed-'+str(args.seed));work.mkdir(parents=True,exist_ok=True)
    for name in ['bars.csv','data-manifest.json']:(work/name).write_bytes((root/name).read_bytes())
    assert runner.engine.digest(work/'bars.csv')==identity['bars_sha256']
    sys.path.insert(0,str(runner.BASE/'upstream'))
    import torch
    torch.set_num_threads(8);torch.backends.cuda.matmul.allow_tf32=False;torch.backends.cudnn.allow_tf32=False;torch.use_deterministic_algorithms(True)
    assert torch.__version__==runtime['torch'] and torch.cuda.get_device_name(0)==runtime['gpu']
    predictor,weights=runner.load_model(args.model,torch);bars=runner.engine.validate_bars(runner.pd.read_csv(work/'bars.csv'))
    runner.OUT=work
    runner.run(args.model,args.seed,predictor,weights,bars,runner.read(work/'data-manifest.json'),runtime,runner.read(root/'protocol.json'),extras=False)
    source=(work/'models'/args.model/('seed-'+str(args.seed))).resolve();target=(root/'models'/args.model/('seed-'+str(args.seed))).resolve()
    assert source.is_relative_to(root) and target.is_relative_to(root)
    target.parent.mkdir(parents=True,exist_ok=True)
    if not target.exists():
        try:source.rename(target);print('Completed seed adopted atomically',args.seed,flush=True)
        except FileExistsError:print('Main task already exists; parallel result retained',flush=True)
    else:print('Main task already exists; parallel result retained',flush=True)


if __name__=='__main__':main()
