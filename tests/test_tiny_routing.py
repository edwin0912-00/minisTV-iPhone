import importlib.util,tempfile,threading,unittest,urllib.request,json
from pathlib import Path
from http.server import ThreadingHTTPServer
from types import SimpleNamespace
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('tiny_api_test',ROOT/'panel/api.py');api=importlib.util.module_from_spec(spec);spec.loader.exec_module(api)
class RoutingTests(unittest.TestCase):
 def setUp(self):
  class Tiny:
   def dispatch(self,cmd,body=None):return {'command':cmd,'body':body}
   def state(self):return {'cast':{'playing':False},'kino':{}}
  self.old=api._state;self.remote=api._remote_bridge;api._state=SimpleNamespace(tiny=lambda:Tiny());api._remote_bridge=SimpleNamespace(state=lambda s=None:{'connected':False,'cast':{},'kino':{}})
  self.server=ThreadingHTTPServer(('127.0.0.1',0),api.Handler);threading.Thread(target=self.server.serve_forever,daemon=True).start();self.base='http://127.0.0.1:'+str(self.server.server_port)
 def tearDown(self):self.server.shutdown();self.server.server_close();api._state=self.old;api._remote_bridge=self.remote
 def get(self,path):
  with urllib.request.urlopen(self.base+path,timeout=3) as r:return r.read().decode()
 def test_original_cinema_is_default_and_remote_is_separate(self):
  home=self.get('/');self.assertIn('id="cont',home) if False else self.assertIn('async function home()',home)
  self.assertIn('id="pad"',self.get('/?inkino=1'));self.assertIn('id="pad"',self.get('/remote'));self.assertIn('LOCAL CONTROL',self.get('/legacy'))
 def test_kino_api_compatibility_routes(self):
  self.assertEqual(json.loads(self.get('/api/kino/home'))['command'],'kino/home')
  request=urllib.request.Request(self.base+'/api/kino/search',json.dumps({'q':'CatDog'}).encode(),{'Content-Type':'application/json'})
  with urllib.request.urlopen(request) as r:d=json.load(r)
  self.assertEqual(d,{'command':'kino/search','body':{'q':'CatDog'}})
 def test_no_original_files_are_exposed_as_arbitrary_paths(self):
  with self.assertRaises(urllib.error.HTTPError) as err:self.get('/tiny/../../app_core/store.py')
  self.assertEqual(err.exception.code,404)
if __name__=='__main__':unittest.main()
