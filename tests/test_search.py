import json, os, tempfile, threading, time, unittest
from pathlib import Path
from app_core.search import SearchService

class FakeProc:
    def __init__(self, data=None, code=0, stderr=''):
        self.stdout=json.dumps(data or {'items':[],'count':0,'errors':{}})
        self.stderr=stderr; self.returncode=code

class SearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.now=[1000.0]; self.calls=[]; self.gate=threading.Event()
        def runner(args, timeout):
            self.calls.append((args,timeout)); self.gate.wait(1)
            return FakeProc({'items':[{'title':'Sintel','hash':'ABC','size_gb':1,'quality':1080,'audio':['eng'],'magnet':'magnet:?xt=urn:btih:ABC','tracker':'jacred'}], 'errors':{}})
        self.runner=runner
        self.s=SearchService(self.tmp.name, '/fake/tsearch.py', _clock=lambda:self.now[0], _runner=runner)
    def tearDown(self):
        self.gate.set(); self.s.close(); self.tmp.cleanup()
    def done(self,j):
        self.gate.set()
        for _ in range(100):
            x=self.s.get(j['id'])
            if x['state'] in ('done','error'): return x
            time.sleep(.01)
        self.fail('worker did not finish')
    def test_lifecycle_cache_and_verbatim_result(self):
        j=self.s.submit({'query':'Sintel'}); self.assertEqual(j['state'],'queued')
        x=self.done(j); self.assertEqual(x['state'],'done'); self.assertEqual(x['items'][0]['hash'],'ABC')
        self.assertNotIn('--job',self.calls[0][0]); self.assertNotIn('tinytv',self.calls[0][0])
        y=self.s.submit({'query':'Sintel'}); self.assertTrue(y['cached']); self.assertEqual(y['items'],x['items'])
    def test_duplicate_inflight(self):
        self.gate.clear(); a=self.s.submit({'query':'Sintel'}); b=self.s.submit({'query':'Sintel'})
        self.assertEqual(a['id'],b['id']); self.assertLessEqual(len(self.calls),1)
    def test_validation(self):
        for p in ({'query':''},{'query':'x'*181},{'query':'ok','sources':['tinytv']},{'query':'ok','sources':'jacred'}):
            with self.assertRaises(ValueError): self.s.submit(p)
    def test_failure_and_source_health(self):
        self.gate.set(); self.s.close()
        self.s=SearchService(self.tmp.name,'/fake',_clock=lambda:self.now[0],_runner=lambda a,t:FakeProc(code=3))
        j=self.s.submit({'query':'bad'}); x=self.done(j)
        self.assertEqual(x['state'],'error'); self.assertEqual(self.s.sources()[0]['state'],'error')
    def test_private_persistence_and_restart_interrupted(self):
        j=self.s.submit({'query':'Persist'}); self.done(j)
        p=Path(self.tmp.name)/'tinysearch.json'; self.assertTrue(p.exists()); self.assertEqual(p.stat().st_mode & 0o777,0o600)
        self.s.close(); self.s=SearchService(self.tmp.name,'/fake',_clock=lambda:self.now[0],_runner=self.runner)
        self.assertIsNotNone(self.s.get(j['id']))
    def test_gap_uses_clock_without_wait_when_advanced(self):
        self.gate.set(); j=self.s.submit({'query':'one'}); self.done(j)
        self.now[0]+=10
        j2=self.s.submit({'query':'two'}); self.done(j2); self.assertEqual(len(self.calls),2)

if __name__=='__main__': unittest.main()
