"""Loopback-only, authenticated job bridge for n8n. One GPU job at a time."""
import json, secrets, subprocess, threading, uuid, time, os, shutil
import requests
import psutil
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from studio_config import ROOT, DATA, WORKSPACE
# Initialize only when serving. Imports/tests never read operator credentials.
TOKEN = None

def load_token():
    value=(ROOT/'private/worker-token.txt').read_text().strip()
    if len(value)<32:
        raise ValueError('Worker credential is missing or too short; run setup.ps1')
    return value

jobs={}
lock=threading.Lock()

def run_job(job_id, config=None):
    log=ROOT/'logs'/f'{job_id}.log'
    comfy=None; restore=False; hub=None; headers=None; previous_model=None
    try:
        # Wait for the local agent's submitting turn to finish before freeing its GPU.
        state_path=(DATA/'servicehub/servicehub.lock')
        if state_path.exists():
            state=json.loads(state_path.read_text());hub=f"http://127.0.0.1:{state['port']}"
            headers={'Authorization':'Bearer '+state['token']}
            try:
                r=requests.get(hub+'/llm-router/v1/inference-servers',headers=headers,timeout=5);r.raise_for_status()
            except requests.ConnectionError:hub=None
            if hub:
                restore=any(s['role']=='chat' and s['state']=='ready' for s in r.json())
                previous_model=next((s['model_id'] for s in r.json() if s['role']=='chat'),None)
                if restore:
                    time.sleep(10)
                    r=requests.get(hub+'/app/runtime/sandbox-token',headers=headers,timeout=10);r.raise_for_status()
                    agent_headers={'Authorization':'Bearer '+r.json()['token']}
                    for _ in range(60):
                        r=requests.get('http://127.0.0.1:8787/opencode/session/status',headers=agent_headers,timeout=10);r.raise_for_status()
                        if not any(s.get('type')=='busy' for s in r.json().values()):break
                        time.sleep(2)
                    else:raise RuntimeError('SuperClaw is busy; retry after current tasks finish')
                    r=requests.delete(hub+'/llm-router/v1/model-selections/tier',headers=headers,timeout=30);r.raise_for_status()
                    for _ in range(30):
                        r=requests.get(hub+'/llm-router/v1/inference-servers',headers=headers,timeout=5);r.raise_for_status()
                        if not any(s['state'] in ('ready','starting') for s in r.json()):break
                        time.sleep(1)
                    else:raise RuntimeError('Local model did not release GPU')
        import socket
        with socket.socket() as probe:
            if probe.connect_ex(('127.0.0.1',8188)) == 0:
                raise RuntimeError('Port 8188 is already occupied; stop the existing ComfyUI instance')
        env=os.environ.copy();env.update(HF_HOME=str(ROOT/'cache/huggingface'),TORCH_HOME=str(ROOT/'cache/torch'),TEMP=str(ROOT/'temp'),TMP=str(ROOT/'temp'))
        with (ROOT/'logs/comfy-job.log').open('w') as cf:
            comfy=subprocess.Popen([str(ROOT/'venv/Scripts/python.exe'),'main.py','--listen','127.0.0.1','--port','8188','--lowvram','--reserve-vram','1.5','--disable-auto-launch'],cwd=ROOT/'ComfyUI',env=env,stdout=cf,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
            for _ in range(120):
                if comfy.poll() is not None:raise RuntimeError('ComfyUI startup failed; see comfy-job.log')
                try:
                    if requests.get('http://127.0.0.1:8188/system_stats',timeout=2).ok:break
                except requests.ConnectionError:pass
                time.sleep(1)
            else:raise RuntimeError('ComfyUI startup timed out')
            with log.open('w') as f:
                args=[str(ROOT/'venv/Scripts/python.exe'),str(ROOT/'render.py')]
                if config:args.append(str(config))
                p=subprocess.run(args,env=env,stdout=f,stderr=subprocess.STDOUT,timeout=7200)
            jobs[job_id].update(status='restoring',exit_code=p.returncode,log=str(log))
            if p.returncode==0:
                video=Path(log.read_text().strip().splitlines()[-1])
                delivery=(WORKSPACE/'video-studio')/job_id
                delivery.mkdir(parents=True,exist_ok=False)
                for name in (video.name,'captions.srt','report.json'):
                    source=video.parent/name
                    if source.exists():shutil.copy2(source,delivery/name)
                jobs[job_id].update(video=str(delivery/video.name),source_video=str(video))
    except Exception as e:
        jobs[job_id].update(status='restoring',error=str(e))
    finally:
        try:
            if comfy and comfy.poll() is None:
                children=psutil.Process(comfy.pid).children(recursive=True)
                for child in children:
                    try:child.terminate()
                    except psutil.NoSuchProcess:pass
                comfy.terminate();comfy.wait(timeout=30)
                _,alive=psutil.wait_procs(children,timeout=15)
                for child in alive:child.kill()
        except Exception as e:jobs[job_id]['cleanup_error']=str(e)
        if restore and hub:
            try:
                requests.put(hub+'/llm-router/v1/model-selections/tier',headers=headers,json={'tier':previous_model},timeout=30).raise_for_status()
                for _ in range(120):
                    r=requests.get(hub+'/llm-router/v1/inference-servers',headers=headers,timeout=5);r.raise_for_status()
                    if any(s['role']=='chat' and s['state']=='ready' and s['model_id']==previous_model for s in r.json()):
                        jobs[job_id]['local_model_restored']=True
                        break
                    time.sleep(1)
                else:raise RuntimeError('Model restoration did not become ready within 120 seconds')
            except Exception as e:jobs[job_id]['restore_error']=str(e)
        if jobs[job_id]['status']=='restoring':
            if 'error' in jobs[job_id] or jobs[job_id].get('exit_code')!=0:
                jobs[job_id]['status']='failed'
            else:
                jobs[job_id]['status']='completed_with_warning' if any(k in jobs[job_id] for k in ('restore_error','cleanup_error')) else 'completed'
        (ROOT/'logs'/f'{job_id}-result.json').write_text(json.dumps(jobs[job_id],indent=2))

class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(15)
    def log_message(self,*args): pass
    def reply(self,code,value):
        data=json.dumps(value).encode();self.send_response(code);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
    def allowed(self):
        if TOKEN is None or not secrets.compare_digest(self.headers.get('Authorization',''),'Bearer '+TOKEN):
            self.reply(401,{'error':'unauthorized'});return False
        return True
    def do_GET(self):
        if self.path=='/health':return self.reply(200,{'status':'ok'})
        if not self.allowed():return
        if not self.path.startswith('/jobs/'):return self.reply(404,{'error':'not found'})
        job_id=self.path.removeprefix('/jobs/')
        result=jobs.get(job_id)
        if result is None:
            try:
                canonical=str(uuid.UUID(job_id))
                result=json.loads((ROOT/'logs'/f'{canonical}-result.json').read_text())
            except (ValueError,OSError):pass
        self.reply(200 if result else 404,result or {'error':'not found'})
    def do_POST(self):
        if not self.allowed():return
        if self.path!='/jobs':return self.reply(404,{'error':'not found'})
        try:
            length=int(self.headers.get('Content-Length','0'))
            if length<0:raise ValueError()
            if length>20000:return self.reply(413,{'error':'Request too large'})
            body=json.loads(self.rfile.read(length)) if length else {}
            model=body.get('model','wan21-t2v-1.3b')
            if model not in ('wan21-t2v-1.3b','wan22-i2v-q4'):raise ValueError()
            if model=='wan22-i2v-q4':
                image=body.get('image','')
                if not isinstance(image,str) or not image or '/' in image or '\\' in image or ':' in image:raise ValueError()
                image_path=(ROOT/'ComfyUI/input'/image).resolve()
                if not image_path.is_relative_to((ROOT/'ComfyUI/input').resolve()) or not image_path.is_file() or image_path.suffix.lower() not in ('.png','.jpg','.jpeg','.webp'):raise ValueError()
            scenes=body.get('scenes')
            if scenes is not None:
                if not isinstance(scenes,list) or not 1<=len(scenes)<=6:raise ValueError()
                for s in scenes:
                    if not isinstance(s,dict) or any(not isinstance(s.get(k),str) or not 1<=len(s[k])<=2000 for k in ('prompt','narration')):raise ValueError()
        except (ValueError,TypeError,AttributeError):return self.reply(400,{'error':'Supply a supported model and 1-6 prompt/narration scenes. Wan22 requires an existing image filename in ComfyUI/input.'})
        with lock:
            if any(j['status'] in ('running','restoring') for j in jobs.values()):return self.reply(409,{'error':'GPU busy'})
            job_id=str(uuid.uuid4());jobs[job_id]={'id':job_id,'status':'running','preset':'robot-garden-smoke-test'}
            config=None
            if scenes is not None or model=='wan22-i2v-q4':
                config=ROOT/'logs'/f'{job_id}-input.json';config.write_text(json.dumps({k:v for k,v in body.items() if k in ('scenes','model','image')}))
                jobs[job_id]['preset']=model
            threading.Thread(target=run_job,args=(job_id,config),daemon=True).start()
        self.reply(202,jobs[job_id])

if __name__ == '__main__':
    for folder in ('logs','temp','outputs'):(ROOT/folder).mkdir(parents=True,exist_ok=True)
    TOKEN=load_token()
    ThreadingHTTPServer(('127.0.0.1',8190),Handler).serve_forever()
