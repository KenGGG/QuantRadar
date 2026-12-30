import requests, pathlib, concurrent.futures, time, os
root=pathlib.Path('var/kronos/downloads');root.mkdir(exist_ok=True)
url='https://mirror.nju.edu.cn/pytorch/whl/cu128/torch-2.11.0%2Bcu128-cp312-cp312-win_amd64.whl'
response=requests.get(url,headers={'Range':'bytes=0-0'},timeout=30)
print('range',response.status_code,response.headers.get('Content-Range'),flush=True)
if response.status_code!=206:raise RuntimeError('Range required')
size=int(response.headers['Content-Range'].split('/')[-1]);step=8*1024*1024
parts=root/'torch-parts';parts.mkdir(exist_ok=True)
def part(i):
 start=i*step;end=min(size-1,start+step-1);path=parts/str(i)
 if path.exists() and path.stat().st_size==end-start+1:return
 temp=parts/(str(i)+'.partial')
 for attempt in range(200):
  offset=temp.stat().st_size if temp.exists() else 0
  if offset==end-start+1:temp.replace(path);return
  a=start+offset;b=min(end,a+1024*1024-1)
  try:
   with requests.get(url,headers={'Range':f'bytes={a}-{b}'},timeout=30,stream=True) as r:
    r.raise_for_status()
    if r.headers.get('Content-Range')!=f'bytes {a}-{b}/{size}':raise RuntimeError('wrong range')
    with temp.open('ab') as f:
     for block in r.iter_content(65536):f.write(block)
  except Exception:
   if attempt==199:raise
count=(size+step-1)//step
with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
 for n,_ in enumerate(pool.map(part,range(count))):
  if n%20==0:print('parts',n+1,'/',count,flush=True)
wheel=root/'torch-2.11.0+cu128-cp312-cp312-win_amd64.whl'
with wheel.open('wb') as out:
 for i in range(count):out.write((parts/str(i)).read_bytes())
print('download complete',wheel,size,flush=True)


