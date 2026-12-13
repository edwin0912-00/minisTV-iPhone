"""Control producer pace and retain at most 300 seconds behind TV playhead."""
from pathlib import Path
import json,re,time,os,signal,urllib.request,xml.etree.ElementTree as ET
D=Path(__file__).parent;ROOT=Path(os.environ.get('HLS_DIR',str(D/'hls')));timings={};paused=False;cursor=0.;last_id=-1
PID=int((D/'mux.pid').read_text())
def tv():
 s='urn:schemas-upnp-org:service:AVTransport:1'
 b=f'<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body><u:GetPositionInfo xmlns:u="{s}"><InstanceID>0</InstanceID></u:GetPositionInfo></s:Body></s:Envelope>'
 q=urllib.request.Request(f'http://{os.environ["MINIS_TV_IP"]}:38400/upnp/control/mingusavtr',b.encode(),{'Content-Type':'text/xml','SOAPACTION':f'"{s}#GetPositionInfo"'})
 x=ET.fromstring(urllib.request.urlopen(q,timeout=5).read());d={e.tag.split('}')[-1]:e.text for e in x.iter()}
 h,m,s=map(int,d.get('RelTime','0:0:0').split(':'));return h*3600+m*60+s,d.get('TrackURI','')
while True:
 try:
  text=(ROOT/'stream.m3u8').read_text()
  for dur,n in re.findall(r'#EXTINF:([\d.]+),\s*seg(\d+)\.ts',text):
   i=int(n)
   if i not in timings:
    if last_id>=0 and i!=last_id+1:raise RuntimeError('Unknown segment timeline gap')
    end=cursor+float(dur);timings[i]=(cursor,end);cursor=end;last_id=i
  pos,uri=tv();ours=(os.environ.get('MINIS_TV_HOST_IP','127.0.0.1')+':18900/compat.ts') in uri
  ahead=cursor-pos;wantpause=not ours or ahead>180 if not paused else not ours or ahead>120
  if wantpause!=paused:
   os.kill(PID,signal.SIGSTOP if wantpause else signal.SIGCONT);paused=wantpause
  deleted=0
  if ours:
   for i,(_,end) in timings.items():
    if end<pos-300:
     p=ROOT/f'seg{i:06d}.ts'
     if p.exists():p.unlink();deleted+=1
  state={'playhead':pos,'generatedUntil':cursor,'aheadSeconds':ahead,'retainBehindSeconds':300,'producerPaused':paused,'ours':ours,'deletedThisPass':deleted,'time':time.time()}
  (D/'controller-status.json').write_text(json.dumps(state))
  (D/'segment-timeline.json').write_text(json.dumps(timings))
 except Exception as e:
  (D/'controller-error.txt').write_text(str(e))
 time.sleep(5)
