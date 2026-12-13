#!/usr/bin/env python3
"""Bounded rolling fragmented-MP4 relay from local MPEG-TS live input."""
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from collections import deque
from pathlib import Path
import subprocess,threading,time,json,os,struct,sys
D=Path(__file__).parent; OUT=D/'fmp4'; OUT.mkdir(exist_ok=True)
URL=os.environ.get('FMP4_INPUT','http://127.0.0.1:18895/live.ts')
BIN=os.environ.get('FFMPEG_BIN','/usr/local/bin/ffmpeg-ish'); CAP=128*1024*1024; MAX_CLIENTS=2
lock=threading.Condition(); init=bytearray(); frags=deque(); used=0; seq=0; alive=True; err=''; clients=0

def consume():
 global used,seq,alive,err
 cmd=[BIN,'-hide_banner','-loglevel','warning','-i',URL,'-map','0:v:0','-map','0:a:0?','-c','copy','-bsf:a','aac_adtstoasc','-tag:v','hvc1','-movflags','empty_moov+frag_keyframe+default_base_moof','-f','mp4','pipe:1']
 try:
  p=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=open(OUT/'ffmpeg.log','ab'),bufsize=0)
  def exact(n):
   b=bytearray()
   while len(b)<n:
    x=p.stdout.read(n-len(b))
    if not x:return None
    b+=x
   return bytes(b)
  pending=bytearray()
  while True:
   h=exact(8)
   if not h:break
   size,typ=struct.unpack('>I4s',h)
   if size==1:
    x=exact(8)
    if not x:break
    size=struct.unpack('>Q',x)[0]; hdr=h+x
   else:hdr=h
   if size< len(hdr) or size>CAP: raise RuntimeError('Invalid/oversized ISO box '+repr((size,typ)))
   payload=exact(size-len(hdr))
   if payload is None:break
   box=hdr+payload
   if typ in (b'ftyp',b'moov'):
    init.extend(box)
   elif typ==b'moof':
    pending=bytearray(box)
   elif typ==b'mdat' and pending:
    pending.extend(box); chunk=bytes(pending); pending.clear()
    with lock:
     if not init: continue
     frags.append((seq,chunk)); seq+=1;used+=len(chunk)
     while used+len(init)>CAP and len(frags)>1:
      _,old=frags.popleft();used-=len(old)
     lock.notify_all()
  rc=p.wait(); err='ffmpeg-ish exited '+str(rc)
 except Exception as e:err=repr(e)
 finally:
  alive=False
  with lock:lock.notify_all()

def snapshot():
 with lock:return bytes(init)+b''.join(x[1] for x in frags),seq,used
class H(BaseHTTPRequestHandler):
 protocol_version='HTTP/1.1'
 def do_HEAD(self): self.serve(False)
 def do_GET(self): self.serve(True)
 def serve(self,body):
  global clients
  if self.path.split('?')[0] not in ('/live.mp4','/status'):
   self.send_error(404);return
  if self.path.startswith('/status'):
   raw=json.dumps({'alive':alive,'error':err,'bytes':used+len(init),'cap':CAP,'fragments':len(frags),'clients':clients,'input':URL}).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(raw)));self.end_headers()
   if body:self.wfile.write(raw)
   return
  with lock:
   if clients>=MAX_CLIENTS:self.send_error(503,'client limit');return
   clients+=1; start=seq; base=bytes(init); avail=list(frags)
  if not base:
   clients-=1;self.send_error(503,'fMP4 init not ready');return
  self.send_response(200);self.send_header('Content-Type','video/mp4');self.send_header('transferMode.dlna.org','Streaming');self.send_header('Cache-Control','no-store');self.send_header('Accept-Ranges','none');self.send_header('Connection','close');self.end_headers()
  try:
   def write(b):self.wfile.write(b);self.wfile.flush()
   write(base)
   for n,b in avail:write(b);start=n+1
   last=time.monotonic()
   while body and alive:
    with lock:
     newer=[(n,b) for n,b in frags if n>=start]
     if not newer:lock.wait(2);newer=[(n,b) for n,b in frags if n>=start]
    for n,b in newer:write(b);start=n+1;last=time.monotonic()
    if time.monotonic()-last>60:break
   self.wfile.flush()
  except (BrokenPipeError,ConnectionResetError,TimeoutError):pass
  finally:
   with lock:clients-=1
 def log_message(self,*a):pass
if __name__=='__main__':
 threading.Thread(target=consume,daemon=True).start()
 print('fMP4 relay listening :18897 input='+URL,flush=True)
 ThreadingHTTPServer(('0.0.0.0',18897),H).serve_forever()
