import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from app_core.store import Store
from app_core.session import SessionManager
from app_core.process_backend import ProcessBackend
class Pipeline:
 def __init__(self,*args,**kw):self.ready=kw['on_ready'];self.casts=0;self.closed=False
 def cast(self):self.casts+=1
 def stop(self):self.closed=True
class Backend(ProcessBackend):
 def __init__(self,root):super().__init__(root,free_bytes=lambda p:10*1024**3);self.pipeline=None
 def start(self,*args,**kwargs):self.source=kwargs['on_source'];self.done=args[5]
 def attach_pipeline(self,sid,pipeline):self.pipeline=pipeline
 def cast(self,sid):self.pipeline.cast()
 def metrics(self,sid):return {}
 def stop(self,sid):
  if self.pipeline:self.pipeline.stop()
 def close(self):pass
class SessionRaceTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.store=Store(Path(self.tmp.name)/'store.db');self.backend=Backend(Path(self.tmp.name)/'sessions');self.manager=SessionManager(self.store,self.tmp.name,self.backend)
  self.session=self.manager.prepare({'film':{},'release':{'source':'https://example.invalid/media'},'mode':'bounded','audio':{'kind':'embedded'}})
 def tearDown(self):self.manager.close();self.store.close();self.tmp.cleanup()
 def source_ready(self):
  with patch('app_core.stream_pipeline.StreamPipeline',Pipeline):self.backend.source('https://example.invalid/media',{'length':100})
  return self.backend.pipeline
 def test_stop_blocks_late_ready_and_done(self):
  sid=self.session['id'];self.manager.start(sid,cast=True);p=self.source_ready();done=self.backend.done;self.manager.stop(sid)
  p.ready('http://phone.example/live.ts',{'ready':True});done(Path('/not-a-real-file'))
  self.assertEqual(self.store.get_session(sid)['state'],'stopped');self.assertEqual(p.casts,0)
 def test_old_generation_cannot_modify_restarted_session(self):
  sid=self.session['id'];self.manager.start(sid,cast=True);old=self.source_ready();self.manager.stop(sid);self.manager.start(sid,cast=False)
  old.ready('http://phone.example/old.ts',{'ready':True})
  self.assertEqual(self.store.get_session(sid)['state'],'acquiring');self.assertEqual(old.casts,0)
if __name__=='__main__':unittest.main()
