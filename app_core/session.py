"""Asynchronous session orchestration; UI-facing calls never wait on media I/O."""
from __future__ import annotations
import os, threading, uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse
from .process_backend import ProcessBackend
from functools import wraps

def serialized(method):
    @wraps(method)
    def invoke(self,*args,**kwargs):
        with self._lock:return method(self,*args,**kwargs)
    return invoke

class SessionManager:
    def __init__(self, store, state_dir=None, backend=None):
        self.store=store
        root=Path(state_dir or os.environ.get('MINIS_TV_STATE_DIR') or Path(__file__).resolve().parents[1]/'.local').resolve()
        root.mkdir(mode=0o700,parents=True,exist_ok=True)
        self.state_dir=root; self.backend=backend or ProcessBackend(root/'sessions')
        self._pool=ThreadPoolExecutor(max_workers=2,thread_name_prefix='ministv-session')
        self._lock=threading.RLock(); self._active=None; self._downloads=set(); self._casts=set(); self._cast_requests=set(); self._phone_requests=set(); self._generations={}; self._closed=False
        for s in self.store.list_sessions():
            if s['state'] in ('metadata','acquiring','aligning','buffering','playing'):
                # Keep downloads are durable; interrupted jobs require explicit resume.
                if s['state']!='completed': self.store.update_session(s['id'],state='stopped',error='Interrupted by process restart; retained files preserved')
    def _source(self, rel):
        src=rel.get('source') or rel.get('magnet') or rel.get('url')
        if not isinstance(src,str): raise ValueError('release requires source, URL, or magnet')
        p=urlparse(src)
        if p.scheme=='magnet':
            if not src.startswith('magnet:?') or not p.query: raise ValueError('invalid magnet URI')
        elif p.scheme in ('http','https'):
            if not p.hostname: raise ValueError('invalid HTTP source')
        elif p.scheme=='file':
            if not p.path.lower().endswith('.torrent'): raise ValueError('local source must be a .torrent file')
        else: raise ValueError('source must be magnet, HTTP(S), or local .torrent')
        return src
    @serialized
    def prepare(self,payload):
        if self._closed: raise RuntimeError('manager is closed')
        if not isinstance(payload,dict): raise ValueError('payload must be a dict')
        film=payload.get('film') or {}; rel=payload.get('release') or {}; audio=payload.get('audio') or {'kind':'embedded'}; mode=payload.get('mode','bounded')
        if not isinstance(film,dict) or not isinstance(rel,dict) or not isinstance(audio,dict): raise ValueError('film, release, audio must be objects')
        if mode not in ('bounded','keep'): raise ValueError('mode must be bounded or keep')
        source=self._source(rel)
        for key,minimum in (('file_index',0),('season',1),('episode',1)):
            value=rel.get(key,film.get(key))
            if value is not None and (isinstance(value,bool) or not isinstance(value,int) or value<minimum or value>100000):raise ValueError('Invalid '+key)
        if audio.get('kind') not in ('embedded','external'): raise ValueError('audio.kind must be embedded or external')
        if audio.get('kind')=='external':
            u=audio.get('url'); p=urlparse(u or '')
            if p.scheme not in ('http','https') or not p.hostname:
                s=self.store.create_session(film,rel,mode,audio); return self.store.update_session(s['id'],state='needs_verification',error='External voice URL unavailable; provide/verify voice before acquisition')
        rel=dict(rel); rel.setdefault('source',source)
        s=self.store.create_session(film,rel,mode,audio)
        size=rel.get('size_bytes') or rel.get('size')
        check=self.backend.preflight(s['id'],mode,size if isinstance(size,int) and size>0 else None)
        if not check['ok']:
            return self.store.update_session(s['id'],state='needs_space',progress={'disk':check},error='Insufficient free disk for full-file keep preflight')
        self.store.update_session(s['id'],state='metadata',progress={'disk':check,'source_type':'http' if source.startswith(('http://','https://')) else 'torrent'})
        alignment={'verified':False,'status':'unverified'}
        self.store.update_session(s['id'],alignment=alignment)
        self.store.add_event(s['id'],'prepared',{'mode':mode,'source_type':'http' if source.startswith(('http://','https://')) else 'torrent'})
        return self.store.get_session(s['id'])
    def start(self,session_id,cast=False,target=None):
        target = target or ('tv' if cast else 'download')
        if target not in ('phone','tv','download'): raise ValueError('target must be phone, tv, or download')
        cast = target == 'tv'
        with self._lock:
            if self._closed: raise RuntimeError('manager is closed')
            s=self.store.get_session(session_id)
            if not s: raise KeyError(session_id)
            if s['state'] in ('needs_space','needs_verification'): return s
            if cast:self._cast_requests.add(session_id)
            else:self._cast_requests.discard(session_id)
            if target=='phone':self._phone_requests.add(session_id)
            else:self._phone_requests.discard(session_id)
            if self._active==session_id and s['state'] in ('acquiring','buffering','playing','paused'):
                current_target=(s.get('progress') or {}).get('target')
                if current_target and current_target!=target:raise RuntimeError('session target is already active; stop it before switching playback targets')
                if cast and s.get('buffer',{}).get('ready') and session_id not in self._casts:
                    self.backend.cast(session_id);self._casts.add(session_id);self.store.update_session(session_id,state='playing')
                elif cast and isinstance(self.backend,ProcessBackend):self.backend.ensure_stream(session_id)
                return self.store.get_session(session_id)
            if target=='download':
                # Background keep downloads run beside playback: they own their ports and never take _active.
                self._downloads.add(session_id)
            else:
                if self._active and self._active!=session_id:
                    previous=self.status(self._active)
                    if previous and previous['state'] not in ('stopped','completed','error'):
                        if previous.get('mode')=='keep':self._downloads.add(self._active)  # keep its download going
                        else:self.stop(self._active)  # a new film replaces the one playing
                self._downloads.discard(session_id)
                self._active=session_id
            generation=self._generations.get(session_id,0)+1;self._generations[session_id]=generation
            source=self._source(s['release']);size=s['release'].get('size_bytes') or s['release'].get('size')
            self.store.update_session(session_id,state='acquiring',error=None,progress={**(s.get('progress') or {}),'target':target})
            def error(message):
                if self._closed:return
                message=str(message)
                if self.store.get_session(session_id)['state']=='stopped':return
                state='needs_space' if message.startswith('needs_space:') else 'error'
                if message.startswith('selection_required:'):
                    import json
                    try:choices=json.loads(message.split(':',1)[1])
                    except ValueError:choices=[]
                    current=self.store.get_session(session_id);data=dict(current.get('progress') or {});data['file_choices']=choices
                    self.store.update_session(session_id,progress=data);state='needs_verification';message='Оберіть конкретну серію або файл цього релізу'
                self.store.update_session(session_id,state=state,error=message)
                self.backend.stop(session_id)
            def progress(n,total,path):
                if self._closed:return
                current=self.store.get_session(session_id);data=dict(current['progress'] or {});data.update(bytes=n,total_bytes=total,path=str(path))
                self.store.update_progress(session_id,current['position'],duration=current['duration'],progress=data)
            def done(path):
                if self._closed:return
                current=self.store.get_session(session_id)
                if current['state']=='stopped':return
                state='paused' if current['state']=='paused' else ('playing' if session_id in self._casts else ('completed' if s['mode']=='keep' else 'buffering'))
                data=dict(current['progress'] or {});data.update(bytes=path.stat().st_size,total_bytes=path.stat().st_size,path=str(path),complete=True)
                self.store.update_session(session_id,state=state,progress=data)
                if s['mode']=='keep' and session_id not in self._cast_requests and session_id not in self._phone_requests:self.backend.stop(session_id)
            def ready(url,buffer):
                if self._closed:return
                current=self.store.get_session(session_id)
                if current['state']=='stopped':return
                data=dict(current['progress'] or {});data['stream_url']=url
                state='paused' if current['state']=='paused' else ('completed' if s['mode']=='keep' and data.get('complete') and session_id not in self._cast_requests and session_id not in self._phone_requests else 'buffering')
                self.store.update_session(session_id,state=state,buffer=buffer,progress=data)
                if session_id in self._cast_requests and state!='paused':
                    self.backend.cast(session_id);self._casts.add(session_id);self.store.update_session(session_id,state='playing');self.store.add_event(session_id,'tv_play_acknowledged')
            def tick(position,buffer):
                if self._closed:return
                current=self.store.get_session(session_id)
                if current['state'] in ('stopped','error','needs_space'):return
                data=dict(current['progress'] or {});metrics=self.backend.metrics(session_id)
                if s['mode']=='keep':metrics={('peer_download_bytes' if k=='bytes' else k):v for k,v in metrics.items()}
                data.update(metrics);self.store.update_progress(session_id,position,buffer=buffer,progress=data)
            def source_ready(url,metadata):
                if self._closed:return
                if self.store.get_session(session_id)['state']=='stopped':return
                if s['mode']=='keep' and session_id not in self._cast_requests and session_id not in self._phone_requests:
                    self.store.update_session(session_id,state='paused' if self.store.get_session(session_id)['state']=='paused' else 'acquiring',buffer={'ready':False,'download_only':True},progress={**(self.store.get_session(session_id).get('progress') or {}),'bytes':0,'total_bytes':metadata.get('length')});return
                if s['mode']=='keep':
                    required=(0 if metadata.get('retained') else int(metadata.get('length') or 0))+1024**3+256*1024**2
                    if self.backend.free_bytes(self.backend.session_dir(session_id))<required:raise OSError('needs_space: full-file download plus TV stream needs working headroom')
                from .stream_pipeline import StreamPipeline
                current=self.store.get_session(session_id)
                self.store.update_session(session_id,state='paused' if current['state']=='paused' else 'buffering',buffer={'ready':False,'ready_seconds':0},progress={**(current.get('progress') or {}),'bytes':0,'total_bytes':metadata.get('length')})
                film=current.get('film') or {};meta=film.get('tiny') if isinstance(film.get('tiny'),dict) else film
                title=meta.get('title') or film.get('title') or 'minisTV'
                if meta.get('season') and meta.get('episode'):title=f"{title} · S{meta['season']}E{meta['episode']}"
                rel=current.get('release') or {}
                pipeline=StreamPipeline(self.backend.session_dir(session_id),url,current.get('audio') or s['audio'],on_ready=ready,on_error=error,on_tick=tick,mode=s['mode'],resume_at=current.get('position') or 0,
                                        title=title,user_agent=rel.get('user_agent'),referer=rel.get('referer'))
                pipeline.virtual_size=max(8*1024**3,2*int(metadata.get('length') or 0))
                self.backend.attach_pipeline(session_id,pipeline)
            def guarded(callback):
                def invoke(*args,**kwargs):
                    with self._lock:
                        if self._closed or self._generations.get(session_id)!=generation:return
                        current=self.store.get_session(session_id)
                        if not current or current['state']=='stopped':return
                        return callback(*args,**kwargs)
                return invoke
            progress=guarded(progress);done=guarded(done);error=guarded(error);ready=guarded(ready);tick=guarded(tick);source_ready=guarded(source_ready)
            if isinstance(self.backend,ProcessBackend):
                self.backend.start(session_id,source,s['mode'],size if isinstance(size,int) else None,progress,done,error,on_source=source_ready,file_index=s['release'].get('file_index'),season=s['release'].get('season',s['film'].get('season')),episode=s['release'].get('episode',s['film'].get('episode')))
            else:
                self.backend.start(session_id,source,s['mode'],size if isinstance(size,int) else None,progress,done,error)
            self.store.add_event(session_id,'started',{'cast_requested':bool(cast)})
            return self.store.get_session(session_id)
    @serialized
    def checkpoint(self,session_id,position,paused=None):
        import math
        s=self.store.get_session(session_id)
        if not s:raise KeyError(session_id)
        if s.get('progress',{}).get('target')!='phone':raise ValueError('Session is not a phone playback')
        if isinstance(position,bool) or not isinstance(position,(int,float)) or not math.isfinite(position) or position<0:raise ValueError('Invalid playback position')
        pipeline=getattr(self.backend,'_jobs',{}).get(session_id,{}).get('pipeline')
        if not pipeline or pipeline.stop_event.is_set():raise RuntimeError('Phone pipeline is not active')
        position=max(pipeline.base,min(float(position),pipeline.seconds))
        with pipeline.lock:pipeline.position=position
        state=s['state']
        if paused is not None:
            if not isinstance(paused,bool):raise ValueError('paused must be boolean')
            state='paused' if paused else 'playing'
        if state in ('stopped','error','needs_space'):return s
        self.store.update_progress(session_id,position)
        return self.store.update_session(session_id,state=state)
    def status(self,session_id): return self.store.get_session(session_id)
    @serialized
    def seek(self,session_id,position):
        """Real seek: restart the mux at the new second (server-side -ss); the TV gets the new stream, not a guess inside the old one."""
        import math
        s=self.status(session_id)
        if not s:raise KeyError(session_id)
        if isinstance(position,bool) or not isinstance(position,(int,float)) or not math.isfinite(position) or position<0:raise ValueError('Invalid seek position')
        dur=s.get('duration')
        if isinstance(dur,(int,float)) and dur>0:position=min(float(position),max(0.0,dur-5))
        pipeline=getattr(self.backend,'_jobs',{}).get(session_id,{}).get('pipeline')
        if pipeline and not pipeline.stop_event.is_set():
            with pipeline.lock:starts=[r for r in pipeline.records if r['path'].is_file()]
            if starts and starts[0]['start']<=position<=pipeline.seconds-2 and (s.get('progress') or {}).get('target')=='phone':
                return {**s,'seek':{'in_buffer':True,'position':position}}
        self.store.update_progress(session_id,float(position))
        if not hasattr(self.backend,'restart_stream'):return self.store.get_session(session_id)
        self._casts.discard(session_id)
        self.store.update_session(session_id,state='buffering',buffer={'ready':False,'ready_seconds':0})
        self.backend.restart_stream(session_id)
        self.store.add_event(session_id,'seek',{'position':float(position)})
        return {**self.store.get_session(session_id),'seek':{'in_buffer':False,'position':float(position)}}
    @serialized
    def select_audio(self,session_id,track=None,offset=None):
        """Switch embedded track or nudge an external voice; restarts the mux at the current second."""
        s=self.status(session_id)
        if not s:raise KeyError(session_id)
        audio=dict(s.get('audio') or {'kind':'embedded'})
        if track is not None:
            if isinstance(track,bool) or not isinstance(track,int) or not 0<=track<64:raise ValueError('Invalid audio track')
            audio['track']=track
        if offset is not None:
            if isinstance(offset,bool) or not isinstance(offset,(int,float)) or abs(offset)>600:raise ValueError('Invalid audio offset')
            audio['offset']=float(offset)
        self.store.update_session(session_id,audio=audio)
        return self.seek(session_id,float(s.get('position') or 0))
    def downloads(self):return sorted(self._downloads)
    @serialized
    def pause(self,session_id):
        if not self.status(session_id):raise KeyError(session_id)
        if not self.backend.pause(session_id):raise RuntimeError('Acquisition adapter could not pause this session')
        return self.store.update_session(session_id,state='paused')
    @serialized
    def resume(self,session_id):
        s=self.status(session_id)
        if not s:raise KeyError(session_id)
        if s['state']!='paused':return s
        if not self.backend.resume(session_id):raise RuntimeError('Acquisition adapter could not resume this session')
        if session_id in self._cast_requests and session_id not in self._casts and s.get('buffer',{}).get('ready'):
            self.backend.cast(session_id);self._casts.add(session_id)
        return self.store.update_session(session_id,state='playing' if session_id in self._casts else ('completed' if s.get('progress',{}).get('complete') else 'acquiring'))
    @serialized
    def stop(self,session_id):
        self._generations[session_id]=self._generations.get(session_id,0)+1
        self._casts.discard(session_id);self._cast_requests.discard(session_id);self._phone_requests.discard(session_id);self._downloads.discard(session_id)
        if self._active==session_id:self._active=None
        self.store.update_session(session_id,state='stopped');self.backend.stop(session_id)
        self.store.add_event(session_id,'stopped');return self.store.get_session(session_id)
    @serialized
    def close(self):
        self._closed=True; self.backend.close(); self._pool.shutdown(wait=False,cancel_futures=True)
