"""Isolated torrent and sequential HTTP acquisition backend."""
from __future__ import annotations
import os, shutil, threading, urllib.request, urllib.error, time, subprocess, json, socket, re, hashlib, uuid
from pathlib import Path
CHUNK=4*1024*1024; HEADROOM=512*1024*1024; MIN_FREE=256*1024*1024; OUTPUT_CAP=1024*1024*1024
class PortCollisionError(RuntimeError):pass
class ProcessBackend:
 def __init__(self,state_dir,*,free_bytes=None,chunk_size=CHUNK,min_free=MIN_FREE):
  self.root=Path(state_dir).resolve();self.root.mkdir(mode=0o700,parents=True,exist_ok=True);self.free_bytes=free_bytes or(lambda p:shutil.disk_usage(p).free);self.chunk_size=chunk_size;self.min_free=min_free;self._lock=threading.RLock();self._jobs={};self.node=os.environ.get('NODE_BIN','node');self.rolling=Path(__file__).resolve().parents[1]/'rolling'
 def session_dir(self,sid):
  p=(self.root/sid).resolve()
  if p.parent!=self.root:raise ValueError('invalid session id')
  p.mkdir(mode=0o700,parents=True,exist_ok=True);return p
 def preflight(self,sid,mode,size):
  free=self.free_bytes(self.session_dir(sid));required=size+HEADROOM if mode=='keep' and size else HEADROOM if mode=='keep' else 0
  return {'ok':not required or free>=required,'free_bytes':free,'required_bytes':required}
 def path(self,sid):return self.session_dir(sid)/'retained.media'
 def start(self,sid,source,mode,size,on_progress,on_done,on_error,on_source=None,file_index=None,episode=None,season=None):
  with self._lock:
   if sid in self._jobs and self._jobs[sid].get('thread') and self._jobs[sid]['thread'].is_alive():raise RuntimeError('session already running')
   job={'pause':threading.Event(),'resume':threading.Event(),'cancel':threading.Event(),'process':None,'mode':mode,'source':source,'on_source':on_source,'source_notified':False,'file_index':file_index,'episode':episode,'season':season};job['resume'].set();self._jobs[sid]=job
  def run():
   try:
    target=self.path(sid);manifest=target.with_suffix('.json')
    if mode=='keep' and target.is_file() and manifest.is_file():
     meta=json.loads(manifest.read_text())
     if meta.get('source_hash')==hashlib.sha256((source+':'+str(file_index)+':'+str(season)+':'+str(episode)).encode()).hexdigest() and meta.get('size')==target.stat().st_size:
      self._notify(job,str(target),{'length':meta['size'],'file':target.name,'retained':True});on_done(target);return
    if source.startswith(('magnet:','file://')) or source.lower().endswith('.torrent'):
     self._torrent(sid,source,job,on_progress,on_done,on_error);return
    if mode=='bounded' and on_source:
     with urllib.request.urlopen(urllib.request.Request(source,headers={'User-Agent':'minisTV-local/1'}),timeout=30) as r:total=size or int(r.headers.get('Content-Length') or 0)
     self._notify(job,source,{'length':total,'file':'HTTP media'});return
    self._http(sid,source,mode,size,job,on_progress,on_done)
   except Exception as e:
    cancelled=job['cancel'].is_set();self.stop(sid)
    if not cancelled:on_error(str(e))
  t=threading.Thread(target=run,name='session-'+sid[:8],daemon=True);job['thread']=t;t.start()
 def _notify(self,job,source,meta):
  job.update(media_source=source,meta=meta)
  if job.get('on_source') and not job['source_notified']:
   job['source_notified']=True;job['on_source'](source,meta)
 def _torrent(self,sid,source,job,progress,done,error):
  root=self.session_dir(sid);piece=root/'pieces'
  pinned=os.environ.get('MINIS_TV_SOURCE_PORT')
  if pinned:
   port=int(pinned)
   try:
    test=socket.create_connection(('127.0.0.1',port),timeout=.3);test.close();raise PortCollisionError('Source port already in use')
   except OSError:pass
  else:
   with socket.socket() as probe:probe.bind(('127.0.0.1',0));port=probe.getsockname()[1]
  log=open(root/'source.log','ab');os.chmod(root/'source.log',0o600)
  # The piece ring stays bounded in keep mode too: bytes are copied once into retained.media (single copy on disk).
  cache_mb=256
  job['owner']=uuid.uuid4().hex
  cmd=[self.node,str(self.rolling/'session_source.js'),source,'--owner',job['owner'],'--port',str(port),'--cache-mb',str(cache_mb),'--piece-dir',str(piece)]
  if job['mode']=='keep':cmd+=['--keep','1']
  if job.get('file_index') is not None:cmd+=['--file-index',str(job['file_index'])]
  if job.get('season') is not None:cmd+=['--season',str(job['season'])]
  if job.get('episode') is not None:cmd+=['--episode',str(job['episode'])]
  p=subprocess.Popen(cmd,cwd=self.rolling,stdout=log,stderr=log,start_new_session=True);log.close();job['process']=p
  url=f'http://127.0.0.1:{port}/source';deadline=time.monotonic()+120;meta=None
  while time.monotonic()<deadline and not job['cancel'].is_set():
   if p.poll() is not None:raise RuntimeError('torrent engine exited; inspect private session source.log')
   try:
    with urllib.request.urlopen(f'http://127.0.0.1:{port}/status',timeout=2) as r:meta=json.load(r)
    if meta.get('ready') and meta.get('owner')==job['owner']:break
   except Exception:pass
   time.sleep(.25)
  if not meta or not meta.get('ready') or meta.get('owner')!=job['owner']:raise RuntimeError('torrent metadata timeout or source ownership mismatch')
  job['meta']=meta
  if meta.get('selection_required'):raise RuntimeError('selection_required: '+json.dumps(meta.get('files',[]),separators=(',',':')))
  check=self.preflight(sid,job['mode'],meta['length'])
  if not check['ok']:raise OSError('needs_space: insufficient disk for selected full file')
  job['url']=url;job['meta']=meta;progress(0,meta['length'],Path(meta['file']))
  self._notify(job,url,meta)
  # Only an explicit keep session downloads the whole source sequentially.
  if job['mode']=='keep':self._http(sid,url,'keep',meta['length'],job,progress,done)
 def _http(self,sid,source,mode,size,job,progress,done):
  target=self.path(sid);tmp=target.with_suffix('.partial');total=size
  if target.is_file():raise RuntimeError('Existing retained file does not match this acquisition; preserved without overwrite')
  offset=tmp.stat().st_size if tmp.exists() else 0
  failures=0
  while True:
   offset=tmp.stat().st_size if tmp.exists() else 0
   if job['cancel'].is_set():return
   try:
    end=min(offset+self.chunk_size-1,total-1) if total else offset+self.chunk_size-1
    headers={'User-Agent':'minisTV-local/1','Accept-Encoding':'identity','Range':f'bytes={offset}-{end}'}
    req=urllib.request.Request(source,headers=headers)
    with urllib.request.urlopen(req,timeout=30) as response:
     if offset:
      if response.status!=206 or not response.headers.get('Content-Range','').startswith(f'bytes {offset}-'):raise RuntimeError('source does not support verified range resume; partial preserved')
     content_type=response.headers.get('Content-Type','').lower()
     if content_type.startswith('text/') or 'json' in content_type or 'mpegurl' in content_type:raise RuntimeError('Selected source is not a direct media file')
     if response.status==206:
      match=re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)',response.headers.get('Content-Range',''))
      if not match or int(match.group(1))!=offset:raise RuntimeError('Invalid sequential Content-Range; partial preserved')
      total=int(match.group(3))
     else:total=total or int(response.headers.get('Content-Length') or 0) or None
     if offset and total is None:raise RuntimeError('cannot verify resumed total size')
     if response.status==200 and offset:raise RuntimeError('source ignored Range; partial preserved')
     if mode=='keep' and not total:raise OSError('Full-file download requires a known source size')
     if mode=='keep' and not self.preflight(sid,mode,total)['ok']:raise OSError('needs_space: insufficient disk for selected full file')
     self._notify(job,source,{'length':total,'file':'HTTP media'})
     limit=total if mode=='keep' and total else OUTPUT_CAP
     with tmp.open('ab' if offset else 'xb') as out:
      count=offset
      while True:
       if job['cancel'].is_set():return
       job['resume'].wait()
       if self.free_bytes(target.parent)<self.min_free:raise OSError('free disk below safety floor')
       b=response.read(min(self.chunk_size,limit-count+1))
       if not b:break
       count+=len(b)
       if count>limit:raise OSError('output quota exceeded')
       out.write(b);out.flush();os.fsync(out.fileno());progress(count,total,target)
     if total and count<total:
      if response.status==206 and count>offset:failures=0;continue
      raise EOFError('source ended before selected file completed')
    os.replace(tmp,target)
    manifest={'source_hash':hashlib.sha256((job.get('source',source)+':'+str(job.get('file_index'))+':'+str(job.get('season'))+':'+str(job.get('episode'))).encode()).hexdigest(),'size':target.stat().st_size}
    target.with_suffix('.json').write_text(json.dumps(manifest));os.chmod(target.with_suffix('.json'),0o600);os.chmod(target,0o600)
    done(target);return
   except (urllib.error.URLError,TimeoutError,ConnectionError,EOFError) as e:
    failures+=1
    if failures>=4:raise RuntimeError(f'network failed after bounded retries: {type(e).__name__}')
    if job['cancel'].wait(min(failures,5)):return
 def pause(self,sid):
  j=self._jobs.get(sid)
  if not j:return False
  if j.get('pipeline'):j['pipeline'].pause()
  j['resume'].clear();j['pause'].set();return True
 def resume(self,sid):
  j=self._jobs.get(sid)
  if not j:return False
  if j.get('pipeline'):j['pipeline'].resume()
  j['pause'].clear();j['resume'].set();return True
 def ensure_stream(self,sid):
  job=self._jobs.get(sid,{})
  if not job.get('pipeline') and job.get('on_source') and job.get('media_source'):job['on_source'](job['media_source'],job.get('meta',{}))
 def restart_stream(self,sid):
  """Seek: drop the current mux and start a new one at the session's stored position; the source keeps running."""
  job=self._jobs.get(sid)
  if not job or not job.get('media_source'):raise RuntimeError('Source is not ready yet')
  old=job.pop('pipeline',None)
  if old:
   old.uri_owned=False
   old.stop()
  job['on_source'](job['media_source'],job.get('meta',{}))
  return job.get('pipeline')
 def attach_pipeline(self,sid,pipeline):
  self._jobs[sid]['pipeline']=pipeline
  if self._jobs[sid]['pause'].is_set():pipeline.pause()
 def cast(self,sid):
  pipeline=self._jobs.get(sid,{}).get('pipeline')
  if not pipeline:raise RuntimeError('Stream pipeline unavailable')
  pipeline.cast();return True
 def metrics(self,sid):
  job=self._jobs.get(sid,{})
  if 'url' not in job:return {}
  try:
   with urllib.request.urlopen(job['url'].replace('/source','/status'),timeout=1) as r:data=json.load(r)
   return {'bytes':data.get('cache',{}).get('totalDownloaded',0),'total_bytes':data.get('length'),'cache_bytes':data.get('cache',{}).get('cacheBytes',0),'peers':data.get('peers')}
  except Exception:return {}
 def stop(self,sid):
  j=self._jobs.get(sid)
  if j:
   j['cancel'].set();j['resume'].set()
   if j.get('pipeline'):j['pipeline'].stop()
   p=j.get('process')
   if p and p.poll() is None:
    p.terminate()
    try:p.wait(timeout=2)
    except subprocess.TimeoutExpired:p.kill();p.wait(timeout=2)
   root=self.session_dir(sid)
   for name in ('pieces','streams'):
    path=root/name
    if path.is_dir() and not path.is_symlink():shutil.rmtree(path)
 def close(self):
  for sid in list(self._jobs):self.stop(sid)
