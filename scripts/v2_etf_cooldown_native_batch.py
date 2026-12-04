import subprocess,sys
from pathlib import Path
for c in [20,40,60,80,100]:
    with Path(f'var/cooldown-native{c}-console.log').open('w') as log:
        result=subprocess.run([sys.executable,'scripts/v2_etf_cooldown_native.py','--cooldown',str(c)],stdout=log,stderr=subprocess.STDOUT)
    print(c,result.returncode,flush=True)
    if result.returncode:raise SystemExit(result.returncode)
