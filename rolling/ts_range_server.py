from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from pathlib import Path
import time,re,json,os
D=Path(__file__).parent;ROOT=Path(os.environ.get('HLS_DIR',str(D/'hls')))
class H(BaseHTTPRequestHandler):
 protocol_version='HTTP/1.1'
 def do_HEAD(self):self.serve(False)
 def do_GET(self):self.serve(True)
 def serve(self,body):
  files=sorted(ROOT.glob('seg*.ts')); parts=[];total=0
  for p in files:
   n=p.stat().st_size;parts.append((p,total,n));total+=n
  if self.path.startswith('/status'):
   b=json.dumps({'segments':len(parts),'availableBytes':total}).encode();self.send_response(200);self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b);return
  if not parts:self.send_error(503);return
  # One indefinite HTTP body; internal segment boundaries are invisible to TV.
  continuous=self.path.split('?')[0]=='/continuous.ts'
  compat=self.path.split('?')[0]=='/compat.ts'
  available=total
  if compat:total=8*1024**3
  rng=None if continuous else self.headers.get('Range');start=0;end=None
  if rng:
   m=re.fullmatch(r'bytes=(\d*)-(\d*)',rng)
   if not m:self.send_error(416);return
   a,b=m.groups()
   if not a:start=max(0,total-int(b));end=total-1
   else:start=int(a);end=min(int(b),total-1) if b else total-1
   if start>=(available if compat else total) or end<start:self.send_response(416);self.send_header('Content-Range',f'bytes */{total}');self.send_header('Content-Length','0');self.end_headers();return
  self.send_response(206 if rng else 200);self.send_header('Content-Type','video/mp2ts');self.send_header('Accept-Ranges','bytes');self.send_header('transferMode.dlna.org','Streaming');self.send_header('Connection','close')
  if rng:self.send_header('Content-Range',f'bytes {start}-{end}/{total}');self.send_header('Content-Length',str(end-start+1))
  self.end_headers()
  if not body:return
  try:
   for p,off,n in parts:
    if start>=off+n:continue
    if end is not None and off>end:break
    with p.open('rb') as f:
     f.seek(max(0,start-off));left=min(n,end-off+1) -f.tell() if end is not None else n-f.tell()
     while left>0:
      data=f.read(min(262144,left))
      if not data:break
      self.wfile.write(data);left-=len(data)
   if rng and not (compat and (not b) and a):return
   idx=int(parts[-1][0].stem[3:])+1;deadline=time.monotonic()+180
   while time.monotonic()<deadline:
    p=ROOT/f'seg{idx:06d}.ts'
    if not p.exists():time.sleep(.3);continue
    with p.open('rb') as f:
     while True:
      b=f.read(262144)
      if not b:break
      self.wfile.write(b)
    self.wfile.flush();idx+=1;deadline=time.monotonic()+180
  except (BrokenPipeError,ConnectionResetError,FileNotFoundError):pass
 def log_message(self,fmt,*args):
  with (D/'ts-range.log').open('a') as f:f.write(f'{time.time():.0f} {self.client_address[0]} range={self.headers.get("Range")} {fmt%args}\n')
ThreadingHTTPServer(('0.0.0.0',int(os.environ.get('TS_PORT','18898'))),H).serve_forever()
