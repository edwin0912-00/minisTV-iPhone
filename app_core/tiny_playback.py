"""Original tinyTV target chooser over exact local session sources."""
import math,time
class TinyPlayback:
 def __init__(self,store,sessions,voices=None):self.store=store;self.sessions=sessions;self.voices=voices
 def progress(self,body):
  sid=body.get('session_id') or body.get('hash') or body.get('key')
  if isinstance(sid,str) and sid.startswith('file:'):sid=sid[5:]
  s=self.sessions.status(sid) if isinstance(sid,str) else None
  if not s:return {'error':'Локальну сесію не знайдено'}
  pos=body.get('position')
  if isinstance(pos,bool) or not isinstance(pos,(int,float)) or not math.isfinite(pos) or pos<0:raise ValueError('Invalid position')
  if s.get('progress',{}).get('target')=='phone':self.sessions.checkpoint(sid,pos,paused=body.get('paused') if isinstance(body.get('paused'),bool) else None)
  else:self.store.update_progress(sid,pos)
  return {'ok':True}
 def start(self,body,target='phone'):
  magnet=body.get('magnet');film=dict(body.get('film') or {})
  if not isinstance(magnet,str) or not magnet.startswith('magnet:?'):return {'error':'Оберіть конкретний реліз зі списку фільму. Посилання вводити не потрібно.'}
  for key in ('title','url','id','poster','year','series','season','episode'):
   if key in body:film[key]=body[key]
  title=film.get('title') or body.get('release_title') or 'Вибраний реліз'
  release={'magnet':magnet,'source':magnet,'title':body.get('release_title') or title,'file_index':body.get('file_index'),'season':film.get('season'),'episode':film.get('episode')}
  voice=body.get('translator');label=body.get('translatorName') or '';audio={'kind':'embedded','track':0}
  if voice and film.get('url'):
   if body.get('allow_unverified_sync') is not True:return {'error':'Потрібне підтвердження суміщення озвучення з іншою картинкою','status':'needs_sync_confirmation','message':'Автоматична перевірка синхронності цього релізу ще не підключена. Можливий зсув звуку.'}
   if not self.voices:return {'error':'Сервіс озвучень недоступний'}
   result=self.voices.resolve(film['url'],str(voice),use_browser=True,season=film.get('season'),episode=film.get('episode'))
   if result.get('status')!='ready':return {'error':result.get('message') or 'Вибране озвучення ще недоступне','status':result.get('status')}
   audio={'kind':'external','url':result['url'],'provider_url':film['url'],'voice_id':str(voice),'voice_label':label or result.get('label'),'offset':0}
  film['tiny']={**film,'translator':str(voice) if voice else None,'translatorName':label}
  current=getattr(self.sessions,'_active',None)
  if current:
   old=self.sessions.status(current)
   if old and (old.get('progress') or {}).get('target')=='phone' and old['state'] not in ('stopped','error','completed'):self.sessions.stop(current)
  s=self.sessions.prepare({'film':film,'release':release,'audio':audio,'mode':'bounded'});sid=s['id']
  begin=body.get('from',0)
  if isinstance(begin,(int,float)) and not isinstance(begin,bool) and math.isfinite(begin) and begin>0:self.store.update_progress(sid,begin)
  s=self.sessions.start(sid,target=target)
  deadline=time.monotonic()+45
  while time.monotonic()<deadline and not s.get('buffer',{}).get('ready'):
   if s['state'] in ('error','needs_space','needs_verification','stopped'):
    return {'error':s.get('error') or 'Не вдалося підготувати вибраний реліз','files':s.get('progress',{}).get('file_choices',[]),'session_id':sid,'status':s['state']}
   time.sleep(.25);s=self.sessions.status(sid)
  if not s.get('buffer',{}).get('ready'):return {'error':'Реліз ще буферизується. Потрібні доступні піри; спробуйте знову пізніше.','session_id':sid}
  if target=='tv':return {'ok':True,'session_id':sid,'status':s['state']}
  return {'url':f'/api/sessions/{sid}/phone.m3u8','hash':sid,'key':sid,'session_id':sid,'from':s['buffer'].get('base',0),'title':title,'dur':s.get('duration') or 0,'alignment_verified':False if audio['kind']=='external' else None}
