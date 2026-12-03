import concurrent.futures, hashlib, json, os, threading, time
from pathlib import Path
import requests

from studio_config import ROOT
REPO='QuantStack/Wan2.2-I2V-A14B-GGUF'
CHUNK=32*1024*1024
manifest=json.loads((Path(__file__).parent/'models.json').read_text())
files=manifest['wan22_files']
(ROOT/'logs').mkdir(parents=True,exist_ok=True)
for f in files:
    dest=ROOT/'ComfyUI/models/unet/wan22'/f['path']
    dest.parent.mkdir(parents=True,exist_ok=True)
    size=f['size']; expected=f['lfs']['oid']
    if dest.exists() and dest.stat().st_size==size:
        with dest.open('rb') as stream:actual=hashlib.file_digest(stream,'sha256').hexdigest()
        if actual!=expected:raise RuntimeError('SHA256 mismatch for existing '+dest.name)
        print('Verified existing',dest.name,flush=True);continue
    part=dest.with_suffix('.part'); state=dest.with_suffix('.chunks.json')
    done=set(json.loads(state.read_text())) if state.exists() and part.exists() else set()
    if not part.exists():
        with part.open('wb') as out:out.truncate(size)
    lock=threading.Lock();started=time.monotonic()
    def get_chunk(index):
        start=index*CHUNK;end=min(size,start+CHUNK)-1
        for attempt in range(5):
            try:
                url=f"https://huggingface.co/{REPO}/resolve/main/{f['path']}?download=true&chunk={index}"
                r=requests.get(url,headers={'Range':f'bytes={start}-{end}'},timeout=(15,60))
                r.raise_for_status()
                if r.status_code!=206 or r.headers.get('Content-Range')!=f'bytes {start}-{end}/{size}' or len(r.content)!=end-start+1:raise RuntimeError('Invalid range response')
                with part.open('r+b') as out:out.seek(start);out.write(r.content)
                with lock:
                    done.add(index);state.write_text(json.dumps(sorted(done)))
                    progress={'file':dest.name,'status':'downloading','completed_bytes':min(size,len(done)*CHUNK),'total_bytes':size,'seconds':round(time.monotonic()-started,1)}
                    (ROOT/'logs/wan22-download.json').write_text(json.dumps(progress))
                return
            except Exception:
                if attempt==4:raise
                time.sleep(2*(attempt+1))
    indices=range((size+CHUNK-1)//CHUNK)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(get_chunk,[i for i in indices if i not in done]))
    with part.open('rb') as stream:actual=hashlib.file_digest(stream,'sha256').hexdigest()
    if actual!=expected:raise RuntimeError('SHA256 mismatch for '+dest.name)
    os.replace(part,dest)
    print('Verified',dest.name,size,flush=True)
(ROOT/'logs/wan22-download.json').write_text(json.dumps({'status':'completed','sha256_verified':True}))
