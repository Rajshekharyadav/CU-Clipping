from pathlib import Path
from urllib.parse import urlparse
import json
import uuid
import threading
import shutil
import time
import subprocess
import math
from contextlib import contextmanager
import ytdl
import yt_dlp
from fastapi import HTTPException

SOURCE_HEIGHTS=(720,1080,1440,2160)
DEFAULT_SOURCE_HEIGHT=1080
def source_height(value):
    """Validated source download cap. Anything unknown falls back to 1080p."""
    try:h=int(value)
    except (TypeError,ValueError):return DEFAULT_SOURCE_HEIGHT
    return h if h in SOURCE_HEIGHTS else DEFAULT_SOURCE_HEIGHT
def source_format(h):
    """yt-dlp format for a source up to h pixels tall. YouTube serves H.264 only up to 1080p; above that it is VP9/AV1."""
    h=source_height(h)
    if h>1080:return f'bv*[height<={h}]+ba/b[height<={h}]/b'
    return f'bv*[height<={h}][vcodec^=avc1]+ba[ext=m4a]/b[height<={h}][ext=mp4]/bv*[height<={h}]+ba/b[height<={h}]/b'
def quality_label(h):return '4K' if h>=2160 else f'{h}p'
from highlights import rank
import smart
from previews import prepare
from fastapi.responses import FileResponse

def allowed(url):
    parsed=urlparse(url);host=(parsed.hostname or '').lower()
    return parsed.scheme in ('http','https') and not parsed.username and not parsed.password and (host in ('youtu.be','youtube.com','www.youtube.com','m.youtube.com','twitch.tv','www.twitch.tv','clips.twitch.tv','kick.com','www.kick.com')) and parsed.port in (None,80,443)

def attach(app,DATA,state,probe):
    lock=threading.Lock()
    downloads_lock=threading.Lock()
    downloads={}
    @contextmanager
    def one_download(url,height):
        # Concurrent requests for the same source share the first completed download.
        key=(url,height)
        with downloads_lock:
            entry=downloads.setdefault(key,{'lock':threading.Lock(),'users':0})
            entry['users']+=1
        try:
            with entry['lock']:yield
        finally:
            with downloads_lock:
                entry['users']-=1
                if not entry['users']:downloads.pop(key,None)
    def save(job,record):
        with lock:
            record={**state.get(job,{}),**record}
            state[job]=record
            temp=DATA/(job+'.state.tmp');temp.write_text(json.dumps(record),encoding='utf-8');temp.replace(DATA/(job+'.state.json'))
    # Completed work survives a restart; active work reports interruption.
    for f in DATA.glob('*.state.json'):
        try:
            record=json.loads(f.read_text(encoding='utf-8'));job=f.name.split('.')[0]
            if record.get('status') in ('running','queued'):
                if record.get('kind') in ('export','reedit') and (record.get('recovery_settings') or record.get('recovery_items')):
                    record.update(status='interrupted',error='Studio restarted during export. Retry to resume.')
                else:record.update(status='error',error='Studio restarted during processing. Please retry.')
            state[job]=record
        except (ValueError,OSError):pass
    def source_path(id):
        if not id or not id.isalnum():raise HTTPException(400,'Upload or import a video first.')
        p=DATA/(id+'.mp4')
        if not p.exists():raise HTTPException(404,'Source video is unavailable.')
        return p
    def download(url,job,height=DEFAULT_SOURCE_HEIGHT):
        height=source_height(height)
        with one_download(url,height):
            return download_once(url,job,height)

    def download_once(url,job,height):
        # Reuse only this app's own import cache, and only if it was fetched at this quality or better (old caches were 720p).
        for f in DATA.glob('*.request.json'):
            try:
                rec=json.loads(f.read_text())
                if rec.get('url')==url and rec.get('height',720)>=height:
                    cached=DATA/(f.name.split('.')[0]+'.mp4')
                    if cached.exists():probe(cached);return cached.stem,cached
            except (OSError,ValueError,subprocess.SubprocessError):pass
        directory=DATA/job;directory.mkdir(exist_ok=True)
        target=DATA/(job+'.mp4')
        def progress(event):
            if event.get('status')=='downloading':
                got=event.get('downloaded_bytes',0);total=event.get('total_bytes') or event.get('total_bytes_estimate') or 0
                msg=f'Downloading {quality_label(height)}: {got/1048576:.1f} MB'+(f' / {total/1048576:.1f} MB' if total else '')
                state[job].update(message=msg,stage=msg,progress=min(.3,got/total*.3) if total else .1)
            elif event.get('status')=='finished':state[job].update(message='Merging source video',stage='Merging source video')
        options={'noplaylist':True,'format':source_format(height),
                 'outtmpl':str(directory/'source.%(ext)s'),'merge_output_format':'mp4','socket_timeout':15,'retries':2,'fragment_retries':2,
                 'extractor_retries':1,'concurrent_fragment_downloads':8,'progress_hooks':[progress],'quiet':True,'no_warnings':True}
        with ytdl.YDL(options) as downloader:downloader.download([url])
        # Prefer yt-dlp's merged output over any leftover separate stream files.
        src=next((directory/('source'+ext) for ext in ('.mp4','.mkv','.webm') if (directory/('source'+ext)).is_file()),None)
        if src is None:raise RuntimeError('Download produced no playable file. Upload the original MP4 instead.')
        if src.suffix=='.mp4':shutil.move(str(src),str(target))
        else:
            # VP9/AV1 (4K) usually arrives as mkv/webm: remux without re-encoding first (fast, lossless); re-encode only if that fails.
            result=subprocess.run(['ffmpeg','-y','-v','error','-i',str(src),'-c','copy','-movflags','+faststart',str(target)],capture_output=True,text=True,timeout=3600)
            if result.returncode:
                target.unlink(missing_ok=True)
                result=subprocess.run(['ffmpeg','-y','-v','error','-i',str(src),'-c:v','libx264','-preset','fast','-crf','22','-c:a','aac','-movflags','+faststart',str(target)],capture_output=True,text=True,timeout=3600)
                if result.returncode:raise RuntimeError(result.stderr[-500:])
        probe(target)
        (DATA/(job+'.request.json')).write_text(json.dumps({'url':url,'height':height}),encoding='utf-8')
        return job,target

    def new_source(body):
        url=str(body.get('url','')).strip()
        if url:
            try:valid=allowed(url)
            except ValueError:valid=False
            if not valid:raise HTTPException(400,'Paste a full YouTube, Twitch or Kick video URL.')
            return url,None
        id=str(body.get('id',''));return '',source_path(id)

    app.neon={'download':download,'save':save,'new_source':new_source}

    @app.get('/healthz')
    def health():return {'ok':True,'engine':'standalone','peakcut_required':False}

    @app.post('/link')
    def import_link(body:dict):
        url,_=new_source(body)
        if not url:raise HTTPException(400,'Paste a video link.')
        height=source_height(body.get('source_height'))
        job=uuid.uuid4().hex;save(job,{'status':'running','stage':'Import starting','message':'Getting preview frames; download runs in background','preview_status':'loading','url':url})
        def preview_work():
            try:prepare(url,job,DATA,probe,lambda fields:save(job,fields))
            except Exception as error:save(job,{'preview_status':'unavailable','preview_error':'Early frames unavailable; full download continues. '+str(error)[-150:]})
        threading.Thread(target=preview_work,daemon=True).start()
        def work():
            try:
                id,p=download(url,job,height);save(job,{'status':'done','id':id,**probe(p)})
            except Exception as error:save(job,{'status':'error','error':'Import failed. Try the original MP4. '+str(error)[-500:]})
        threading.Thread(target=work,daemon=True).start();return {'job':job}

    @app.get('/preview/{job}/{index}')
    def preview_file(job:str,index:int):
        if not job.isalnum() or not 0<=index<4:raise HTTPException(404)
        p=DATA/(job+'-preview')/(str(index)+'.jpg')
        if not p.exists():raise HTTPException(404)
        return FileResponse(p,media_type='image/jpeg')

    @app.post('/analyze')
    def analyze(body:dict):
        url,src=new_source(body);b_lang=body.get('language') or None
        try:count=max(1,min(12,int(body.get('count',4))));length=max(5,min(120,float(body.get('length',30))))
        except (TypeError,ValueError):raise HTTPException(400,'Choose a valid clip count and length.')
        if not (5<=length<=120):raise HTTPException(400,'Choose a valid clip length.')
        job=uuid.uuid4().hex;save(job,{'id':job,'status':'running','stage':'Starting local analysis','progress':0,'source':{'url':url}})
        def work():
            began=time.monotonic()
            try:
                source_id,p=download(url,job) if url else (src.stem,src)
                meta=probe(p)
                state[job].update(source_id=source_id,stage='Scanning movement and audio locally',progress=.3)
                def report(seconds):state[job].update(progress=min(.95,.3+.65*seconds/max(meta['duration'],1)),stage=f'Scanning movement + audio: {int(seconds)} / {int(meta["duration"])} seconds')
                clips,engine=smart.find(p,meta['duration'],count,length,lambda f,m:state[job].update(progress=f,stage=m),b_lang,DATA,float(body.get('min_len',length*.5)))
                save(job,{'id':job,'status':'done','stage':'Candidates ready','progress':1,'source_id':source_id,'source':{'url':url},
                          'title':'Imported video' if url else 'Uploaded video','clips':clips,'engine':engine,
                          'elapsed_seconds':round(time.monotonic()-began,2),'meta':meta})
            except Exception as error:save(job,{'id':job,'status':'error','error':str(error)[-700:]})
        threading.Thread(target=work,daemon=True).start();return {'job':job}

    @app.get('/analysis/{job}')
    def analysis_status(job:str):
        if job not in state:raise HTTPException(404,'Analysis unavailable after restart. Please retry.')
        return state[job]

    @app.get('/highlights')
    def highlights():
        records=[dict(record,job=job) for job,record in list(state.items()) if record.get('status')=='done' and record.get('clips') and record.get('source_id') and (DATA/(str(record.get('source_id'))+'.mp4')).is_file()]
        return sorted(records,key=lambda record:(DATA/(record['job']+'.state.json')).stat().st_mtime if (DATA/(record['job']+'.state.json')).exists() else 0,reverse=True)

    @app.get('/highlight-thumbnail/{job}/{index}')
    def highlight_thumbnail(job:str,index:int):
        if not job.isalnum():raise HTTPException(404,'Highlight not found.')
        record=state.get(job,{})
        clips=record.get('clips') or []
        if record.get('status')!='done' or not 0<=index<len(clips):raise HTTPException(404,'Highlight not found.')
        p=source_path(str(record.get('source_id','')))
        try:
            start=float(clips[index]['start']);end=float(clips[index]['end'])
            if not (math.isfinite(start) and math.isfinite(end) and 0<=start<end):raise ValueError()
        except (KeyError,TypeError,ValueError,OverflowError):raise HTTPException(400,'Invalid highlight time.')
        folder=DATA/(job+'-highlight-thumbnails');folder.mkdir(exist_ok=True)
        output=folder/(str(index)+'.jpg')
        if not output.is_file():
            temp=folder/(str(index)+'-'+uuid.uuid4().hex+'.jpg')
            try:
                subprocess.run(['ffmpeg','-y','-v','error','-ss',str(start+min(2,(end-start)/2)),'-i',str(p),'-frames:v','1','-vf','scale=320:-2',str(temp)],capture_output=True,check=True,timeout=30)
                temp.replace(output)
            except (OSError,subprocess.SubprocessError):
                temp.unlink(missing_ok=True)
                raise HTTPException(503,'Preview unavailable.')
        return FileResponse(output,media_type='image/jpeg',headers={'Cache-Control':'private, max-age=3600'})

    @app.post('/highlight-source')
    def highlight_source(body:dict):
        record=state.get(str(body.get('job','')),{});id=record.get('source_id','');p=source_path(id)
        return {'id':id,**probe(p)}
