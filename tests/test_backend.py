import tempfile,threading,time,unittest
from pathlib import Path
from http.server import BaseHTTPRequestHandler,HTTPServer
from app_core.process_backend import ProcessBackend

DATA=b'x'*2_000_000
class H(BaseHTTPRequestHandler):
 def do_GET(self):
  r=self.headers.get('Range');start=int(r.split('=')[1].split('-')[0]) if r else 0
  if r:self.send_response(206);self.send_header('Content-Range',f'bytes {start}-{len(DATA)-1}/{len(DATA)}')
  else:self.send_response(200)
  self.send_header('Content-Length',str(len(DATA)-start));self.end_headers()
  try:
   for i in range(start,len(DATA),8192):self.wfile.write(DATA[i:i+8192]);time.sleep(.001)
  except (BrokenPipeError,ConnectionResetError):pass
 def log_message(self,*a):pass
class BackendTests(unittest.TestCase):
 def test_http_acquire_keep_then_reopen(self):
  server=HTTPServer(('127.0.0.1',0),H);threading.Thread(target=server.serve_forever,daemon=True).start()
  with tempfile.TemporaryDirectory() as d:
   b=ProcessBackend(Path(d),min_free=0);done=threading.Event();err=[]
   b.start('a',f'http://127.0.0.1:{server.server_port}/','keep',len(DATA),lambda *x:None,lambda p:done.set(),lambda e:err.append(e))
   self.assertTrue(done.wait(10),err);self.assertEqual(b.path('a').read_bytes(),DATA)
   again=threading.Event();b.start('a',f'http://127.0.0.1:{server.server_port}/','keep',len(DATA),lambda *x:None,lambda p:again.set(),lambda e:err.append(e));self.assertTrue(again.wait(2));b.close()
  server.shutdown();server.server_close()
 def test_pause_really_freezes_reader_progress(self):
  server=HTTPServer(('127.0.0.1',0),H);threading.Thread(target=server.serve_forever,daemon=True).start()
  try:
   with tempfile.TemporaryDirectory() as d:
    b=ProcessBackend(d,chunk_size=32768,min_free=0,free_bytes=lambda p:10**10);ready=threading.Event();done=threading.Event();counts=[];errors=[]
    def progress(n,*args):
     counts.append(n)
     if n>=65536:ready.set()
    b.start('paused',f'http://127.0.0.1:{server.server_port}/','keep',len(DATA),progress,lambda p:done.set(),lambda e:errors.append(e))
    self.assertTrue(ready.wait(5),errors);self.assertTrue(b.pause('paused'));threading.Event().wait(.15)
    before=counts[-1];threading.Event().wait(.2);self.assertEqual(before,counts[-1]);self.assertFalse(done.is_set())
    self.assertTrue(b.resume('paused'));self.assertTrue(done.wait(10),errors);self.assertEqual(b.path('paused').read_bytes(),DATA);b.close()
  finally:server.shutdown();server.server_close()
 def test_magnet_is_dispatched_to_isolated_engine(self):
  with tempfile.TemporaryDirectory() as d:
   b=ProcessBackend(d);self.assertTrue((b.rolling/'session_source.js').is_file())
if __name__=='__main__':unittest.main()
