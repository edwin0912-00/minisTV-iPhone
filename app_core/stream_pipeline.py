"""Per-session copy-only stream pipeline; no TV side effects until cast()."""
from __future__ import annotations
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
import html,json,os,re,shutil,signal,subprocess,threading,time,urllib.request,uuid,xml.etree.ElementTree as ET

from functools import wraps

def controlled(method):
 @wraps(method)
 def invoke(self,*args,**kwargs):
  with self.control_lock:return method(self,*args,**kwargs)
 return invoke

class StreamPipeline:
 def __init__(self,root,source,audio=None,on_ready=None,on_error=None,on_tick=None,mode='bounded',resume_at=0.0,title='minisTV',user_agent=None,referer=None):
  self.session_root=Path(root);self.mode=mode;self.manual_pause=False;self.base=float(resume_at);self.control_lock=threading.RLock();self.uri_owned=False;self.title=title or 'minisTV'
  self.root=self.session_root/'streams'/uuid.uuid4().hex;self.out=self.root/'hls';self.out.mkdir(parents=True,mode=0o700)
  self.source=str(source);self.audio=audio or {};self.on_ready=on_ready or (lambda *x:None);self.on_error=on_error or (lambda x:None);self.on_tick=on_tick or (lambda *x:None)
  self.stop_event=threading.Event();self.lock=threading.RLock();self.clients=set();self.records=[];self.ids=set();self.total=0;self.seconds=self.base;self.cast_active=False;self.position=self.base;self.stopped_producer=False;self.ready=False
  host=os.environ.get('MINIS_TV_HOST_IP','127.0.0.1');self.bind_host=os.environ.get('MINIS_TV_BIND_IP',host)
  # Fixed port only when the user pins one; otherwise every session gets its own (download + watch can run together).
  self.virtual_size=8*1024**3;self.server=ThreadingHTTPServer((self.bind_host,int(os.environ.get('MINIS_TV_STREAM_PORT') or 0)),Handler);self.server.pipeline=self
  self.port=self.server.server_port;self.url=f'http://{host}:{self.port}/{self.root.name}/live.ts'
  self.log=(self.root/'mux.log').open('ab');binary=shutil.which(os.environ.get('FFMPEG_BIN','ffmpeg-ish')) or shutil.which('ffmpeg')
  if not binary:self.server.server_close();self.log.close();raise RuntimeError('Install/configure FFMPEG_BIN (ffmpeg-ish recommended)')
  net=['-rw_timeout','30000000','-reconnect','1','-reconnect_streamed','1','-reconnect_delay_max','5']
  def http_opts(src,ua,ref):
   if not str(src).startswith('http'):return []
   return net+(['-user_agent',ua] if ua else [])+(['-referer',ref] if ref else [])
  command=[binary,'-y','-hide_banner','-loglevel','warning','-readrate','1']+http_opts(self.source,user_agent or self.audio.get('video_user_agent'),referer or self.audio.get('video_referer'))+['-ss',str(self.base),'-i',self.source]
  external=self.audio.get('kind')=='external';transcode=bool(self.audio.get('transcode'))
  if external:
   # Offset is applied by where the dub starts (+ a delay for the part before 0), never -itsoffset with stream copy.
   offset=float(self.audio.get('offset',0));start=self.base+offset;delay=max(0.0,-start)
   command+=http_opts(self.audio['url'],self.audio.get('user_agent'),self.audio.get('referer'))+['-ss',f'{max(0.0,start):.3f}','-i',self.audio['url']]
   if delay or offset:transcode=True
  track=int(self.audio.get('track',0));command+=['-map','0:v:0','-map',f'1:a:{track}' if external else f'0:a:{track}?','-c:v','copy']
  if transcode:
   command+=(['-af',f'adelay={int(delay*1000)}:all=1'] if external and delay else [])+['-c:a','aac','-b:a','192k','-ac','2']
  else:command+=['-c:a','copy']
  command+=['-sn','-f','hls','-hls_time','6','-hls_list_size','200','-hls_flags','temp_file+independent_segments','-hls_segment_filename',str(self.out/'seg%06d.ts'),str(self.out/'stream.m3u8')]
  try:self.process=subprocess.Popen(command,stdout=self.log,stderr=self.log,start_new_session=True)
  except Exception:self.server.server_close();self.log.close();raise
  threading.Thread(target=self.server.serve_forever,daemon=True).start();threading.Thread(target=self.monitor,daemon=True).start()
 def refresh(self):
  try:text=(self.out/'stream.m3u8').read_text()
  except OSError:return
  with self.lock:
   for duration,ident in re.findall(r'#EXTINF:([\d.]+),\s*seg(\d+)\.ts',text):
    ident=int(ident);p=self.out/f'seg{ident:06d}.ts'
    if ident in self.ids or not p.is_file():continue
    size=p.stat().st_size;duration=float(duration)
    self.records.append({'path':p,'offset':self.total,'size':size,'start':self.seconds,'end':self.seconds+duration});self.total+=size;self.seconds+=duration;self.ids.add(ident)
 def dlna(self):
  from .dlna_client import DlnaClient
  tv=os.environ.get('MINIS_TV_IP','');ctrl=os.environ.get('MINIS_TV_CONTROL_URL','')
  if not tv and not ctrl:raise RuntimeError('Спершу виберіть телевізор у майстрі підключення')
  return DlnaClient(host=tv,control_url=ctrl,rendering_url=os.environ.get('MINIS_TV_RENDERING_URL',''))
 def soap(self,action,body=''):
  return self.dlna().call('av',action,body,read=True)
 @controlled
 def cast(self):
  if self.stop_event.is_set():raise RuntimeError('Session is stopped')
  if not self.ready:raise RuntimeError('Stream buffer is not ready')
  if not os.environ.get('MINIS_TV_HOST_IP'):raise RuntimeError('Set MINIS_TV_HOST_IP before casting')
  if os.environ['MINIS_TV_HOST_IP'] in ('127.0.0.1','localhost','::1'):raise RuntimeError('Для трансляції на ТВ підключіть iPhone до Wi-Fi')
  from .dlna_client import DlnaClient
  meta=DlnaClient.didl(self.url,getattr(self,'title','minisTV'),'video/mp2ts')
  self.soap('SetAVTransportURI','<CurrentURI>'+html.escape(self.url)+'</CurrentURI><CurrentURIMetaData>'+html.escape(meta)+'</CurrentURIMetaData>')
  self.uri_owned=True
  if self.stop_event.is_set():raise RuntimeError('Session stopped before Play')
  self.soap('Play','<Speed>1</Speed>');self.cast_active=True
 @controlled
 def pause(self):
  if self.cast_active:
   if self.soap('GetPositionInfo').get('TrackURI')!=self.url:raise RuntimeError('TV source is no longer this session')
   self.soap('Pause')
  self.manual_pause=True
  if self.process.poll() is None:os.kill(self.process.pid,signal.SIGSTOP);self.stopped_producer=True
 @controlled
 def resume(self):
  if self.stop_event.is_set():raise RuntimeError('Session is stopped')
  if self.cast_active:
   if self.soap('GetPositionInfo').get('TrackURI')!=self.url:raise RuntimeError('TV source is no longer this session')
   self.soap('Play','<Speed>1</Speed>')
  self.manual_pause=False
  if self.process.poll() is None:os.kill(self.process.pid,signal.SIGCONT);self.stopped_producer=False
 def pace(self,buffer_pause):
  with self.control_lock:
   if self.stop_event.is_set() or self.process.poll() is not None:return
   pause=self.manual_pause or buffer_pause
   if pause!=self.stopped_producer:os.kill(self.process.pid,signal.SIGSTOP if pause else signal.SIGCONT);self.stopped_producer=pause
 def monitor(self):
  start=time.monotonic();last_poll=0
  try:
   while not self.stop_event.wait(.5):
    self.refresh();rc=self.process.poll()
    if self.manual_pause:start=time.monotonic()
    if not self.ready and self.seconds-self.base>=12:
     self.ready=True;self.on_ready(self.url,{'ready':True,'ready_seconds':self.seconds-self.base,'maximum':self.seconds,'minimum':self.base,'base':self.base,'alignment_verified':False})
    if self.cast_active and time.monotonic()-last_poll>=5:
     last_poll=time.monotonic();d=self.soap('GetPositionInfo');t=d.get('RelTime','0:0:0')
     if d.get('TrackURI')!=self.url:raise RuntimeError('TV playback source changed; not overriding another controller')
     h,m,s=map(float,t.split(':'));reported=self.base+h*3600+m*60+s
     if self.base<=reported<=self.seconds+5:self.position=reported
     ahead=self.seconds-self.position;pause=ahead>(120 if self.stopped_producer else 180)
     self.pace(pause)
     with self.lock:
      for record in self.records:
       if record['end']<self.position-300:record['path'].unlink(missing_ok=True)
     self.on_tick(self.position,{'ready':self.ready,'minimum':max(self.base,self.position-300),'maximum':self.seconds,'ahead_seconds':ahead,'producer_paused':self.stopped_producer})
    if not self.cast_active and self.ready:
     pause=self.seconds-self.position>(120 if self.stopped_producer else 180)
     self.pace(pause)
    if not self.cast_active and time.monotonic()-last_poll>=5:
     last_poll=time.monotonic()
     with self.lock:
      for record in self.records:
       if record['end']<self.position-300:record['path'].unlink(missing_ok=True)
     self.on_tick(self.position,{'ready':self.ready,'minimum':max(self.base,self.position-300),'base':self.base,'maximum':self.seconds,'ahead_seconds':self.seconds-self.position,'producer_paused':self.stopped_producer})
    size=sum(p.stat().st_size for p in (self.session_root/'streams').rglob('*') if p.is_file())
    if self.mode=='bounded':size+=sum(p.stat().st_size for p in (self.session_root/'pieces').glob('*') if p.is_file())
    if size>1024**3-32*1024**2 or shutil.disk_usage(self.root).free<256*1024**2:raise RuntimeError('Streaming output reached disk safety limit')
    if rc is not None:
     if rc!=0:raise RuntimeError('Stream producer stopped; inspect private mux.log')
     if not self.ready:raise RuntimeError('Source ended before the minimum stream buffer was ready')
     # Continue polling the TV while it consumes the final buffered minutes.
    if not self.ready and not self.manual_pause and time.monotonic()-start>120:raise RuntimeError('Stream buffer readiness timed out')
  except Exception as e:
   if not self.stop_event.is_set():self.on_error(str(e));self.stop()
 @controlled
 def stop(self):
  if self.stop_event.is_set():return
  self.stop_event.set()
  if self.uri_owned:
   try:
    if self.soap('GetPositionInfo').get('TrackURI')==self.url:self.soap('Stop')
   except Exception:pass
  if self.process.poll() is None:
   try:os.killpg(self.process.pid,signal.SIGCONT);os.killpg(self.process.pid,signal.SIGTERM)
   except ProcessLookupError:pass
  try:self.process.wait(timeout=2)
  except subprocess.TimeoutExpired:
   try:os.killpg(self.process.pid,signal.SIGKILL)
   except ProcessLookupError:pass
   self.process.wait(timeout=2)
  with self.lock:clients=list(self.clients)
  for client in clients:
   try:client.shutdown(2);client.close()
   except OSError:pass
  self.server.shutdown();self.server.server_close();self.log.close()

class Handler(BaseHTTPRequestHandler):
 protocol_version='HTTP/1.1'
 def setup(self):
  super().setup()
  with self.server.pipeline.lock:self.server.pipeline.clients.add(self.connection)
 def finish(self):
  try:super().finish()
  finally:
   with self.server.pipeline.lock:self.server.pipeline.clients.discard(self.connection)
 def do_HEAD(self):self.serve(False)
 def do_GET(self):self.serve(True)
 def log_message(self,*args):pass
 def failure(self,code,total=0):
  self.send_response(code);self.send_header('Content-Length','0');self.send_header('Connection','close')
  if code==416:self.send_header('Content-Range',f'bytes */{total}')
  self.end_headers()
 def serve(self,body):
  p=self.server.pipeline
  if self.path.split('?')[0]!=f'/{p.root.name}/live.ts':return self.failure(404)
  p.refresh()
  with p.lock:records=list(p.records);available=p.total
  if not records:return self.failure(503)
  start=0;end=None;rng=self.headers.get('Range');finite=False
  if rng:
   m=re.fullmatch(r'bytes=(\d*)-(\d*)',rng)
   if not m or not any(m.groups()):return self.failure(416,p.virtual_size)
   a,b=m.groups()
   if not a:
    start=max(0,available-int(b));end=available-1;finite=True
   else:
    start=int(a)
    if b:end=min(int(b),available-1);finite=True
   if start>=available or (end is not None and end<start):return self.failure(416,p.virtual_size)
  record=next((r for r in records if r['offset']<=start<r['offset']+r['size']),None)
  if record is None or not record['path'].exists():return self.failure(410)
  advertised=end if finite else p.virtual_size-1
  self.send_response(206 if rng else 200);self.send_header('Content-Type','video/mp2ts');self.send_header('Accept-Ranges','bytes');self.send_header('transferMode.dlna.org','Streaming');self.send_header('Connection','close')
  if rng:self.send_header('Content-Range',f'bytes {start}-{advertised}/{p.virtual_size}');self.send_header('Content-Length',str(advertised-start+1))
  self.end_headers()
  if not body:return
  cursor=start;last=time.monotonic()
  try:
   while not p.stop_event.is_set():
    p.refresh()
    with p.lock:records=[r for r in p.records if r['offset']+r['size']>cursor]
    if not records:
     if p.process.poll() is not None or time.monotonic()-last>180:return
     p.stop_event.wait(.25);continue
    for record in records:
     if finite and cursor>end:return
     if not record['path'].exists():return
     with record['path'].open('rb') as f:
      offset=max(0,cursor-record['offset']);f.seek(offset);left=record['size']-offset
      if finite:left=min(left,end-cursor+1)
      while left>0:
       data=f.read(min(left,262144))
       if not data:break
       self.wfile.write(data);cursor+=len(data);left-=len(data)
     self.wfile.flush();last=time.monotonic()
    if finite and cursor>end:return
  except (BrokenPipeError,ConnectionResetError,FileNotFoundError):return
