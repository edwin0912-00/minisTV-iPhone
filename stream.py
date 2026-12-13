#!/usr/bin/env python3
"""Start an explicitly configured local stream; never chooses media automatically."""
import argparse,json,os,pathlib,signal,subprocess,time,urllib.request,html
ROOT=pathlib.Path(__file__).resolve().parent;ROLL=ROOT/'rolling'
p=argparse.ArgumentParser();p.add_argument('--cast',action='store_true',help='Explicitly replace TV playback with this stream');args=p.parse_args()
source=os.environ.get('MINIS_TV_SOURCE','');audio=os.environ.get('MINIS_TV_AUDIO_URL','');tv=os.environ.get('MINIS_TV_IP','');host=os.environ.get('MINIS_TV_HOST_IP','')
if not source or not tv or not host:p.error('Set MINIS_TV_SOURCE, MINIS_TV_IP and MINIS_TV_HOST_IP first')
state=ROOT/'runtime';state.mkdir(exist_ok=True);out=ROLL/'hls2';out.mkdir(exist_ok=True)
if any(out.glob('seg*.ts')):p.error('An existing stream buffer is present; archive/clear it before starting a new session')
env=os.environ.copy();env['HLS_DIR']=str(out);env['TS_PORT']='18900';children=[];logs=[]
def start(command,name):
 f=(state/(name+'.log')).open('a');logs.append(f);q=subprocess.Popen(command,env=env,cwd=ROOT,stdout=f,stderr=f,start_new_session=True);children.append(q);return q
def wait_source():
 deadline=time.monotonic()+90
 while time.monotonic()<deadline:
  if children[0].poll() is not None:raise RuntimeError('Source exited; inspect runtime/source.log')
  try:
   with urllib.request.urlopen('http://127.0.0.1:18894/status',timeout=1) as r:return json.load(r)
  except OSError:time.sleep(1)
 raise RuntimeError('Torrent metadata timed out; inspect runtime/source.log')
def cast():
 service='urn:schemas-upnp-org:service:AVTransport:1';url=f'http://{host}:18900/compat.ts'
 def soap(action,body):
  text=f'<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body><u:{action} xmlns:u="{service}"><InstanceID>0</InstanceID>{body}</u:{action}></s:Body></s:Envelope>'
  request=urllib.request.Request(f'http://{tv}:38400/upnp/control/mingusavtr',text.encode(),{'Content-Type':'text/xml','SOAPACTION':f'"{service}#{action}"'})
  with urllib.request.urlopen(request,timeout=10) as r:r.read()
 deadline=time.monotonic()+90
 while not (out/'stream.m3u8').exists():
  if time.monotonic()>deadline:raise RuntimeError('No segments generated; inspect runtime/mux.log')
  time.sleep(1)
 soap('SetAVTransportURI',f'<CurrentURI>{html.escape(url)}</CurrentURI><CurrentURIMetaData></CurrentURIMetaData>');soap('Play','<Speed>1</Speed>')
try:
 q=start(['node',str(ROLL/'server.js'),source,'--cache-mb','256','--port','18894'],'source');(ROLL/'source.pid').write_text(str(q.pid));wait_source()
 command=[os.environ.get('FFMPEG_BIN','ffmpeg-ish'),'-hide_banner','-loglevel','warning','-readrate','1','-rw_timeout','60000000','-i','http://127.0.0.1:18894/source.mkv']
 if audio:command+=['-rw_timeout','30000000','-reconnect','1','-reconnect_streamed','1','-reconnect_on_network_error','1','-reconnect_delay_max','5','-i',audio]
 command+=['-map','0:v:0','-map','1:a:0' if audio else '0:a:0?','-c','copy','-sn','-f','hls','-hls_time','6','-hls_list_size','50','-hls_delete_threshold','2','-hls_flags','delete_segments+temp_file+independent_segments','-hls_segment_filename',str(out/'seg%06d.ts'),str(out/'stream.m3u8')]
 q=start(command,'mux');(ROLL/'mux.pid').write_text(str(q.pid))
 start(['python3',str(ROLL/'hls_server.py')],'delivery');start(['python3',str(ROLL/'ts_range_server.py')],'ts')
 if args.cast:cast()
 start(['python3',str(ROLL/'buffer_controller.py')],'controller')
 print('minisTV stream services started. Keep Minis active. Ctrl-C stops this session.')
 while True:
  if any(q.poll() is not None for q in children):raise RuntimeError('A stream service stopped; inspect runtime logs')
  time.sleep(2)
except KeyboardInterrupt:pass
finally:
 for q in reversed(children):
  if q.poll() is None:
   try:os.killpg(q.pid,signal.SIGCONT);os.killpg(q.pid,signal.SIGTERM)
   except ProcessLookupError:pass
 for f in logs:f.close()
