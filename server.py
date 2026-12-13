from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from pathlib import Path
import re
ROOT=Path(__file__).parent
class Handler(BaseHTTPRequestHandler):
 def do_HEAD(self):self.serve(False)
 def do_GET(self):self.serve(True)
 def serve(self,body):
  if self.path.split('?')[0]!='/video.mp4':self.send_error(404);return
  p=ROOT/'current.mp4'
  if not p.is_file():self.send_error(503,'Video not ready');return
  size=p.stat().st_size;start=0;end=size-1
  rng=self.headers.get('Range')
  if rng:
   m=re.fullmatch(r'bytes=(\d*)-(\d*)',rng)
   if not m:self.send_error(416);return
   a,b=m.groups()
   if not a and not b:self.send_error(416);return
   if a:start=int(a);end=min(int(b),end) if b else end
   else:start=max(0,size-int(b))
   if start>=size or end<start:
    self.send_response(416);self.send_header('Content-Range',f'bytes */{size}');self.end_headers();return
  self.send_response(206 if rng else 200)
  self.send_header('Content-Type','video/mp4');self.send_header('Accept-Ranges','bytes')
  self.send_header('Content-Length',str(end-start+1))
  if rng:self.send_header('Content-Range',f'bytes {start}-{end}/{size}')
  self.send_header('transferMode.dlna.org','Streaming');self.end_headers()
  if body:
   try:
    with p.open('rb') as f:
     f.seek(start);left=end-start+1
     while left:
      data=f.read(min(262144,left))
      if not data:break
      self.wfile.write(data);left-=len(data)
   except (BrokenPipeError,ConnectionResetError):pass
ThreadingHTTPServer(('0.0.0.0',18893),Handler).serve_forever()
