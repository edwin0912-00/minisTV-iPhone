"""Opt-in real torrent/app smoke test. No TV RPCs, no bundled media."""
import argparse,hashlib,ipaddress,json,os,sys,tempfile,threading,time,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from app_core.store import Store
from app_core.session import SessionManager
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--torrent',type=Path,required=True);p.add_argument('--mode',choices=('bounded','keep'),default='bounded');p.add_argument('--resume',type=float,default=0);p.add_argument('--timeout',type=int,default=120);p.add_argument('--base-port',type=int,default=18911);p.add_argument('--bind-host',default='127.0.0.1');p.add_argument('--max-bytes',type=int,default=200*1024**2);p.add_argument('--expected-sha256');a=p.parse_args()
if not a.torrent.is_file() or not 1024<=a.base_port<=65530:p.error('Provide a torrent file and unprivileged test ports')
ip=ipaddress.ip_address(a.bind_host)
if ip.version!=4 or ip.is_unspecified or not (ip.is_loopback or ip.is_private):p.error('Bind only to loopback or your private Wi-Fi address')
os.environ.update(MINIS_TV_SOURCE_PORT=str(a.base_port),MINIS_TV_STREAM_PORT=str(a.base_port+2),MINIS_TV_HOST_IP=a.bind_host,MINIS_TV_BIND_IP=a.bind_host)
source=a.torrent.resolve().as_uri()
with tempfile.TemporaryDirectory(prefix='ministv-e2e-') as temp:
 store=Store(Path(temp)/'state.sqlite3');manager=SessionManager(store,Path(temp)/'runtime');original=manager.backend.preflight
 def budget(sid,mode,size):
  if size and size>a.max_bytes:return {'ok':False,'required_bytes':size,'free_bytes':a.max_bytes,'reason':'test sample exceeds explicit budget'}
  return original(sid,mode,size)
 manager.backend.preflight=budget
 try:
  s=manager.prepare({'film':{'title':'Public sample integration test'},'release':{'source':source},'mode':a.mode,'audio':{'kind':'embedded','track':0}});store.update_progress(s['id'],a.resume);manager.start(s['id'],cast=False)
  deadline=time.monotonic()+a.timeout
  while time.monotonic()<deadline:
   s=manager.status(s['id'])
   if s['state'] in ('error','needs_space','needs_verification'):raise RuntimeError(s['error'])
   if (a.mode=='keep' and s['progress'].get('complete')) or (a.mode=='bounded' and s['buffer'].get('ready')):break
   threading.Event().wait(.25)
  else:raise RuntimeError('Timed out before actual readiness/completion; inspect peer availability')
  proof={'mode':a.mode,'state':s['state'],'position':s['position'],'buffer':s['buffer'],'source_unchanged':s['release']['source']==source,'TV_commands':False}
  if a.mode=='bounded':
   req=urllib.request.Request(s['progress']['stream_url'],headers={'Range':'bytes=0-1023'})
   with urllib.request.urlopen(req,timeout=5) as r:proof.update(http=r.status,bytes=len(r.read()))
   assert proof['http']==206 and proof['bytes']==1024
   manager.pause(s['id']);assert manager.status(s['id'])['state']=='paused';manager.resume(s['id'])
  else:
   retained=Path(s['progress']['path'])
   with retained.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
   proof.update(bytes=retained.stat().st_size,sha256=digest)
   if a.expected_sha256:assert digest==a.expected_sha256
  manager.stop(s['id'])
  if a.mode=='keep':assert retained.is_file()
  print(json.dumps(proof,ensure_ascii=False));print('PASS')
 finally:manager.close();store.close()
