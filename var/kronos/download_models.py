import requests,pathlib,json,concurrent.futures,time
root=pathlib.Path('var/kronos/models');root.mkdir(exist_ok=True)
for repo in ['Kronos-Tokenizer-base','Kronos-base']:
 info=requests.get('https://huggingface.co/api/models/NeoQuasar/'+repo,timeout=30);info.raise_for_status();data=info.json();sha=data['sha']
 dest=root/repo;dest.mkdir(exist_ok=True);(dest/'identity.json').write_text(json.dumps({'repo':'NeoQuasar/'+repo,'revision':sha},indent=2))
 print(repo,sha,[x['rfilename'] for x in data['siblings']],flush=True)
 for name in ['config.json','model.safetensors']:
  url=f'https://huggingface.co/NeoQuasar/{repo}/resolve/{sha}/{name}'
  for attempt in range(8):
   try:
    r=requests.get(url,timeout=120);r.raise_for_status();(dest/name).write_bytes(r.content);print(repo,name,len(r.content),flush=True);break
   except Exception as e:
    print('retry',repo,name,type(e).__name__,flush=True)
    if attempt==7:raise
