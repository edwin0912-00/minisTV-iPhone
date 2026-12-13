#!/usr/bin/env python3
"""Loopback-only minisTV panel; stateful app APIs are local and private."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import os, json, urllib.parse, threading, time, socket, ssl, subprocess, sys, html, urllib.request, xml.etree.ElementTree as ET, math, re, ipaddress
ROOT=Path(__file__).resolve().parent; WORK=ROOT.parent
if str(WORK) not in sys.path:sys.path.insert(0,str(WORK))
TV=os.environ.get('MINIS_TV_IP','127.0.0.1').strip(); TV=TV if len(TV)<=253 and re.fullmatch(r'[A-Za-z0-9.:-]+',TV) and not TV.startswith('-') else '127.0.0.1'; PORT=int(os.environ.get('MINIS_TV_PANEL_PORT','18910'))
SCREEN_PORT=int(os.environ.get('MINIS_TV_SCREEN_PORT','18914'))
SETTINGS_DEFAULTS={'tv_ip':'','tv_name':'','tv_mode':'','tv_control_url':'','tv_rendering_url':'','tv_wake_mac':'','default_mode':'bounded',
                   'catalog_base':'','tmdb_key':'','tinysearch_url':'','ui_lang':'uk','video':{}}
VERSION=int(time.time())
SERVICE='urn:schemas-upnp-org:service:AVTransport:1'; DLNA=f'http://{TV}:38400/upnp/control/mingusavtr'
_lock=threading.Lock();_volume=None
ALLOWED={'KEY_UP','KEY_DOWN','KEY_LEFT','KEY_RIGHT','KEY_OK','KEY_BACK','KEY_HOME','KEY_POWER','KEY_VOLUMEUP','KEY_VOLUMEDOWN','KEY_MUTE','KEY_PLAY','KEY_PAUSE','KEY_STOP','KEY_EXIT','KEY_MENU','KEY_RETURNS'}
def set_tv_host(host,control_url=None,rendering_url=None):
 global TV, DLNA
 if host and (not isinstance(host,str) or not re.fullmatch(r'[A-Za-z0-9.:-]{1,253}',host) or host.startswith('-')):raise ValueError('Invalid TV host')
 TV=host or '127.0.0.1';os.environ['MINIS_TV_IP']=host or '';DLNA=f'http://{TV}:38400/upnp/control/mingusavtr'
 if control_url is not None:os.environ['MINIS_TV_CONTROL_URL']=control_url or ''
 if rendering_url is not None:os.environ['MINIS_TV_RENDERING_URL']=rendering_url or ''

def port_open(port,host='127.0.0.1'):
 try:
  with socket.create_connection((host,port),timeout=.4):return True
 except OSError:return False
def request_json(url,timeout=1):
 with urllib.request.urlopen(url,timeout=timeout) as r:return json.loads(r.read().decode())
def tv_command(key=None,query=False,volume=None):
 global _volume
 try:
  import paho.mqtt.client as mqtt
  cert=Path(os.environ.get('MINIS_TV_CERT',str(ROOT/'certificates/client.pem'))); keyfile=Path(os.environ.get('MINIS_TV_KEY',str(ROOT/'certificates/client.key')))
  if not cert.is_file() or not keyfile.is_file():return False,'TV credentials are not configured'
  cid=os.environ.get('MINIS_TV_CLIENT_ID','minis_tv');ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT);ctx.check_hostname=False;ctx.verify_mode=ssl.CERT_NONE;ctx.set_ciphers('DEFAULT:@SECLEVEL=0');ctx.load_cert_chain(str(cert),str(keyfile))
  c=mqtt.Client(client_id=cid,protocol=mqtt.MQTTv311);c.username_pw_set(os.environ.get('MINIS_TV_MQTT_USER',''),os.environ.get('MINIS_TV_MQTT_PASSWORD',''));c.tls_set_context(ctx);c.tls_insecure_set(True);got=threading.Event();connected={'ok':False}
  def on_connect(client,u,flags,rc,*extra):
   if int(rc)==0:
    connected['ok']=True;client.subscribe('/remoteapp/mobile/#');client.publish(f'/remoteapp/tv/platform_service/{cid}/actions/getvolume','')
    if key:client.publish(f'/remoteapp/tv/remote_service/{cid}/actions/sendkey',key)
    if volume is not None:client.publish(f'/remoteapp/tv/platform_service/{cid}/actions/changevolume',str(volume))
   got.set()
  def on_message(client,u,msg):
   global _volume
   if 'volume' in msg.topic:
    try:_volume=json.loads(msg.payload).get('volume_value',_volume)
    except Exception:pass
  c.on_connect=on_connect;c.on_message=on_message
  with _lock:c.connect(TV,36669,5);c.loop_start();got.wait(2);time.sleep(.15 if query else .04);c.loop_stop();c.disconnect()
  return (True,None) if connected['ok'] else (False,'TV connection unavailable')
 except Exception as e:return False,type(e).__name__
def status():
 ok,err=tv_command(query=True); services=[{'name':'Відео HTTP','port':18893,'up':port_open(18893)},{'name':'Торрент-джерело','port':18894,'up':False},{'name':'HLS-потік','port':18895,'up':False}];src={};hls={}
 try:src=request_json('http://127.0.0.1:18894/status')
 except Exception:pass
 try:hls=request_json('http://127.0.0.1:18895/status')
 except Exception:pass
 services[1]['up']=bool(src);services[2]['up']=bool(hls)
 b={}
 try:b=json.loads((WORK/'rolling/buffer-status.json').read_text())
 except Exception:pass
 state=globals().get('_state');manager=getattr(state,'sessions',None);sid=getattr(manager,'_active',None)
 if sid:
  session=manager.status(sid);backend=getattr(manager,'backend',None);metrics=backend.metrics(sid) if backend else {};job=getattr(backend,'_jobs',{}).get(sid,{});pipeline=job.get('pipeline')
  source_port=int(os.environ.get('MINIS_TV_SOURCE_PORT','18911'));stream_port=int(os.environ.get('MINIS_TV_STREAM_PORT','18913'));stream_up=bool(pipeline and not pipeline.stop_event.is_set())
  services=[{'name':'Сесійне джерело','port':source_port,'up':port_open(source_port)},{'name':'Сесійний потік','port':stream_port,'up':stream_up}]
  progress=session.get('progress',{}) if session else {};src={'active':stream_up or bool(job.get('thread') and job['thread'].is_alive()),'cacheBytes':metrics.get('cache_bytes',0),'totalDownloaded':metrics.get('bytes',progress.get('bytes',0)),'fileLength':metrics.get('total_bytes',progress.get('total_bytes')),'file':session['release'].get('title','Selected source') if session else None,'peers':metrics.get('peers')};hls={}
 return {'tv':{'connected':ok,'volume':_volume,'error':None if ok else err},'services':services,'stream':{'running':bool(src.get('active')) or hls.get('segments',0)>0,'bytes':src.get('cacheBytes',b.get('bytes',0)),'downloaded':src.get('totalDownloaded'),'total':src.get('fileLength'),'source':src.get('file','rolling buffer' if b else None),'peers':src.get('peers')},'checkedAt':int(time.time())}
def soap(action,body='',read=False):
 from app_core.dlna_client import DlnaClient
 ip=os.environ.get('MINIS_TV_IP','');ctrl=os.environ.get('MINIS_TV_CONTROL_URL','')
 if not ctrl and (not ip or ip in ('127.0.0.1','localhost')):raise RuntimeError('TV is not configured')
 return DlnaClient(host=ip,control_url=ctrl,rendering_url=os.environ.get('MINIS_TV_RENDERING_URL',''),timeout=4 if read else 8).call('av',action,body,read=read)
def playback():
 from app_core.dlna_client import xml_map
 d=xml_map(soap('GetPositionInfo',read=True))
 def sec(t):
  try:h,m,s=map(float,(t or '0:0:0').split(':'));return h*3600+m*60+s
  except Exception:return 0
 pos=sec(d.get('RelTime'));dur=sec(d.get('TrackDuration'));low=0;high=dur or pos;live=':18900/compat.ts' in (d.get('TrackURI') or '')
 if live:
  try:c=json.loads((Path(os.environ.get('MINIS_TV_LEGACY_STATE_DIR',str(WORK/'rolling')))/'controller-status.json').read_text());high=c['generatedUntil'];low=max(0,pos-300)
  except Exception:pass
 base=0;state=globals().get('_state');manager=getattr(state,'sessions',None);sid=getattr(manager,'_active',None)
 backend=getattr(manager,'backend',None);job=getattr(backend,'_jobs',{}).get(sid,{})
 pipeline=job.get('pipeline')
 if pipeline and not pipeline.stop_event.is_set() and d.get('TrackURI')==pipeline.url:
  base=pipeline.base;pos+=base;high=pipeline.seconds;live=True
  with pipeline.lock:starts=[r['start'] for r in pipeline.records if r['path'].is_file()]
  low=min(starts) if starts else base
 return {'position':pos,'duration':dur,'minimum':low,'maximum':high,'live':live,'base':base}

class PanelState:
 def __init__(self):
  from app_core.store import Store
  from app_core.search import SearchService
  from app_core.session import SessionManager
  state=Path(os.environ.get('MINIS_TV_STATE_DIR',WORK/'.local')).expanduser();state.mkdir(mode=0o700,parents=True,exist_ok=True)
  self.store=Store(state/'minis-tv.sqlite3');self.search=SearchService(state/'search',script=WORK/'tsearch.py');self.sessions=SessionManager(self.store,state)
  self.lock=threading.RLock();self.screens={};self.screen_lock=threading.Lock()
  self.apply_settings()
 def apply_settings(self):
  """Settings chosen in the app win over the launch environment: TV, mirror, keys. Nothing here is a hardcoded host."""
  g=self.store.get_setting
  ip=g('tv_ip',None)
  if isinstance(ip,str):
   try:set_tv_host(ip,g('tv_control_url','') or '',g('tv_rendering_url','') or '')
   except ValueError:pass
  for key,env in (('tv_mode','MINIS_TV_MODE'),('tv_name','MINIS_TV_NAME'),('tv_wake_mac','MINIS_TV_WAKE_MAC'),('catalog_base','MINIS_TV_CATALOG_BASE'),('tmdb_key','MINIS_TV_TMDB_KEY'),('tinysearch_url','MINIS_TV_TINYSEARCH_URL'),('ui_lang','MINIS_TV_UI_LANG')):
   v=g(key,None)
   if isinstance(v,str):os.environ[env]=v
  for attr in ('_tiny','_player'):
   if hasattr(self,attr):delattr(self,attr)
 def onboarding(self):
  if not hasattr(self,'_onboarding'):
   from app_core.onboarding import OnboardingManager
   self._onboarding=OnboardingManager(self.store,on_select=lambda upd:self.apply_settings(),state_dir=self.sessions.state_dir)
  return self._onboarding
 def screen_list(self):
  now=time.time()
  with self.screen_lock:return [{'id':k,'name':v.get('name') or 'Браузер ТВ','online':now-v.get('seen',0)<12} for k,v in self.screens.items()]
 def tiny(self):
  if not hasattr(self,'_tiny'):
   from app_core.tiny_compat import TinyCompat
   self._tiny=TinyCompat(self.store,self.search,self.sessions)
   self._tiny.screens_provider=lambda:{'screens':self.screen_list(),'pair':screen_url()}
   self._tiny.player=self.player()
   if self._tiny.voices and os.environ.get('MINIS_TV_CATALOG_BASE'):self._tiny.voices.allow_host(urllib.parse.urlsplit(os.environ['MINIS_TV_CATALOG_BASE']).hostname or '')
  return self._tiny
 def library(self):
  if not hasattr(self,'_library'):
   from app_core.tiny_library import LocalLibrary
   self._library=LocalLibrary(self.store,self.sessions)
  return self._library
 def player(self):
  if not hasattr(self,'_player'):
   from app_core.tiny_playback import TinyPlayback
   from app_core.voices import VoiceService
   self._player=TinyPlayback(self.store,self.sessions,self._tiny.voices if hasattr(self,'_tiny') else VoiceService())
  return self._player
 def close(self):
  self.sessions.close();self.search.close();self.store.close()
_state=None;_state_lock=threading.Lock()
def appstate():
 global _state
 with _state_lock:
  if _state is None:_state=PanelState()
  return _state
_remote_bridge=None
def tiny_bridge():
 global _remote_bridge
 if _remote_bridge is None:
  from app_core.tiny_remote import RemoteBridge
  _remote_bridge=RemoteBridge(appstate,status,playback,soap,tv_command)
 return _remote_bridge
def tiny_state(state=None):return tiny_bridge().state(state)
def tiny_remote(command,body):return tiny_bridge().command(command,body)

def screen_url():
 host=os.environ.get('MINIS_TV_HOST_IP','')
 return f'http://{host}:{SCREEN_PORT}/screen' if host and host not in ('127.0.0.1','localhost') else ''
def screen_send(s,body):
 """Paired TV-browser screen: the phone tells it what to play; the TV browser polls the LAN receiver and plays the HLS itself."""
 sid=str(body.get('id') or '')
 with s.screen_lock:
  if sid not in s.screens:return {'error':'Екран не знайдено. Відкрийте адресу приймача в браузері ТВ.'}
 url=body.get('url') or ''
 if not url and str(body.get('magnet') or '').startswith('magnet:?'):
  r=s.player().start({'magnet':body['magnet'],'film':{'title':body.get('title') or 'Торент'},'from':body.get('from') or 0},target='phone')
  if r.get('error'):return r
  url=r['url'];body={**body,'from':r.get('from',0)}
 if not re.fullmatch(r'/api/sessions/[A-Za-z0-9_-]{1,100}/phone\.m3u8',url):return {'error':'Для екрана потрібен локальний потік сесії'}
 with s.screen_lock:
  sc=s.screens[sid];sc['seq']=sc.get('seq',0)+1;sc['cmd']={'seq':sc['seq'],'action':'play','url':url,'title':str(body.get('title') or '')[:200],'from':float(body.get('from') or 0)}
 return {'ok':True,'screen':sid}
def screen_command(s,body):
 sid=str(body.get('id') or '');action=body.get('action')
 if action not in ('pause','play','seek','stop','volume'):raise ValueError('Unsupported screen action')
 with s.screen_lock:
  sc=s.screens.get(sid)
  if not sc:return {'error':'Екран не знайдено'}
  sc['seq']=sc.get('seq',0)+1;cmd=dict(sc.get('cmd') or {});cmd.update(seq=sc['seq'],action=action,value=body.get('value'));sc['cmd']=cmd
 return {'ok':True}
class LanScreenHandler(BaseHTTPRequestHandler):
 """LAN-facing, read-only receiver for a TV browser: the page, a poll, and the session's own HLS. No state-changing API here."""
 def log_message(self,*a):pass
 def _send(self,code,raw,typ):
  self.send_response(code);self.send_header('Content-Type',typ);self.send_header('Cache-Control','no-store');self.send_header('Access-Control-Allow-Origin','*');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
 def do_GET(self):
  p=urllib.parse.urlsplit(self.path);q={k:v[-1] for k,v in urllib.parse.parse_qs(p.query).items()}
  try:
   if p.path in ('/','/screen'):return self._send(200,(ROOT/'tiny/screen.html').read_bytes(),'text/html; charset=utf-8')
   s=appstate()
   if p.path=='/api/screen/poll':
    sid=q.get('id','')
    if not re.fullmatch(r'[A-Za-z0-9_-]{6,64}',sid):return self._send(400,b'{}','application/json')
    with s.screen_lock:
     sc=s.screens.setdefault(sid,{'name':(q.get('name') or 'Браузер ТВ')[:60]});sc['seen']=time.time()
     for k in ('pos','dur'):
      try:sc[k]=float(q[k])
      except (KeyError,ValueError):pass
     sc['paused']=q.get('paused')=='1';cmd=sc.get('cmd') or {}
    return self._send(200,json.dumps({'cmd':cmd,'name':sc['name']},ensure_ascii=False).encode(),'application/json')
   m=re.fullmatch(r'/api/sessions/([A-Za-z0-9_-]{1,100})/phone(?:\.m3u8|/seg([0-9]{6})\.ts)',p.path)
   if m:
    job=getattr(s.sessions.backend,'_jobs',{}).get(m[1],{});pipeline=job.get('pipeline')
    if not pipeline or pipeline.stop_event.is_set():return self._send(503,b'{}','application/json')
    from app_core.phone_player import segment_path, rewrite_playlist
    if m[2]:return self._send(200,segment_path(pipeline.out,'seg'+m[2]+'.ts').read_bytes(),'video/mp2t')
    return self._send(200,rewrite_playlist((pipeline.out/'stream.m3u8').read_text(),m[1]).encode(),'application/vnd.apple.mpegurl')
   return self._send(404,b'{}','application/json')
  except (OSError,ValueError):return self._send(404,b'{}','application/json')
def poster_bytes(q):
 """tinyTV /poster: the cover by its link, else IMDb's suggestion image by id or name; cached on disk, public hosts only."""
 import hashlib
 from app_core.voices import _private_host
 key=hashlib.sha256(json.dumps([q.get('u',''),q.get('i',''),q.get('t',''),q.get('y','')]).encode()).hexdigest()[:32]
 root=Path(os.environ.get('MINIS_TV_STATE_DIR',WORK/'.local')).expanduser()/'posters';root.mkdir(mode=0o700,parents=True,exist_ok=True);p=root/key
 if p.is_file():return p.read_bytes()
 def get(url,limit=3_000_000):
  u=urllib.parse.urlsplit(url)
  if u.scheme not in ('http','https') or not u.hostname or _private_host(u.hostname):return None
  req=urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Safari/604.1'})
  with urllib.request.urlopen(req,timeout=8) as r:
   return r.read(limit) if r.headers.get_content_type().startswith(('image/','application/json')) else None
 raw=None
 try:
  if q.get('u'):raw=get(q['u'])
  if not raw:
   name=q.get('i') if re.fullmatch(r'tt\d{6,10}',q.get('i','')) else re.sub(r'[^a-z0-9]+','_',(q.get('o') or q.get('t') or '').lower()).strip('_')
   if name:
    j=json.loads(get(f'https://v2.sg.media-imdb.com/suggestion/{name[0]}/{name}.json') or b'{}')
    rows=[r for r in j.get('d',[]) if (r.get('i') or {}).get('imageUrl')]
    y=q.get('y','');rows=[r for r in rows if not y or str(r.get('y'))==y] or rows
    if rows:raw=get(rows[0]['i']['imageUrl'].replace('._V1_.','._V1_UX342_.'))
 except Exception:raw=None
 if raw:p.write_bytes(raw)
 return raw
class Handler(BaseHTTPRequestHandler):
 def log_message(self,*a):pass
 def send_json(self,obj,code=200):
  raw=json.dumps(obj,ensure_ascii=False,allow_nan=False).encode();self.send_response(code);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
 def _loopback(self):
  try:return ipaddress.ip_address(self.client_address[0]).is_loopback
  except Exception:return self.client_address[0]=='localhost'
 def _state_guard(self):
  import ipaddress
  host=self.headers.get('Host','').split(':')[0].strip('[]')
  # Opt-in for the owner's own authenticated tunnel (e.g. `bb connect expose`): the tunnel is the loopback peer.
  trusted=[h.strip().lower() for h in os.environ.get('MINIS_TV_TRUSTED_HOSTS','').split(',') if h.strip()]
  if self._loopback() and host.lower() in trusted:
   if self.headers.get_content_type()!='application/json':self.send_json({'error':'Content-Type must be application/json'},415);return False
   return True
  if not self._loopback() or host not in ('127.0.0.1','localhost','::1'):self.send_json({'error':'Loopback access required'},403);return False
  origin=self.headers.get('Origin')
  if origin:
   u=urllib.parse.urlsplit(origin)
   if u.hostname not in ('127.0.0.1','localhost','::1') or u.scheme not in ('http','https'):self.send_json({'error':'Origin rejected'},403);return False
  if self.headers.get_content_type()!='application/json':self.send_json({'error':'Content-Type must be application/json'},415);return False
  return True
 def _body(self):
  n=int(self.headers.get('Content-Length','0'))
  if n<1 or n>1000000:raise ValueError('Request body must be 1–1000000 bytes')
  d=json.loads(self.rfile.read(n))
  if not isinstance(d,dict):raise ValueError('JSON body must be an object')
  return d
 def do_GET(self):
  p=urllib.parse.urlsplit(self.path);path=p.path
  if path=='/api/status':return self.send_json(status())
  if path=='/poster':
   raw=poster_bytes({k:v[-1] for k,v in urllib.parse.parse_qs(p.query).items()})
   if not raw:return self.send_error(404)
   self.send_response(200);self.send_header('Content-Type','image/jpeg');self.send_header('Cache-Control','public, max-age=604800');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw);return
  if path=='/api/playback':
   try:return self.send_json(playback())
   except Exception:return self.send_json({'error':'TV playback status unavailable'},502)
  try:
   if path.startswith('/api/'):
    s=appstate()
    if path=='/api/kino/media':return self.send_json(s.library().dispatch('kino/media',{k:v[-1] for k,v in urllib.parse.parse_qs(p.query).items()}))
    if path.startswith('/api/kino/'):return self.send_json(s.tiny().dispatch(path[5:],{k:v[-1] for k,v in urllib.parse.parse_qs(p.query).items()} if p.query else None))
    if path=='/api/state':return self.send_json(tiny_state(s))
    if path=='/api/version':return self.send_json({'v':VERSION,'name':'minisTV'})
    if path=='/api/onboarding':return self.send_json({**s.onboarding().status(),'screen_url':screen_url()})
    if path=='/api/screen':return self.send_json({'screens':s.screen_list(),'pair':screen_url()})
    if path=='/api/search/jobs':return self.send_json({'jobs':s.search.recent(30)})
    m=re.fullmatch(r'/api/search/jobs/([A-Za-z0-9_-]{1,100})',path)
    if m:
     j=s.search.get(m[1]);return self.send_json(j or {'error':'Search job not found'},200 if j else 404)
    if path=='/api/sources':return self.send_json({'sources':s.search.sources()})
    if path=='/api/sessions':return self.send_json({'sessions':s.store.list_sessions(100)})
    if path=='/api/history':return self.send_json({'sessions':s.store.list_sessions(100)})
    m=re.fullmatch(r'/api/sessions/([A-Za-z0-9_-]{1,100})/phone(?:\.m3u8|/seg([0-9]{6})\.ts)',path)
    if m:
     sid=m[1];s.sessions.status(sid)
     if not s.sessions.status(sid):return self.send_json({'error':'Session not found'},404)
     job=getattr(s.sessions.backend,'_jobs',{}).get(sid,{});pipeline=job.get('pipeline')
     if not pipeline or pipeline.stop_event.is_set():return self.send_json({'error':'Phone stream is not available yet'},503)
     from app_core.phone_player import segment_path, rewrite_playlist
     if m[2]:
      try:raw=segment_path(pipeline.out,'seg'+m[2]+'.ts').read_bytes()
      except (OSError,ValueError):return self.send_error(404)
      self.send_response(200);self.send_header('Content-Type','video/mp2t');self.send_header('Cache-Control','private, no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw);return
     try:
      raw=rewrite_playlist((pipeline.out/'stream.m3u8').read_text(),sid).encode()
     except Exception:return self.send_json({'error':'Phone playlist unavailable'},503)
     self.send_response(200);self.send_header('Content-Type','application/vnd.apple.mpegurl');self.send_header('Cache-Control','private, no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw);return
    m=re.fullmatch(r'/api/sessions/([A-Za-z0-9_-]{1,100})',path)
    if m:
     x=s.sessions.status(m[1]);return self.send_json(x or {'error':'Session not found'},200 if x else 404)
    if path=='/api/settings':
     g=s.store.get_setting;settings={k:g(k,d) for k,d in SETTINGS_DEFAULTS.items()};settings['tmdb_key']=bool(settings.get('tmdb_key'));settings['tv_ip']=settings['tv_ip'] or os.environ.get('MINIS_TV_IP','')
     settings['limits']={'piece_cache_mib':256,'combined_output_mib':1024,'retain_behind_seconds':300,'mutable':False};return self.send_json(settings)
    if path=='/api/voices':
     q=urllib.parse.parse_qs(p.query);url=q.get('url',[''])[0]
     if q.get('browser',['false'])[0]=='true' and self.headers.get('X-MinisTV-Client')!='local-panel':return self.send_json({'error':'Explicit local panel browser request required'},403)
     if len(url)>2048:return self.send_json({'error':'URL too long'},400)
     try:from app_core.voices import VoiceService
     except ImportError:return self.send_json({'status':'unsupported','voices':[],'message':'Voice provider module is not installed'})
     result=VoiceService().discover(url,use_browser=q.get('browser',['false'])[0]=='true');return self.send_json(result)
    return self.send_json({'error':'Not found'},404)
   files={'/':'tiny/phone.html' if urllib.parse.parse_qs(p.query).get('inkino') else 'tiny/kino.html','/index.html':'tiny/kino.html','/kino':'tiny/kino.html','/remote':'tiny/phone.html','/tiny':'tiny/phone.html','/np.js':'tiny/np.js','/setup':'tiny/setup.html','/screen':'tiny/screen.html','/manifest.json':'tiny/manifest.json','/legacy':'index.html','/style.css':'style.css','/app.js':'app.js'};name=files.get(path)
   if not name:return self.send_error(404)
   raw=(ROOT/name).read_bytes();typ={'html':'text/html; charset=utf-8','css':'text/css; charset=utf-8','js':'application/javascript; charset=utf-8','json':'application/manifest+json'}[name.rsplit('.',1)[-1]]
   self.send_response(200);self.send_header('Content-Type',typ);self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
  except Exception as e:self.send_json({'error':'Service unavailable: '+type(e).__name__},503)
 def do_POST(self):
  path=urllib.parse.urlsplit(self.path).path
  if not self._state_guard():return
  try:
   d=self._body()
   if path in ('/api/kino/screens','/api/kino/screens/send'):
    s=appstate()
    if path.endswith('/send'):return self.send_json(screen_send(s,d))
    with s.screen_lock:
     if d.get('remove'):s.screens.pop(str(d['remove']),None)
     if d.get('rename') and str(d['rename']) in s.screens:s.screens[str(d['rename'])]['name']=str(d.get('name') or '')[:60]
    return self.send_json({'screens':s.screen_list(),'pair':screen_url()})
   if path in ('/api/kino/here/start','/api/kino/prepare'):return self.send_json(appstate().player().start(d,target='phone'))
   if path=='/api/kino/torrent/use':return self.send_json(appstate().player().start(d,target='tv'))
   if path=='/api/kino/media/progress' and not d.get('path'):return self.send_json(appstate().player().progress(d))
   if path in ('/api/kino/media','/api/kino/media/phone','/api/kino/media/play','/api/kino/media/progress'):return self.send_json(appstate().library().dispatch(path[5:],d))
   if path.startswith('/api/kino/'):return self.send_json(appstate().tiny().dispatch(path[5:],d))
   if path in ('/api/key','/api/power','/api/volume','/api/cast/pause','/api/cast/seek','/api/cast/stop'):return self.send_json(tiny_remote(path[5:],d))
   if path=='/api/remote':
    k=d.get('key')
    if k not in ALLOWED:return self.send_json({'error':'Button not allowed'},400)
    ok,e=tv_command(k);return self.send_json({'ok':True} if ok else {'error':'TV command failed'},200 if ok else 502)
   if path=='/api/dlna':
    a=d.get('action')
    if a in ('Pause','Play','Stop'):soap(a,'<Speed>1</Speed>' if a=='Play' else '');return self.send_json({'ok':True,'message':'DLNA request accepted'})
    if a=='PlayURL':
     url=str(d.get('url','')).strip();u=urllib.parse.urlsplit(url)
     if u.scheme not in ('http','https') or not u.hostname or u.username or u.password or len(url)>2048:return self.send_json({'error':'Invalid HTTP(S) URL'},400)
     meta='<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/" xmlns:dc="http://purl.org/dc/elements/1.1/"><item id="0" parentID="-1" restricted="1"><dc:title>Minis TV media</dc:title><upnp:class>object.item.videoItem</upnp:class><res protocolInfo="http-get:*:video/mp4:*">'+html.escape(url)+'</res></item></DIDL-Lite>'
     soap('SetAVTransportURI','<CurrentURI>'+html.escape(url)+'</CurrentURI><CurrentURIMetaData>'+html.escape(meta)+'</CurrentURIMetaData>');soap('Play','<Speed>1</Speed>');return self.send_json({'ok':True})
    return self.send_json({'error':'Action not allowed'},400)
   if path=='/api/seek':
    p=playback();target=float(d['target']) if 'target' in d else p['position']+float(d.get('delta',0))
    if not math.isfinite(target):return self.send_json({'error':'Invalid position'},400)
    target=int(max(p['minimum'],min(target,max(p['minimum'],p['maximum']-2))));relative=max(0,int(target-p.get('base',0)));stamp=f'{relative//3600:02d}:{relative//60%60:02d}:{relative%60:02d}';soap('Seek','<Unit>REL_TIME</Unit><Target>'+stamp+'</Target>');return self.send_json({'ok':True,'target':target})
   if path=='/api/search':
    q=str(d.get('query','')).strip()
    if not q or len(q)>180:return self.send_json({'error':'Query must be 1–180 characters'},400)
    from app_core.search import ALLOWED as SRC
    src=[x for x in (d.get('sources') or ['jacred','apibay','knaben']) if x in SRC] or ['jacred','apibay','knaben']
    j=appstate().search.search_sync({'query':q,'sources':src,'original':str(d.get('original') or '')[:180]},timeout=55)
    return self.send_json({'query':q,'count':len(j.get('items',[])),'items':j.get('items',[])[:int(d.get('top') or 20)],'errors':j.get('errors',[]),'state':j.get('state')},200 if j.get('state')=='done' else 202)
   s=appstate()
   if path.startswith('/api/onboarding/'):
    ob=s.onboarding();step=path.rsplit('/',1)[1]
    if step=='scan':return self.send_json(ob.scan(d.get('ip') or None,d.get('port') if isinstance(d.get('port'),int) else None))
    if step=='diagnose':return self.send_json(ob.diagnose(d))
    if step=='select':return self.send_json({**ob.select(d),'screen_url':screen_url()})
    if step=='test':return self.send_json(ob.send_test())
    if step=='stop-test':ob.stop_test();return self.send_json({'ok':True})
    return self.send_json({'error':'Not found'},404)
   if path=='/api/screen/cmd':return self.send_json(screen_command(s,d))
   if path=='/api/cast/audio':
    sid=d.get('session_id') or getattr(s.sessions,'_active',None)
    if not sid:return self.send_json({'error':'Нічого не грає'})
    return self.send_json(s.sessions.select_audio(sid,track=d.get('track') if isinstance(d.get('track'),int) else d.get('i') if isinstance(d.get('i'),int) else None,offset=d.get('offset')))
   if path=='/api/search/jobs':return self.send_json(s.search.submit(d),202)
   if path=='/api/sessions':return self.send_json(s.sessions.prepare(d),201)
   m=re.fullmatch(r'/api/sessions/([A-Za-z0-9_-]{1,100})',path)
   if m:
    ident=m[1];action=d.get('action')
    if action=='checkpoint':
     pos=d.get('position')
     if isinstance(pos,bool) or not isinstance(pos,(int,float)) or not math.isfinite(pos) or pos<0:return self.send_json({'error':'Invalid playback position'},400)
     current=s.sessions.status(ident)
     if not current:return self.send_json({'error':'Session not found'},404)
     if (current.get('progress') or {}).get('target')!='phone':return self.send_json({'error':'Session is not a phone playback'},409)
     upper=float(current.get('buffer',{}).get('maximum') or current.get('duration') or pos+1)
     pos=min(float(pos),upper)
     return self.send_json(s.sessions.checkpoint(ident,pos,paused=d.get('paused')))
    if action not in ('start','pause','resume','stop'):return self.send_json({'error':'action must be start/pause/resume/stop'},400)
    if action=='start' and 'target' not in d and not isinstance(d.get('cast'),bool):return self.send_json({'error':'Explicit phone/tv/download target required'},400)
    target=d.get('target')
    if target is not None and target not in ('phone','tv','download'):return self.send_json({'error':'target must be phone, tv, or download'},400)
    x=(s.sessions.start(ident,target=target) if target is not None else s.sessions.start(ident,cast=d['cast'])) if action=='start' else getattr(s.sessions,action)(ident)
    return self.send_json(x)
   if path=='/api/settings':
    if 'mode' in d or 'height' in d or 'mbps' in d or 'hdr' in d:  # remote's picture sheet: stored for the UI; copy-only engine never re-encodes
     d={'video':{k:d[k] for k in ('mode','height','hdr','mbps') if k in d},**{k:v for k,v in d.items() if k not in ('mode','height','hdr','mbps')}}
    if set(d)-set(SETTINGS_DEFAULTS):return self.send_json({'error':'Unsupported or secret setting'},400)
    for k,v in d.items():
     if k=='tv_ip' and (not isinstance(v,str) or len(v)>253 or (v and not re.fullmatch(r'[A-Za-z0-9.:-]+',v))):return self.send_json({'error':'Invalid TV host'},400)
     if k=='default_mode' and v not in ('bounded','keep'):return self.send_json({'error':'Invalid default mode'},400)
     if k=='tv_mode' and v not in ('dlna','screen','phone'):return self.send_json({'error':'Invalid TV mode'},400)
     if k=='ui_lang' and v not in ('uk','en'):return self.send_json({'error':'Invalid language'},400)
     if k in ('catalog_base','tinysearch_url','tv_control_url','tv_rendering_url') and v:
      u=urllib.parse.urlsplit(str(v))
      if u.scheme not in ('http','https') or not u.hostname or u.username or u.password:return self.send_json({'error':'URL must be http(s) without credentials'},400)
     if k in ('tmdb_key','tv_name','tv_wake_mac') and not isinstance(v,str):return self.send_json({'error':'Invalid '+k},400)
     if k=='video' and not isinstance(v,dict):return self.send_json({'error':'Invalid video settings'},400)
     s.store.set_setting(k,v)
    getattr(s,'apply_settings',lambda:None)()
    return self.send_json({'ok':True})
   if path=='/api/voices/resolve':
    url=d.get('url','');voice=d.get('voice_id','')
    if not isinstance(url,str) or len(url)>2048 or not isinstance(voice,str) or len(voice)>200:return self.send_json({'error':'Invalid voice selection'},400)
    try:from app_core.voices import VoiceService
    except ImportError:return self.send_json({'status':'unsupported','message':'Voice provider module is not installed'},501)
    return self.send_json(VoiceService().resolve(url,voice,use_browser=d.get('browser') is True))
   return self.send_json({'error':'Not found'},404)
  except KeyError:return self.send_json({'error':'Not found'},404)
  except (ValueError,TypeError,json.JSONDecodeError) as e:return self.send_json({'error':str(e)[:180]},400)
  except Exception as e:return self.send_json({'error':'Request failed: '+type(e).__name__},502)
def main():
 import signal
 if not 1024<=PORT<=65535:raise ValueError('MINIS_TV_PANEL_PORT must be 1024-65535')
 server=ThreadingHTTPServer(('127.0.0.1',PORT),Handler)
 lan=None;host=os.environ.get('MINIS_TV_BIND_IP') or os.environ.get('MINIS_TV_HOST_IP','')
 if host and host not in ('127.0.0.1','localhost'):
  try:
   lan=ThreadingHTTPServer((host,SCREEN_PORT),LanScreenHandler);threading.Thread(target=lan.serve_forever,daemon=True).start()
   print(f'TV browser receiver at http://{host}:{SCREEN_PORT}/screen',flush=True)
  except OSError as e:print('TV browser receiver not started:',e,flush=True)
 def shutdown(*args):
  threading.Thread(target=server.shutdown,daemon=True).start()
  if lan:threading.Thread(target=lan.shutdown,daemon=True).start()
 signal.signal(signal.SIGTERM,shutdown);signal.signal(signal.SIGINT,shutdown)
 print(f'Minis TV panel listening at http://127.0.0.1:{PORT}',flush=True)
 try:server.serve_forever()
 finally:
  server.server_close()
  if _state is not None:_state.close()
if __name__=='__main__':main()
