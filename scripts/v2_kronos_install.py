"""Install isolated highest-public-capacity Kronos with domestic CUDA/model mirrors.

Run using .venv-v2/Scripts/python.exe. Never installs into the application's env.
"""
import concurrent.futures
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
import zipfile
import requests

ROOT=Path(__file__).resolve().parents[1]
DEST=ROOT/'var/kronos'
COMMIT='67b630e67f6a18c9e9be918d9b4337c960db1e9a'
TORCH='torch-2.11.0+cu128-cp312-cp312-win_amd64.whl'
TORCH_SHA='7c78215c3af4f62e63f2b2e360f1722fc719b0853c7ac22666483d9810613a4c'
MODELS={
    'Kronos-base':('2b554741eca47781b64468546e77fef3e85130e6','abff193acab6db1a0368e9773e75799d11403b6d054ee6d5f0a11aeabc5f4b83'),
    'Kronos-Tokenizer-base':('0e0117387f39004a9016484a186a908917e22426','59d85f6af76a2c3b8240ea06cb21db4213b4eeca053f246b23e29cf832fc6bee'),
}


def sha(path):
    with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def download(url,path,expected=None):
    """Keep verified chunks on disconnect; validate every Content-Range and hash."""
    if path.is_file() and (expected is None or sha(path)==expected):return
    path.parent.mkdir(parents=True,exist_ok=True)
    response=requests.get(url,headers={'Range':'bytes=0-0'},timeout=45)
    response.raise_for_status()
    if response.status_code!=206:
        if response.status_code!=200:raise RuntimeError('Unexpected download response')
        data=response.content
        if expected and hashlib.sha256(data).hexdigest()!=expected:raise ValueError('Download hash mismatch')
        path.write_bytes(data);return
    size=int(response.headers['Content-Range'].split('/')[-1]);step=1024*1024
    directory=path.with_name(path.name+'.parts');directory.mkdir(exist_ok=True)
    def part(i):
        start=i*step;end=min(size-1,start+step-1);target=directory/str(i)
        if target.is_file() and target.stat().st_size==end-start+1:return
        for attempt in range(30):
            try:
                r=requests.get(url,headers={'Range':f'bytes={start}-{end}'},timeout=45)
                r.raise_for_status()
                if r.headers.get('Content-Range')!=f'bytes {start}-{end}/{size}' or len(r.content)!=end-start+1:
                    raise ValueError('Range mismatch')
                target.write_bytes(r.content);return
            except requests.RequestException:
                if attempt==29:raise
                time.sleep(.2)
    count=(size+step-1)//step
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        for n,_ in enumerate(pool.map(part,range(count))):
            if n%50==0:print(path.name,n+1,'/',count,flush=True)
    temp=path.with_suffix(path.suffix+'.partial')
    with temp.open('wb') as stream:
        for i in range(count):stream.write((directory/str(i)).read_bytes())
    if expected and sha(temp)!=expected:raise ValueError('Download hash mismatch: '+str(path))
    temp.replace(path)


def main():
    DEST.mkdir(parents=True,exist_ok=True)
    wheel=DEST/'downloads'/TORCH
    download('https://mirror.nju.edu.cn/pytorch/whl/cu128/'+TORCH.replace('+','%2B'),wheel,TORCH_SHA)
    python=DEST/'venv/Scripts/python.exe'
    if not python.exists():subprocess.run([sys.executable,'-m','venv',str(DEST/'venv')],check=True)
    subprocess.run([str(python),'-m','pip','install','--index-url','https://pypi.tuna.tsinghua.edu.cn/simple',
        str(wheel),'numpy==2.2.6','pandas==2.2.2','scipy','einops==0.8.1','huggingface_hub==0.33.1',
        'safetensors==0.6.2','tqdm==4.67.1','matplotlib==3.9.3','pymupdf==1.26.7','requests'],check=True)
    for repo,(revision,expected) in MODELS.items():
        folder=DEST/'models'/repo
        base=f'https://hf-mirror.com/NeoQuasar/{repo}/resolve/{revision}/'
        download(base+'config.json',folder/'config.json')
        download(base+'model.safetensors',folder/'model.safetensors',expected)
        (folder/'identity.json').write_text(json.dumps(dict(repo='NeoQuasar/'+repo,revision=revision)),encoding='utf-8')
    archive=DEST/'upstream-pinned.zip'
    download(f'https://codeload.github.com/shiyu-coder/Kronos/zip/{COMMIT}',archive)
    with zipfile.ZipFile(archive) as source:
        prefix=source.namelist()[0]
        if not (DEST/'upstream').exists():
            source.extractall(DEST)
            (DEST/prefix.rstrip('/')).rename(DEST/'upstream')
        else:
            for name in source.namelist():
                relative=name[len(prefix):]
                if relative and not name.endswith('/'):
                    target=DEST/'upstream'/relative
                    if not target.is_file() or target.read_bytes()!=source.read(name):
                        raise ValueError('Existing upstream differs from pinned archive; preserve and review it first')
    (DEST/'upstream-identity.json').write_text(json.dumps(dict(sha=COMMIT,
        url=f'https://github.com/shiyu-coder/Kronos/commit/{COMMIT}',archive_sha256=sha(archive))),encoding='utf-8')
    subprocess.run([str(python),'-c',"import torch; print(torch.__version__,torch.cuda.is_available()); assert torch.cuda.is_available(); print(torch.cuda.get_device_name(0))"],check=True)
    lock=subprocess.check_output([str(python),'-m','pip','freeze'])
    (DEST/'requirements.lock').write_bytes(lock)
    print('Highest public model Kronos-base installed; large weights are not public.')


if __name__=='__main__':main()
