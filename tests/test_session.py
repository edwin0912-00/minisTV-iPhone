import tempfile, unittest
from pathlib import Path
from app_core.store import Store
from app_core.session import SessionManager

class Backend:
 def __init__(self,ok=True): self.ok=ok; self.args=None; self.stopped=[]
 def preflight(self,*a): return {'ok':self.ok,'free_bytes':10,'required_bytes':20}
 def start(self,*args): self.args=args
 def stop(self,s): self.stopped.append(s)
 def close(self): pass

class SessionTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); self.store=Store(Path(self.tmp.name)/'db.sqlite'); self.backend=Backend(); self.m=SessionManager(self.store,Path(self.tmp.name)/'state',self.backend)
 def tearDown(self): self.m.close(); self.store.close(); self.tmp.cleanup()
 def payload(self,**extra):
  p={'film':{'title':'Example'},'release':{'source':'https://example.invalid/video','hash':'abc','size_bytes':100},'mode':'keep','audio':{'kind':'embedded','track':0}}; p.update(extra); return p
 def test_prepare_preserves_release_and_unverified_alignment(self):
  s=self.m.prepare(self.payload()); self.assertEqual(s['release']['hash'],'abc'); self.assertEqual(s['state'],'metadata'); self.assertFalse(s['alignment']['verified'])
 def test_space_failure_precedes_file_work(self):
  self.backend.ok=False; s=self.m.prepare(self.payload()); self.assertEqual(s['state'],'needs_space'); self.assertIsNone(self.backend.args)
 def test_missing_external_voice_explicit_verification(self):
  s=self.m.prepare(self.payload(audio={'kind':'external','provider_id':'p'})); self.assertEqual(s['state'],'needs_verification')
 def test_command_scheme_rejected(self):
  with self.assertRaises(ValueError): self.m.prepare(self.payload(release={'source':'; rm -rf /'}))
 def test_start_explicit_cast_and_stop(self):
  s=self.m.prepare(self.payload()); out=self.m.start(s['id'],cast=False); self.assertEqual(out['state'],'acquiring'); self.assertEqual(self.backend.args[0],s['id']); self.assertEqual(self.m.stop(s['id'])['state'],'stopped')
 def test_phone_target_is_persisted_without_cast_request(self):
  s=self.m.prepare(self.payload()); out=self.m.start(s['id'],target='phone')
  self.assertEqual(out['progress']['target'],'phone');self.assertEqual(out['state'],'acquiring')
  self.assertFalse(hasattr(self.backend,'cast'))
 def test_torrent_does_not_fallback(self):
  s=self.m.prepare(self.payload(release={'magnet':'magnet:?xt=urn:btih:abc','hash':'abc','url':'https://example.invalid/tracker-page'})); self.assertEqual(s['state'],'metadata'); self.assertEqual(s['release']['source'],'magnet:?xt=urn:btih:abc'); self.assertIsNone(s['error'])
if __name__=='__main__': unittest.main()
