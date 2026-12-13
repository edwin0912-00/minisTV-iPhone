import json, os, sys, tempfile, threading, unittest, urllib.request, urllib.error
from http.server import ThreadingHTTPServer
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from panel import api

class FakeStore:
 def __init__(self): self.items=[];self.settings={}
 def list_sessions(self,limit=50):return self.items[:limit]
 def get_setting(self,k,d=None):return self.settings.get(k,d)
 def set_setting(self,k,v):self.settings[k]=v
class FakeSearch:
 def __init__(self):self.jobs={}
 def submit(self,d):
  j={'id':'abc123','state':'queued','query':d['query'],'items':[],'count':0,'sources':{}};self.jobs[j['id']]=j;return j
 def get(self,i):return self.jobs.get(i)
 def recent(self,n):return list(self.jobs.values())
 def sources(self):return [{'name':'jacred','state':'unknown'}]
class FakeSessions:
 def __init__(self,store):self.store=store;self.targets=[];self.backend=type('B',(),{'_jobs':{}})()
 def prepare(self,d):
  x={'id':'sess1','film':d['film'],'release':d['release'],'mode':d['mode'],'state':'buffering','position':0,'progress':{},'alignment':{'verified':False,'status':'unverified'}};self.store.items.insert(0,x);return x
 def status(self,i):return next((x for x in self.store.items if x['id']==i),None)
 def start(self,i,cast=False,target=None):
  self.targets.append(target or ('tv' if cast else 'download'));x=self.status(i);x['state']='acquiring';x.setdefault('progress',{})['target']=self.targets[-1];return x
 def pause(self,i):x=self.status(i);x['state']='paused';return x
 def resume(self,i):x=self.status(i);x['state']='buffering';return x
 def stop(self,i):x=self.status(i);x['state']='stopped';return x
class State:
 def __init__(self):self.store=FakeStore();self.search=FakeSearch();self.sessions=FakeSessions(self.store)
class APITests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.server=ThreadingHTTPServer(('127.0.0.1',0),api.Handler);cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start();cls.base='http://127.0.0.1:'+str(cls.server.server_port)
 @classmethod
 def tearDownClass(cls):cls.server.shutdown();cls.server.server_close()
 def setUp(self):api._state=State();api.tv_command=lambda *a,**k:(False,'offline')
 def req(self,path,body=None,ctype='application/json'):
  data=None if body is None else json.dumps(body).encode();r=urllib.request.Request(self.base+path,data=data,headers={'Content-Type':ctype} if data is not None else {})
  try:
   with urllib.request.urlopen(r) as x:return x.status,json.loads(x.read())
  except urllib.error.HTTPError as e:return e.code,json.loads(e.read())
 def test_job_and_sources(self):
  code,j=self.req('/api/search/jobs',{'query':'Test'});self.assertEqual(code,202);self.assertEqual(self.req('/api/search/jobs/'+j['id'])[1]['query'],'Test');self.assertEqual(self.req('/api/sources')[0],200)
 def test_explicit_cast_and_history(self):
  code,s=self.req('/api/sessions',{'film':{'title':'Example'},'release':{'source':'https://example.test/a.mp4','title':'Example','size_bytes':1024},'mode':'bounded','audio':{'kind':'embedded'}});self.assertEqual(code,201)
  self.assertEqual(self.req('/api/sessions/'+s['id'],{'action':'start'})[0],400)
  self.assertEqual(self.req('/api/sessions/'+s['id'],{'action':'start','cast':True})[0],200);self.assertEqual(self.req('/api/history')[1]['sessions'][0]['id'],s['id'])
 def test_phone_start_target_does_not_send_tv_command(self):
  calls=[];api.tv_command=lambda *a,**k:calls.append(a) or (False,'unexpected')
  _,s=self.req('/api/sessions',{'film':{'title':'Example'},'release':{'source':'https://example.test/a.mp4'},'mode':'bounded'})
  code,_=self.req('/api/sessions/'+s['id'],{'action':'start','target':'phone'})
  self.assertEqual(code,200);self.assertEqual(api._state.sessions.targets,['phone']);self.assertEqual(calls,[])
 def test_phone_hls_playlist_and_segment_are_scoped(self):
  import tempfile
  from pathlib import Path
  class Pipe:
   def __init__(self,out):self.out=out;self.stop_event=type('E',(),{'is_set':lambda self:False})();
   def refresh(self):pass
  code,s=self.req('/api/sessions',{'film':{'title':'Example'},'release':{'source':'https://example.test/a.mp4'},'mode':'bounded'})
  with tempfile.TemporaryDirectory() as td:
   out=Path(td);(out/'seg000001.ts').write_bytes(b'123');(out/'stream.m3u8').write_text('#EXTM3U\nseg000001.ts\n')
   api._state.sessions.backend._jobs[s['id']]={'pipeline':Pipe(out)}
   r=urllib.request.urlopen(self.base+'/api/sessions/'+s['id']+'/phone.m3u8');body=r.read().decode()
   self.assertEqual(r.headers['Content-Type'],'application/vnd.apple.mpegurl');self.assertIn('/api/sessions/'+s['id']+'/phone/seg000001.ts',body)
   self.assertEqual(urllib.request.urlopen(self.base+'/api/sessions/'+s['id']+'/phone/seg000001.ts').read(),b'123')
   with self.assertRaises(urllib.error.HTTPError):urllib.request.urlopen(self.base+'/api/sessions/'+s['id']+'/phone/seg000002.ts')
 def test_settings_allowlist_and_input_headers(self):
  self.assertEqual(self.req('/api/settings',{'tv_ip':'127.0.0.1','default_mode':'keep'})[0],200)
  self.assertEqual(self.req('/api/settings',{'password':'no'})[0],400)
  self.assertEqual(self.req('/api/settings',{'default_mode':'bogus'},'text/plain')[0],415)
 def test_legacy_remote_and_oversized_query(self):
  self.assertEqual(self.req('/api/remote',{'key':'BAD'})[0],400)
  self.assertEqual(self.req('/api/search',{'query':'x'*181})[0],400)
if __name__=='__main__':unittest.main()
