"""Acceptance contract: original tinyTV history must survive app restart."""
import tempfile,unittest
from pathlib import Path
from app_core.store import Store
from app_core.tiny_compat import TinyCompat
class Voice:
 def discover(self,url,**kw):return {'status':'ready','title':'Example Series','original':'Example Series','voices':[{'id':'ua','label':'Українська','language':'uk'}],'seasons':[{'n':2,'episodes':[4,5]}]}
 def resolve(self,*args,**kwargs):return {'status':'ready','url':'https://rezka.ag/media.mp4'}
class Sessions:
 def __init__(self,store):self.store=store
 def prepare(self,payload):return self.store.create_session(payload['film'],payload['release'],payload['mode'],payload.get('audio'))
 def start(self,sid,target=None):return self.store.update_session(sid,state='buffering',progress={'target':target,'stream_url':'http://local/live.ts'},buffer={'ready':True,'base':37})
 def status(self,sid):return self.store.get_session(sid)
 def checkpoint(self,sid,pos,**kw):return self.store.update_progress(sid,pos)
class Search:pass
class Catalog:
 def search(self,q):return []
class ResumeTests(unittest.TestCase):
 def test_history_and_continue_keep_series_voice_and_second_after_reopen(self):
  with tempfile.TemporaryDirectory() as d:
   db=Path(d)/'db';store=Store(db);c=TinyCompat(store,Search(),Sessions(store),Voice(),Catalog());url='https://rezka.ag/series/comedy/123-example.html'
   result=c.dispatch('kino/stream',{'id':'123','url':url,'title':'Example Series','series':True,'season':2,'episode':4,'translator':'ua','translatorName':'Українська','from':37})
   self.assertEqual(result['url'],f'/api/sessions/{result["session_id"]}/phone.m3u8')
   c.dispatch('kino/progress',{'id':'123','session_id':result['session_id'],'position':80,'absolute':True,'paused':True});store.close()
   store=Store(db)
   try:
    c=TinyCompat(store,Search(),Sessions(store),Voice(),Catalog());history=c.dispatch('kino/home')['history'];self.assertEqual(len(history),1);entry=history[0]
    self.assertEqual((entry['position'],entry['season'],entry['episode'],entry['translator']),(80,2,4,'ua'))
    detail=c.dispatch('kino/title',{'url':url});p=detail['progress'];self.assertEqual((p['position'],p['season'],p['episode'],p['translator']),(80,2,4,'ua'))
   finally:store.close()
if __name__=='__main__':unittest.main()
