"""Local production smoke test; all outputs and models remain on D:."""
import json, time, uuid, subprocess, sys
from pathlib import Path
import requests
import soundfile as sf
import imageio_ffmpeg
from kokoro_onnx import Kokoro

from studio_config import ROOT, KOKORO
OUT = ROOT / 'outputs' / time.strftime('%Y%m%d-%H%M%S')
OUT.mkdir(parents=True, exist_ok=True)
BASE = 'http://127.0.0.1:8188'
config=json.loads(Path(sys.argv[1]).read_text()) if len(sys.argv)>1 else {}
MODEL=config.get('model','wan21-t2v-1.3b')
WAN22=MODEL=='wan22-i2v-q4'
WIDTH,HEIGHT,FRAMES=(768,480,81) if WAN22 else (512,320,33)

def node(kind, **inputs):
    return {'class_type': kind, 'inputs': inputs}

def render(prompt, seed, index):
    graph = {
        '1': node('UNETLoader', unet_name='wan2.1_t2v_1.3B_fp16.safetensors', weight_dtype='default'),
        '2': node('CLIPLoader', clip_name='umt5_xxl_fp8_e4m3fn_scaled.safetensors', type='wan', device='default'),
        '3': node('VAELoader', vae_name='wan_2.1_vae.safetensors'),
        '4': node('CLIPTextEncode', text=prompt, clip=['2',0]),
        '5': node('CLIPTextEncode', text='blurry, distorted, text, watermark, static, low quality', clip=['2',0]),
        '6': node('EmptyHunyuanLatentVideo', width=512, height=320, length=33, batch_size=1),
        '7': node('ModelSamplingSD3', model=['1',0], shift=8.0),
        '8': node('KSampler', model=['7',0], positive=['4',0], negative=['5',0], latent_image=['6',0], seed=seed, steps=20, cfg=6.0, sampler_name='uni_pc', scheduler='simple', denoise=1.0),
        '9': node('VAEDecodeTiled', samples=['8',0], vae=['3',0], tile_size=256, overlap=64, temporal_size=16, temporal_overlap=4),
        '10': node('SaveWEBM', images=['9',0], filename_prefix=f'studio/{OUT.name}-shot{index}', codec='vp9', fps=16.0, crf=20.0),
    }
    if WAN22:
        graph.update({
            '1':node('UnetLoaderGGUF',unet_name=str(Path('wan22/HighNoise/Wan2.2-I2V-A14B-HighNoise-Q4_K_M.gguf'))),
            '11':node('UnetLoaderGGUF',unet_name=str(Path('wan22/LowNoise/Wan2.2-I2V-A14B-LowNoise-Q4_K_M.gguf'))),
            '12':node('LoadImage',image=config['image']),
            '6':node('WanImageToVideo',positive=['4',0],negative=['5',0],vae=['3',0],start_image=['12',0],width=WIDTH,height=HEIGHT,length=FRAMES,batch_size=1),
            '7':node('ModelSamplingSD3',model=['1',0],shift=5.0),
            '13':node('ModelSamplingSD3',model=['11',0],shift=5.0),
            '8':node('KSamplerAdvanced',model=['7',0],positive=['6',0],negative=['6',1],latent_image=['6',2],add_noise='enable',noise_seed=seed,steps=20,cfg=3.5,sampler_name='euler',scheduler='simple',start_at_step=0,end_at_step=10,return_with_leftover_noise='enable'),
            '14':node('KSamplerAdvanced',model=['13',0],positive=['6',0],negative=['6',1],latent_image=['8',0],add_noise='disable',noise_seed=seed,steps=20,cfg=3.5,sampler_name='euler',scheduler='simple',start_at_step=10,end_at_step=20,return_with_leftover_noise='disable'),
            '9':node('VAEDecodeTiled',samples=['14',0],vae=['3',0],tile_size=256,overlap=64,temporal_size=16,temporal_overlap=4),
        })
    (OUT/f'shot-{index}-workflow.json').write_text(json.dumps(graph, indent=2))
    start=time.monotonic()
    r=requests.post(BASE+'/prompt', json={'prompt':graph, 'client_id':str(uuid.uuid4())},timeout=30)
    if not r.ok: raise RuntimeError(r.text)
    pid=r.json()['prompt_id']
    while time.monotonic()-start<6900:
        h=requests.get(BASE+'/history/'+pid,timeout=30).json().get(pid)
        if h:
            (OUT/f'shot-{index}-history.json').write_text(json.dumps(h,indent=2))
            if h.get('status',{}).get('status_str')=='error': raise RuntimeError('Comfy render failed; see history')
            for output in h['outputs'].values():
                for key in ('images','videos','gifs'):
                    for f in output.get(key,[]):
                        p=ROOT/'ComfyUI'/'output'/f.get('subfolder','')/f['filename']
                        if p.exists(): return p, round(time.monotonic()-start,2)
        time.sleep(5)
    raise TimeoutError('Render exceeded 115 minutes')

shots=[('A tiny friendly red robot waters a sunflower in a sunny garden, cinematic stop motion clay animation, gentle camera dolly, vivid colors.', 'A little curiosity can grow into something wonderful.'),
       ('A sunflower gently opens its golden petals in a sunny miniature garden, cinematic stop motion clay animation, soft breeze, close up.', 'One small idea. A little care. And a world of possibilities.')]
if config.get('scenes'):
    shots=[(s['prompt'],s['narration']) for s in config['scenes']]
report=[]
for i,(prompt,narration) in enumerate(shots):
    clip,seconds=render(prompt,42+i,i)
    report.append({'clip':str(clip),'render_seconds':seconds,'narration':narration})
    (OUT/'progress.json').write_text(json.dumps(report,indent=2))
requests.post(BASE+'/free',json={'unload_models':True,'free_memory':True},timeout=30).raise_for_status()
voice=Kokoro(str(KOKORO/'kokoro-v1.0.onnx'),str(KOKORO/'voices-v1.0.bin'))
ff=imageio_ffmpeg.get_ffmpeg_exe()
parts=[]; subtitles=[]; elapsed=0.0
def srt_time(seconds):
    ms=round(seconds*1000)
    hours,ms=divmod(ms,3600000);minutes,ms=divmod(ms,60000);secs,ms=divmod(ms,1000)
    return f'{hours:02}:{minutes:02}:{secs:02},{ms:03}'
for i,r in enumerate(report):
    audio,sr=voice.create(r['narration'],voice='af_heart',speed=0.95,lang='en-us')
    wav=OUT/f'voice-{i}.wav'; sf.write(wav,audio,sr)
    duration=len(audio)/sr+0.5
    if WAN22:duration=max(duration,FRAMES/16)
    part=OUT/f'part-{i}.mp4'
    subprocess.run([ff,'-y','-stream_loop','-1','-i',r['clip'],'-i',str(wav),'-t',str(duration),'-map','0:v:0','-map','1:a:0','-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac','-af','apad',str(part)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    parts.append(part); r['audio_seconds']=len(audio)/sr;r['output_seconds']=duration
    subtitles.append(f"{i+1}\n{srt_time(elapsed)} --> {srt_time(elapsed+len(audio)/sr)}\n{r['narration']}\n")
    elapsed+=duration
listing=OUT/'concat.txt'; listing.write_text(''.join("file '"+p.as_posix()+"'\n" for p in parts))
final=OUT/'garden-demo.mp4'
subprocess.run([ff,'-y','-f','concat','-safe','0','-i',str(listing),'-c','copy','-movflags','+faststart',str(final)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
subprocess.run([ff,'-v','error','-i',str(final),'-f','null','-'],check=True)
(OUT/'captions.srt').write_text('\n'.join(subtitles),encoding='utf-8')
(OUT/'report.json').write_text(json.dumps({'video':str(final),'model':MODEL,'shots':report,'decode_verified':True,'estimated_duration_seconds':elapsed,'width':WIDTH,'height':HEIGHT,'fps':16,'frames_per_generated_shot':FRAMES,'short_clips_looped_to_narration':any(r['output_seconds']>FRAMES/16 for r in report)},indent=2))
print(str(final),flush=True)
