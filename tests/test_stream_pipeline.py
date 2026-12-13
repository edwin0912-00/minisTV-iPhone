import io,os,threading,unittest
from types import SimpleNamespace
from unittest.mock import patch
from app_core.stream_pipeline import StreamPipeline

class PipelineControlTests(unittest.TestCase):
 def pipeline(self):
  p=StreamPipeline.__new__(StreamPipeline);p.lock=threading.RLock();p.clients=set();p.control_lock=threading.RLock();p.stop_event=threading.Event();p.ready=True;p.url='http://phone.example/session/live.ts';p.uri_owned=False;p.cast_active=False;p.manual_pause=False;p.stopped_producer=False
  p.server=SimpleNamespace(shutdown=lambda:None,server_close=lambda:None);p.log=io.StringIO();p.process=SimpleNamespace(poll=lambda:0,wait=lambda timeout:0,pid=1)
  return p
 def test_failed_play_still_cleans_owned_uri(self):
  p=self.pipeline();calls=[]
  def soap(action,body=''):
   calls.append(action)
   if action=='Play':raise RuntimeError('TV rejected Play')
   return {'TrackURI':p.url} if action=='GetPositionInfo' else {}
  p.soap=soap
  with patch.dict(os.environ,{'MINIS_TV_HOST_IP':'phone.example'}):
   with self.assertRaises(RuntimeError):p.cast()
  self.assertTrue(p.uri_owned);self.assertFalse(p.cast_active);p.stop();self.assertIn('Stop',calls)
 def test_foreign_uri_not_resumed_or_stopped(self):
  p=self.pipeline();p.cast_active=True;p.uri_owned=True;calls=[]
  def soap(action,body=''):calls.append(action);return {'TrackURI':'http://other.example/movie'}
  p.soap=soap
  with self.assertRaises(RuntimeError):p.resume()
  p.stop();self.assertNotIn('Play',calls);self.assertNotIn('Stop',calls)
 def test_stopped_cannot_cast(self):
  p=self.pipeline();p.stop_event.set();p.soap=lambda *a:self.fail('unexpected TV command')
  with self.assertRaises(RuntimeError):p.cast()
 def test_manual_pause_wins_over_buffer_controller(self):
  p=self.pipeline();p.process.poll=lambda:None;p.manual_pause=True
  with patch('app_core.stream_pipeline.os.kill') as kill:
   p.pace(False);self.assertTrue(p.stopped_producer);self.assertEqual(kill.call_count,1)
   p.manual_pause=False;p.pace(False);self.assertFalse(p.stopped_producer);self.assertEqual(kill.call_count,2)
  p.log.close()
if __name__=='__main__':unittest.main()
