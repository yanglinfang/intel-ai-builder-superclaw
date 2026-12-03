"""Build a narrated walkthrough from real screenshots and a separately rendered Wan clip."""
import argparse
import os
import json
import math
import subprocess
import textwrap
from pathlib import Path

import imageio_ffmpeg
import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw, ImageFont
from kokoro_onnx import Kokoro

from studio_config import ROOT as STUDIO, KOKORO
ROOT = Path(os.environ['WALKTHROUGH_ROOT'])
A = ROOT / 'assets'
BUILD = ROOT / 'build'
BUILD.mkdir(parents=True,exist_ok=True)
W, H, FPS = 1920, 1080, 30
BG, PANEL, WHITE, MUTED, TEAL, AMBER = '#101B2B', '#1C2C40', '#F3F7FB', '#ADBDCF', '#6CE2CE', '#FFCD82'
FONT = Path('C:/Windows/Fonts')

def font(size, bold=False):
    return ImageFont.truetype(str(FONT / ('segoeuib.ttf' if bold else 'segoeui.ttf')), size)

def wrap(draw, text, f, width):
    lines, line = [], ''
    for word in text.split():
        candidate = (line + ' ' + word).strip()
        if line and draw.textlength(candidate, font=f) > width:
            lines.append(line); line = word
        else: line = candidate
    if line: lines.append(line)
    return lines

def text(draw, xy, value, size=32, color=WHITE, bold=False, width=None, spacing=1.28):
    f = font(size, bold)
    lines = wrap(draw, value, f, width) if width else value.split('\n')
    for i, line in enumerate(lines): draw.text((xy[0], xy[1] + i * size * spacing), line, fill=color, font=f)

def base(kicker, title, sub=''):
    im = Image.new('RGB', (W, H), BG); d = ImageDraw.Draw(im)
    d.rectangle((74, 68, 116, 75), fill=TEAL)
    text(d, (136, 51), kicker.upper(), 24, TEAL, True)
    text(d, (74, 110), title, 64, WHITE, True)
    if sub: text(d, (78, 204), sub, 29, MUTED, width=1760)
    text(d, (76, 1008), 'SUPERCLAW  /  LOCAL VIDEO STUDIO', 21, MUTED)
    return im

def fit(im, bounds):
    left, top, right, bottom = bounds
    ratio = min((right-left)/im.width, (bottom-top)/im.height)
    resized = im.resize((round(im.width*ratio), round(im.height*ratio)), Image.Resampling.LANCZOS)
    return resized, (round(left+(right-left-resized.width)/2), round(top+(bottom-top-resized.height)/2))

def screenshot(name, title, sub, source, crop, footer):
    im = base(name, title, sub); d = ImageDraw.Draw(im)
    src = Image.open(A/source).convert('RGB').crop(crop)
    pic, pos = fit(src, (92, 292, 1828, 902))
    d.rounded_rectangle((pos[0]-12,pos[1]-12,pos[0]+pic.width+12,pos[1]+pic.height+12),20,fill=PANEL)
    im.paste(pic,pos)
    text(d,(92,255),footer,21,MUTED,width=1740)
    target=BUILD/(name+'.png');im.save(target);return target

def arrow(d, start, end, color=TEAL):
    d.line((start,end),fill=color,width=5)
    x,y=end
    if abs(end[0]-start[0]) > abs(end[1]-start[1]):d.polygon([(x,y),(x-14,y-9),(x-14,y+9)],fill=color)
    else:d.polygon([(x,y),(x-9,y-14),(x+9,y-14)],fill=color)

def node(d, box, heading, detail, color=TEAL):
    d.rounded_rectangle(box,18,fill=PANEL,outline=color,width=2)
    text(d,(box[0]+20,box[1]+24),heading,31,WHITE,True,width=box[2]-box[0]-40)
    text(d,(box[0]+20,box[1]+77),detail,23,MUTED,width=box[2]-box[0]-40)

def diagrams():
    im=base('05 / THE PIPELINE','From an idea to a finished film','The starting artwork is cloud-generated. Animation, narration, and editing run on this PC.')
    d=ImageDraw.Draw(im)
    labels=[('SuperClaw','Bonsai plans the job'),('n8n + MCP','Published workflow'),('Local worker','Queue + GPU handoff'),('Wan 2.2','ComfyUI animation'),('Kokoro','Local voice-over'),('FFmpeg','Captions + MP4')]
    for i,(heading,detail) in enumerate(labels):
        x=65+i*300;node(d,(x,500,x+260,655),heading,detail)
        if i<5:arrow(d,(x+267,578),(x+292,578))
    node(d,(965,300,1225,445),'GPT Image','Cloud-created frame',AMBER)
    arrow(d,(1095,450),(1095,487),AMBER)
    text(d,(90,756),'ONE REQUEST  â†’  ONE JOB ID  â†’  A FILE IN YOUR WORKSPACE',33,TEAL,True)
    text(d,(90,832),'The assistant submits the task and returns. The renderer works asynchronously.',30,MUTED)
    im.save(BUILD/'pipeline.png')
    im=base('06 / SHARE THE GPU','One GPU. Take turns.','RTX 3080 Ti Â· 12 GB VRAM Â· 16 GB system RAM')
    d=ImageDraw.Draw(im)
    values=[('Bonsai','Plan + submit'),('Release VRAM','Unload local models'),('Wan renders','Two Q4_K_M experts'),('Bonsai returns','Chat + embeddings ready')]
    for i,(heading,detail) in enumerate(values):
        x=90+i*455;node(d,(x,405,x+370,595),heading,detail)
        if i<3:arrow(d,(x+383,500),(x+438,500))
    text(d,(90,719),'GPU inference is sequential, not simultaneous.',42,WHITE,True)
    text(d,(90,799),'This keeps a large local assistant and a large video model usable on the same machine.',31,MUTED,width=1700)
    im.save(BUILD/'gpu-sharing.png')

def intro():
    im=Image.new('RGB',(W,H),BG)
    src=Image.open(A/'aurora-gpt.png').convert('RGB')
    pic,pos=fit(src,(730,0,1920,1080));im.paste(pic,pos)
    d=ImageDraw.Draw(im);d.rectangle((0,0,720,H),fill=BG)
    text(d,(70,115),'FROM PROMPT TO ATMOSPHERE',24,TEAL,True)
    text(d,(66,231),'Turn a prompt\ninto\natmosphere.',76,WHITE,True,spacing=1.22)
    text(d,(72,590),'SuperClaw Ã— n8n Ã— Wan',33,MUTED)
    text(d,(72,738),'Soft motion. A fixed horizon.\nOne real local render.\nA workflow we can reuse.',31,WHITE,spacing=1.5)
    text(d,(770,1017),'STARTING FRAME Â· CREATED WITH GPT IMAGE',22,AMBER)
    im.save(BUILD/'intro.png')

def execution_card(job=None):
    evidence=json.loads((ROOT/'execution-evidence.json').read_text())
    im=base('07 / THE REAL RUN','This job was actually submitted','Execution evidence from the local agent and n8n, not a simulated interface.')
    d=ImageDraw.Draw(im)
    rows=[('AGENT','Bonsai 2.5 27B Â· local-only'),('TOOL','n8n-video â†’ execute_workflow'),('WORKFLOW','videoStudioDemo Â· production'),('MODEL','Wan 2.2 I2V A14B Â· Q4_K_M'),('INPUT','aurora-gpt.png')]
    if job:
        rows.append(('RUN','n8n execution #'+evidence['n8n_execution_id']+' Â· job '+job['id'][:8]))
        rows.append(('RESULT','Completed Â· 81 frames Â· local model restored'))
    else:rows.append(('REQUEST','Submitted once Â· asynchronous job'))
    for i,(label,value) in enumerate(rows):
        y=325+i*83
        text(d,(100,y),label,23,TEAL,True)
        text(d,(375,y-5),value,34,WHITE,True)
        d.line((100,y+62,1790,y+62),fill=PANEL,width=2)
    im.save(BUILD/'execution.png')

def finish_card(job=None):
    im=base('10 / THE FINISH','Keep the footage. Automate the polish.','For software demos, the real screen recording is your source of truth.')
    d=ImageDraw.Draw(im)
    for i,(a,b) in enumerate([('Record','Actual UI + rough explanation'),('Narrate','Kokoro speech, timed to the action'),('Polish','Captions, highlights, cuts, and export')]):
        x=90+i*610;node(d,(x,365,x+545,555),a,b)
        if i<2:arrow(d,(x+558,460),(x+590,460))
    text(d,(90,659),'Use Wan for creative shots. Preserve real UI for tutorials.',40,WHITE,True,width=1720)
    text(d,(90,761),'This film combines your screenshots, a pipeline diagram, local speech, and one real Wan animation.',30,MUTED,width=1720)
    if job:
        report=json.loads((Path(job['video']).parent/'report.json').read_text())
        sec=round(report['shots'][0]['render_seconds'])
        text(d,(90,875),f'THIS RENDER  {sec//60}m {sec%60:02}s  /  768 Ã— 480  /  5.06s of motion',28,TEAL,True)
    im.save(BUILD/'finish.png')

def live_capture():
    im=base('04 / CONNECTED IN PRACTICE','From the agent to the workflow','SuperClaw submits a job to the published n8n render workflow.')
    d=ImageDraw.Draw(im);source=Image.open(A/'setup-live.png').convert('RGB')
    text(d,(90,286),'SUPERCLAW Â· PREVIOUS SUBMISSION',24,TEAL,True)
    text(d,(1190,286),'n8n Â· WORKFLOW LAYOUT',24,TEAL,True)
    for crop,bounds in [((440,545,1405,894),(78,355,1110,790)),((2300,610,3140,910),(1178,375,1845,710))]:
        pic,pos=fit(source.crop(crop),bounds)
        d.rounded_rectangle((pos[0]-10,pos[1]-10,pos[0]+pic.width+10,pos[1]+pic.height+10),18,fill=PANEL)
        im.paste(pic,pos)
    arrow(d,(1124,555),(1165,555))
    text(d,(90,832),'The capture shows earlier activity. The new aurora run is verified separately.',27,MUTED)
    im.save(BUILD/'04-agent.png')

def motion_card():
    im=base('08 / DESIGN FOR STABILITY','Make the motion forgiving.','Broad aurora motion lets slowly changing shapes feel natural.')
    d=ImageDraw.Draw(im)
    for i,(a,b) in enumerate([('Soft sky','Slow aurora and mist; no sparkling detail'),('Fixed horizon','Original mountain foreground held still'),('Gentle finish','Five-frame exposure smoothing')]):
        x=90+i*610;node(d,(x,385,x+545,585),a,b)
    text(d,(90,704),'WAN-ANIMATED SKY + FIXED FOREGROUND + EXPOSURE SMOOTHING',31,TEAL,True)
    text(d,(90,797),'The final shot combines Wanâ€™s animated sky with a fixed image foreground.',30,MUTED,width=1720)
    im.save(BUILD/'motion.png')

SCENES=[
 ('intro','intro.png',['From a prompt to an atmosphere. Here is how SuperClaw runs a local video workflow.']),
 ('routing','01-local.png',['First, SuperClaw runs Bonsai twenty seven B locally through llama C P P.','The language model plans the task and calls tools.']),
 ('mcp','02-mcp.png',['Next, connect n eight n through M C P.','That gives the assistant access to the workflows we publish.']),
 ('workflows','03-workflows.png',['We publish two workflows. One submits a render; the other checks its status.','The render returns a job I D, so the assistant can finish its turn.']),
 ('agent','04-agent.png',['SuperClaw confirms the job, while n eight n shows the render workflow.','The webhook hands the request to our local video worker.']),
 ('pipeline','pipeline.png',['GPT Image created the aurora in the cloud.','After that, our local pipeline handles the animation, voice, and final video.']),
 ('gpu','gpu-sharing.png',['There is only one twelve gigabyte G P U.','The worker unloads Bonsai, lets Wan render, then restores the assistant.']),
 ('execution','execution.png',['This is a real tool call from the local agent through n eight n.','It submitted Wan two point two, with our new image and a gentle motion prompt.']),
 ('motion','motion.png',['This time, we chose soft aurora instead of a moving object.','A fixed foreground and gentle exposure smoothing make the final shot calmer.']),
 ('result',None,['Here is the locally animated result.']),
 ('finish','finish.png',['Kokoro supplies the local voice. F F mpeg adds captions and assembles the film.','For software demos, keep the real screen footage and use the same finishing tools.']),
]

def make_assets():
    intro();diagrams();execution_card();finish_card();live_capture();motion_card()
    screenshot('01-local','Start with a local assistant','Bonsai 2.5 27B Â· llama.cpp Â· CUDA','setup-3.png',(590,185,1696,700),'Supplied screenshot Â· local model routing configuration')
    screenshot('02-mcp','Give the assistant a workflow connection','Local endpoint: http://localhost:5678/mcp-server/http','setup-2.png',(578,180,1720,585),'Supplied screenshot Â· n8n-video and browser MCP connections')
    screenshot('03-workflows','Publish two small workflows','videoStudioDemo submits the job Â· videoStudioStatus checks it','setup-1.png',(360,78,2106,620),'Supplied screenshot Â· both workflows are published')
    voice=Kokoro(str(KOKORO/'kokoro-v1.0.onnx'),str(KOKORO/'voices-v1.0.bin'))
    manifest=[]
    for name,picture,sentences in SCENES:
        wav=BUILD/(name+'.wav');meta=BUILD/(name+'-voice.json')
        if wav.exists() and meta.exists():
            cached=json.loads(meta.read_text())
            if [c['text'] for c in cached['captions']]==sentences:manifest.append(cached);continue
        pieces=[np.zeros(9600,dtype=np.float32)];cursor=.4;captions=[];sr=24000
        for sentence in sentences:
            audio,sr=voice.create(sentence,voice='af_heart',speed=1.0,lang='en-us')
            assert sr==24000
            pieces.append(audio);end=cursor+len(audio)/sr
            captions.append({'start':cursor,'end':end,'text':sentence})
            pieces.append(np.zeros(4320,dtype=np.float32));cursor=end+.18
        duration=max(cursor+.5,5.0625 if name=='result' else 0)
        duration=math.ceil(duration*FPS)/FPS
        samples=np.concatenate(pieces);samples=np.pad(samples,(0,max(0,round(duration*sr)-len(samples))))
        sf.write(wav,samples,sr)
        record={'name':name,'image':picture,'duration':duration,'captions':captions,'wav':str(wav)}
        meta.write_text(json.dumps(record,indent=2));manifest.append(record)
        print(name,round(duration,2),'seconds',flush=True)
    (ROOT/'timeline.json').write_text(json.dumps(manifest,indent=2))

def stamp(t,srt=False):
    ticks=round(t*(1000 if srt else 100));unit=1000 if srt else 100
    sec,frac=divmod(ticks,unit);hour,sec=divmod(sec,3600);minute,sec=divmod(sec,60)
    return f'{hour:02}:{minute:02}:{sec:02},{frac:03}' if srt else f'{hour}:{minute:02}:{sec:02}.{frac:02}'

def encode_part(scene, clip=None):
    ff=imageio_ffmpeg.get_ffmpeg_exe();name=scene['name'];duration=scene['duration'];out=BUILD/(name+'.mkv')
    source=Path(clip) if name=='result' else BUILD/scene['image']
    if out.exists() and out.stat().st_mtime >= max(source.stat().st_mtime,Path(scene['wav']).stat().st_mtime):return out
    if name=='result':
        args=['-i',str(source),'-i',scene['wav']]
        vf='scale=1600:1000:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color=0x101b2b,fps=30,tpad=stop_mode=clone:stop_duration=0.1'
    else:
        args=['-loop','1','-framerate',str(FPS),'-i',str(source),'-i',scene['wav']]
        vf=f'fade=t=in:st=0:d=0.18,fade=t=out:st={max(0,duration-.18)}:d=0.18'
    subprocess.run([ff,'-y','-v','error',*args,'-t',str(duration),'-vf',vf,'-map','0:v:0','-map','1:a:0','-c:v','libx264','-preset','fast','-crf','19','-pix_fmt','yuv420p','-r',str(FPS),'-c:a','pcm_s16le','-ar','48000','-ac','2',str(out)],check=True)
    print('Encoded',name,flush=True);return out

def finish_atmosphere(raw_clip, output=None):
    ff=imageio_ffmpeg.get_ffmpeg_exe()
    original=Image.open(A/'aurora-gpt.png').convert('RGBA').resize((768,480),Image.Resampling.LANCZOS)
    ramp=np.clip((np.arange(480,dtype=float)-350)/50,0,1);ramp=ramp*ramp*(3-2*ramp)
    alpha=np.repeat((ramp[:,None]*255).astype(np.uint8),768,axis=1)
    original.putalpha(Image.fromarray(alpha));overlay=BUILD/'fixed-foreground.png';original.save(overlay)
    finished=Path(output) if output else ROOT/'aurora-finished.mp4'
    subprocess.run([ff,'-y','-v','error','-i',str(raw_clip),'-loop','1','-framerate','16','-i',str(overlay),'-filter_complex','[0:v]deflicker=size=5:mode=am,format=rgba[sky];[sky][1:v]overlay=0:0:shortest=1:format=auto,format=yuv420p[v]','-map','[v]','-an','-frames:v','81','-fps_mode','passthrough','-c:v','libx264','-crf','17','-movflags','+faststart',str(finished)],check=True)
    return finished

def build_film(job_id):
    job=json.loads(((STUDIO/'logs')/(job_id+'-result.json')).read_text())
    assert job['status']=='completed' and job.get('local_model_restored'),job
    execution_card(job);finish_card(job)
    report=json.loads((Path(job['video']).parent/'report.json').read_text());clip=report['shots'][0]['clip']
    source_reader=imageio_ffmpeg.read_frames(clip,output_params=['-fps_mode','passthrough'])
    source_meta=next(source_reader);sw,sh=source_meta['size'];count=0
    for index,raw in enumerate(source_reader):
        if index in (0,40,80):Image.frombytes('RGB',(sw,sh),raw).save(ROOT/f'wan-frame-{index:03}.png')
        count+=1
    assert count==81,(count,source_meta)
    clip=finish_atmosphere(clip)
    ff=imageio_ffmpeg.get_ffmpeg_exe();timeline=json.loads((ROOT/'timeline.json').read_text())
    parts=[];captions=[];elapsed=0
    for idx,scene in enumerate(timeline):
        name=scene['name'];duration=scene['duration'];out=encode_part(scene,clip)
        for cap in scene['captions']:
            display=cap['text']
            for spoken,written in [('n eight n','n8n'),('M C P','MCP'),('G P U','GPU'),('llama C P P','llama.cpp'),('F F mpeg','FFmpeg'),('job I D','job ID'),('twenty seven B','27B'),('Wan two point two','Wan 2.2')]:display=display.replace(spoken,written)
            captions.append({**cap,'text':display,'start':elapsed+cap['start'],'end':elapsed+cap['end']})
        scene['start']=elapsed;elapsed+=duration;parts.append(out)
    (ROOT/'timeline.json').write_text(json.dumps(timeline,indent=2))
    srt='\n\n'.join(f"{i+1}\n{stamp(c['start'],True)} --> {stamp(c['end'],True)}\n"+'\n'.join(textwrap.wrap(c['text'],width=66)) for i,c in enumerate(captions))+'\n'
    (ROOT/'walkthrough.srt').write_text(srt,encoding='utf-8')
    header='[Script Info]\nScriptType: v4.00+\nPlayResX: 1920\nPlayResY: 1080\nWrapStyle: 0\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\nStyle: Default,Segoe UI,38,&H00FFFFFF,&H000000FF,&H002B1B10,&H002B1B10,0,0,0,0,100,100,0,0,3,10,0,2,130,130,82,1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n'
    lines=[]
    for c in captions:
        value='\\N'.join(textwrap.wrap(c['text'],width=82)).replace('{','').replace('}','')
        lines.append(f"Dialogue: 0,{stamp(c['start'])},{stamp(c['end'])},Default,,0,0,0,,{value}")
    (ROOT/'walkthrough.ass').write_text(header+'\n'.join(lines),encoding='utf-8')
    listing=BUILD/'concat.txt';listing.write_text(''.join("file '"+p.as_posix()+"'\n" for p in parts))
    master=BUILD/'master.mkv';clean=ROOT/'superclaw-video-studio-clean.mp4';final=ROOT/'superclaw-video-studio.mp4'
    subprocess.run([ff,'-y','-v','error','-f','concat','-safe','0','-i',str(listing),'-c','copy',str(master)],check=True)
    audio=['-af','aformat=channel_layouts=mono,loudnorm=I=-16:TP=-2:LRA=11','-c:a','aac','-ar','44100','-ac','1','-b:a','160k','-disposition:a:0','default','-metadata:s:a:0','language=eng','-metadata:s:a:0','handler_name=English voice-over']
    subprocess.run([ff,'-y','-v','error','-i',str(master),'-c:v','copy',*audio,'-movflags','+faststart',str(clean)],check=True)
    subprocess.run([ff,'-y','-v','error','-i',str(master),'-vf','ass=walkthrough.ass','-c:v','libx264','-preset','fast','-crf','19','-pix_fmt','yuv420p',*audio,'-movflags','+faststart',str(final)],cwd=ROOT,check=True)
    subprocess.run([ff,'-v','error','-i',str(final),'-f','null','-'],check=True)
    metadata=next(imageio_ffmpeg.read_frames(str(final)))
    scene_start={s['name']:s['start'] for s in timeline}
    for name,time in [('opening',2),('routing',scene_start['routing']+2),('agent',scene_start['agent']+2),('pipeline',scene_start['pipeline']+2),('motion',scene_start['motion']+2),('result',scene_start['result']+2),('finish',scene_start['finish']+2)]:
        subprocess.run([ff,'-y','-v','error','-ss',str(time),'-i',str(final),'-frames:v','1',str(ROOT/f'preview-{name}.png')],check=True)
    (ROOT/'production-report.json').write_text(json.dumps({'job_id':job_id,'video':str(final),'metadata':metadata,'planned_duration':elapsed,'wan_render_seconds':report['shots'][0]['render_seconds'],'wan_unique_motion_seconds':81/16,'local_model_restored':job['local_model_restored'],'full_decode_passed':True,'image_generation':'Built-in GPT image tool; cloud-generated starting artwork','video_generation':'Local Wan 2.2 I2V A14B Q4_K_M','voice':'Local Kokoro af_heart, CPU','assembly':'FFmpeg; 1080p/30fps presentation export; native Wan clip is 768x480/16fps','screenshots':'User supplied; previous discovery screenshot replaced by new submission/workflow capture, cropped into two readable panels. Capture contains earlier executions; current render evidence is shown separately.','post_processing':'Wan sky receives five-frame arithmetic-mean exposure deflicker. Original image foreground is composited with a smooth alpha ramp from y=350 to 400 at native 768x480; rows 400 onward are held fixed. No optical-flow interpolation or looping.','note':'A narrated screenshot walkthrough, not a continuous live screen recording. Final animation is a composite, not raw model output.'},indent=2))
    print(str(final),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--prepare',action='store_true');p.add_argument('--preencode',action='store_true');p.add_argument('--job');args=p.parse_args()
    if args.prepare:make_assets()
    if args.preencode:
        for scene in json.loads((ROOT/'timeline.json').read_text()):
            if scene['name'] not in ('execution','result','finish'):encode_part(scene)
    if args.job:build_film(args.job)
