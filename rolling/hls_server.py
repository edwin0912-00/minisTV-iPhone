"""Minis TV bounded HLS delivery; only serves generated playlist/segments."""
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from pathlib import Path
import json,re,time,threading,os,signal,urllib.request
D=Path(__file__).parent;OUT=D/('hls2' if (D/'hls2').exists() else 'hls');OUT.mkdir(exist_ok=True)
LIMIT=1024**3
class Handler(BaseHTTPRequestHandler):
 def do_HEAD(self):self.serve(False)
 def do_GET(self):self.serve(True)
 def serve(self,body):
  name=self.path.split('?')[0].strip('/')
  if name=='live.ts':
   self.send_response(200);self.send_header('Content-Type','video/mp2t');self.send_header('transferMode.dlna.org','Streaming');self.send_header('Connection','close');self.end_headers()
   if not body:return
   files=sorted(OUT.glob('seg*.ts'))
   idx=int(files[0].stem[3:]) if files else 0
   deadline=time.monotonic()+180
   try:
    while True:
     p=OUT/f'seg{idx:06d}.ts'
     if not p.exists():
      if time.monotonic()>deadline:break
      time.sleep(.25);continue
     with p.open('rb') as f:
      while True:
       data=f.read(262144)
       if not data:break
       self.wfile.write(data)
     self.wfile.flush();idx+=1;deadline=time.monotonic()+180
   except (BrokenPipeError,ConnectionResetError,FileNotFoundError):pass
   return
  if name=='status':
   raw=json.dumps(status()).encode();typ='application/json'
  elif re.fullmatch(r'(stream\.m3u8|seg\d+\.ts)',name):
   p=OUT/name
   try:raw=p.read_bytes()
   except FileNotFoundError:self.send_error(404);return
   typ='application/vnd.apple.mpegurl' if name.endswith('m3u8') else 'video/mp2t'
  else:self.send_error(404);return
  self.send_response(200);self.send_header('Content-Type',typ);self.send_header('Content-Length',str(len(raw)));self.send_header('Cache-Control','no-store');self.end_headers()
  if body:
   try:self.wfile.write(raw)
   except (BrokenPipeError,ConnectionResetError):pass
 def log_message(self,fmt,*args):
  with (D/'hls-access.log').open('a') as f:f.write(f'{time.time():.0f} {self.client_address[0]} {fmt%args}\n')
def status():
 files=list(OUT.glob('*'))+list((D/'hls').glob('*')) if OUT.name!='hls' else list(OUT.glob('*'))
 cache=list((D/'pieces').rglob('*'))
 size=sum(p.stat().st_size for p in files+cache if p.is_file())
 return {'bytes':size,'cap':LIMIT,'segments':len(list(OUT.glob('seg*.ts'))),'time':time.time()}
def guard():
 while True:
  try:
   s=status();(D/'buffer-status.json').write_text(json.dumps(s))
   if s['bytes']>LIMIT-32*1024**2:
    for name in ('mux.pid','source.pid'):
     try:os.kill(int((D/name).read_text()),signal.SIGTERM)
     except (OSError,ValueError):pass
    (D/'buffer-error.txt').write_text('Stopped before total hard cap');return
  except Exception as e:(D/'guard-error.txt').write_text(str(e))
  time.sleep(2)
threading.Thread(target=guard,daemon=True).start()
ThreadingHTTPServer(('0.0.0.0',18895),Handler).serve_forever()
