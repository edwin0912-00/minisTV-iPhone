import tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from app_core.store import Store
from app_core.tiny_playback import TinyPlayback
class Sessions:
 _active=None
 def __init__(self,store):self.store=store;self.prepared=None;self.target=None
 def prepare(self,p):self.prepared=p;return self.store.create_session(p['film'],p['release'],p['mode'],p['audio'])
 def start(self,sid,target=None):self.target=target;return self.store.update_session(sid,state='buffering',buffer={'ready':True,'base':12},progress={'target':target})
 def status(self,sid):return self.store.get_session(sid)
class Voice:
 def resolve(self,*args,**kwargs):return {'status':'ready','url':'https://example.invalid/dub.mp4','label':'Chosen voice'}
class PlaybackTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.store=Store(Path(self.tmp.name)/'db');self.sessions=Sessions(self.store);self.player=TinyPlayback(self.store,self.sessions,Voice())
 def tearDown(self):self.store.close();self.tmp.cleanup()
 def body(self):return {'magnet':'magnet:?xt=urn:btih:0123456789012345678901234567890123456789','film':{'title':'Example series','url':'https://rezka.ag/series/123-example.html','series':True,'season':1,'episode':2},'file_index':7,'from':12}
 def test_exact_source_and_file_go_to_phone_not_tv(self):
  body=self.body();r=self.player.start(body);p=self.sessions.prepared
  self.assertEqual(p['release']['source'],body['magnet']);self.assertEqual((p['release']['season'],p['release']['episode'],p['release']['file_index']),(1,2,7));self.assertEqual(self.sessions.target,'phone');self.assertIn('/phone.m3u8',r['url']);self.assertEqual(r['from'],12)
 def test_external_voice_requires_honest_sync_confirmation(self):
  body=self.body();body['translator']='ua';r=self.player.start(body)
  self.assertEqual(r['status'],'needs_sync_confirmation');self.assertIsNone(self.sessions.prepared)
  body['allow_unverified_sync']=True;r=self.player.start(body);self.assertFalse(r['alignment_verified']);self.assertEqual(self.sessions.prepared['audio']['kind'],'external')
 def test_no_manual_links_required_and_no_random_fallback(self):
  r=self.player.start({'url':'https://example.invalid/movie'});self.assertIn('error',r);self.assertIsNone(self.sessions.prepared)
if __name__=='__main__':unittest.main()
