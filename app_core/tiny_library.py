"""Original tinyTV media surface, scoped to completed minisTV downloads only."""
from pathlib import Path
import math,re,time
class LocalLibrary:
 def __init__(self,store,sessions):self.store=store;self.sessions=sessions
 def item(self,s):
  p=s.get('progress') or {};f=s.get('film') or {};m=f.get('tiny') or f
  if not p.get('complete') or s.get('mode')!='keep':return None
  owned=self.sessions.backend.path(s['id'])
  if owned.is_symlink():return None
  expected=owned.resolve()
  if not expected.is_file() or str(expected)!=str(Path(p.get('path','')).resolve()):return None
  title=m.get('title') or f.get('title') or s['release'].get('title') or 'Збережене відео'
  return {'path':s['id'],'name':title,'file':expected.name,'disk':'Цей iPhone','folder':'minisTV','mb':expected.stat().st_size/1048576,'pos':s.get('position',0),'dur':s.get('duration') or 0,'pct':1,'card':{'title':title,'poster':m.get('poster') or f.get('poster',''),'year':m.get('year') or f.get('year'),'rz':m.get('url') or f.get('url','')}}
 def resolve(self,path):
  if not isinstance(path,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',path):raise ValueError('Invalid local media identifier')
  s=self.sessions.status(path)
  if not s or not self.item(s):raise ValueError('Збережений файл не знайдено')
  return s
 def dispatch(self,command,body=None):
  b=body or {};cmd=command.removeprefix('kino/')
  if cmd=='media':
   query=str(b.get('q') or '').strip().casefold();items=[self.item(s) for s in self.store.list_sessions(100)];items=[x for x in items if x and (not query or query in x['name'].casefold())]
   return {'items':items,'films':items,'dirs':[],'disks':[],'total':len(items),'pending':False,'scanning':False}
  s=self.resolve(b.get('path'))
  if cmd=='media/progress':
   pos=b.get('position')
   if isinstance(pos,bool) or not isinstance(pos,(int,float)) or not math.isfinite(pos) or pos<0:raise ValueError('Invalid position')
   if s.get('progress',{}).get('target')=='phone':self.sessions.checkpoint(s['id'],pos)
   else:self.store.update_progress(s['id'],pos)
   return {'ok':True}
  target='phone' if cmd=='media/phone' else 'tv';s=self.sessions.start(s['id'],target=target)
  if target=='tv':return {'ok':True,'session_id':s['id']}
  deadline=time.monotonic()+35
  while not s.get('buffer',{}).get('ready') and time.monotonic()<deadline:
   if s['state'] in ('error','needs_space','needs_verification','stopped'):return {'error':s.get('error') or 'Потік зупинено'}
   time.sleep(.25);s=self.sessions.status(s['id'])
  if not s.get('buffer',{}).get('ready'):return {'error':'Буфер ще готується. Спробуйте знову за кілька секунд.','session_id':s['id']}
  return {'url':f'/api/sessions/{s["id"]}/phone.m3u8','session_id':s['id'],'from':s.get('buffer',{}).get('base',s.get('position',0)),'dur':s.get('duration') or 0,'title':self.item(s)['name']}
