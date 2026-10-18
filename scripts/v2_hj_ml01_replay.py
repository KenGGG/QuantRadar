"""Reproduce learned coefficients/predictions and two native ML accounts."""
import gzip,json,shutil,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
import v2_hj_ml01 as ml
from v2_hj_ml01_backtest import run

def main():
    original=ml.OUT;target=original/'model_replay';target.mkdir(exist_ok=True)
    for name in ['CONFIG.json','SOURCE_CORRECTIONS.json','training_entries.csv','training_states.csv.gz']:
        shutil.copy2(original/name,target/name)
    ml.OUT=target;ml.rolling();ml.OUT=original
    results=[]
    names=[f'models/{y}.json' for y in ml.config()['test_entry_years']]+['predictions_A.csv','predictions_B.csv.gz','rolling_folds.csv','feature_importance.csv','training_membership.csv.gz','validation.csv']
    for name in names:
        a=original/name;b=target/name
        left=gzip.decompress(a.read_bytes()) if name.endswith('.gz') else a.read_bytes()
        right=gzip.decompress(b.read_bytes()) if name.endswith('.gz') else b.read_bytes()
        assert left==right,name
        results.append({'artifact':name,'identical_content':True})
    native=[]
    for case in ['ML_A','ML_B']:
        run(case,True)
        files=sorted((original/'runs'/case).glob('*.csv'))
        for path in files:
            assert path.read_bytes()==(original/'replay'/case/path.name).read_bytes(),str(path)
            native.append({'case':case,'csv':path.name,'byte_identical':True})
    ml.write(original/'replay_verification.json',{'model_artifacts':results,'native_csv':native})
    print('REPLAY',len(results),'model artifacts;',len(native),'native CSVs')

if __name__=='__main__':main()
