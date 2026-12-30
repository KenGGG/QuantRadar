import requests, pathlib, concurrent.futures, time, os
root=pathlib.Path('var/kronos/downloads');root.mkdir(exist_ok=True)
url='https://huggingface.co/NeoQuasar/Kronos-base/resolve/2b554741eca47781b64468546e77fef3e85130e6/model.safetensors'
response=requests.get(url,headers={'Range':'bytes=0-0'},timeout=30)
print('range',response.status_code,response.headers.get('Content-Range'),flush=True)
if response.status_code!=206:raise RuntimeError('Range required')
size=int(response.headers['Content-Range'].split('/')[-1]);step=8*1024*1024
parts=root/'base-parts';parts.mkdir(exist_ok=True)
def part(i):
 start=i*step;end=min(size-1,start+step-1);path=parts/str(i)
 if path.exists() and path.stat().st_size==end-start+1:return
 for attempt in range(50):
  try:
   r=requests.get(url,headers={'Range':f'bytes={start}-{end}'},timeout=60);r.raise_for_status()
   if r.headers.get('Content-Range') != f'bytes {start}-{end}/{size}' or len(r.content)!=end-start+1:raise RuntimeError('partial')
   path.write_bytes(r.content);return
  except Exception:
   if attempt==49:raise
   time.sleep(1)
count=(size+step-1)//step
with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
 for n,_ in enumerate(pool.map(part,range(count))):
  if n%20==0:print('parts',n+1,'/',count,flush=True)
wheel=pathlib.Path('var/kronos/models/Kronos-base/model.safetensors')
with wheel.open('wb') as out:
 for i in range(count):out.write((parts/str(i)).read_bytes())
print('download complete',wheel,size,flush=True)

