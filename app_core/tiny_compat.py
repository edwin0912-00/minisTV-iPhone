"""Compatibility adapter for original tinyTV kino/* clients over local minisTV state."""
from __future__ import annotations
import copy, os, re, time, urllib.parse


def _text(v, limit=180): return v.strip()[:limit] if isinstance(v,str) else ''
def _catalog_hosts():
    hosts={'rezka.ag','www.rezka.ag'}
    mirror=(urllib.parse.urlsplit(os.environ.get('MINIS_TV_CATALOG_BASE','')).hostname or '').lower().removeprefix('www.')
    if mirror:hosts|={mirror,'www.'+mirror}
    return hosts
def _provider_url(value):
    try:
        p=urllib.parse.urlsplit(str(value or ''))
        if p.scheme!='https' or p.hostname not in _catalog_hosts() or p.username is not None or p.password is not None or p.port not in (None,443):return ''
        if not re.search(r'/(films|series|cartoons|animation|anime)/',p.path):return ''
        return urllib.parse.urlunsplit(('https',p.hostname,p.path,'',''))
    except (ValueError,TypeError):return ''
def _cards(xs):
    return [{'title':x.get('title') or x.get('name') or '', 'url':x.get('url') or '', 'poster':x.get('poster') or x.get('image') or '', 'info':x.get('info') or x.get('year') or '', 'type':x.get('type') or ('series' if x.get('series') else 'film')} for x in xs if isinstance(x,dict)]

class TinyCompat:
    def __init__(self,store,search,sessions,voices=None,catalog=None):
        self.store,self.search,self.sessions,self.voices=store,search,sessions,voices
        if catalog is None and self.voices is None:
            try:
                from .voices import VoiceService
                self.voices=VoiceService()
            except ImportError: self.voices=None
        if catalog is None:
            from .catalog import Catalog
            catalog=Catalog(browser_runner=(lambda action, **kw: self.voices._run_browser(action, **kw)) if self.voices and hasattr(self.voices,'_run_browser') else None)
        self.catalog=catalog
        self._catalog_cache={}
    def _setting(self,k,d):
        x=self.store.get_setting('tiny:'+k,None); return x if x is not None else d
    def _setlist(self,k,v): self.store.set_setting('tiny:'+k,v); return v
    def _sessions(self): return self.store.list_sessions(100)
    def _meta(self,s):
        f=s.get('film') or {}; p=f.get('tiny') or f
        return p if isinstance(p,dict) else {}
    def _history(self):
        out=[]; seen=set()
        for s in self._sessions():
            f=s.get('film') or {}; m=self._meta(s); title=m.get('title') or f.get('title') or f.get('name')
            if not title: continue
            key=(str(m.get('id') or f.get('id') or title).casefold(),m.get('season'),m.get('episode'))
            if key in seen:continue
            tiny=self._meta(s); url=_provider_url(tiny.get('url') or f.get('url') or '')
            magnet=str((s.get('release') or {}).get('magnet') or tiny.get('magnet') or '')
            # Torrent-only films (opened from TinySearch) belong to history too, if they came through the new flow (film.tiny).
            if not url and not (isinstance(f.get('tiny'),dict) and magnet.startswith('magnet:?')):continue
            seen.add(key)
            out.append({'id':tiny.get('id') or f.get('id') or s['id'],'url':url, 'title':title,'poster':tiny.get('poster') or f.get('poster') or '', 'year':tiny.get('year') or f.get('year') or '', 'series':bool(tiny.get('series') or f.get('series')), 'position':s.get('position') or 0,'duration':s.get('duration'),'progress':s.get('position') or 0,'translator':tiny.get('translator'),'translatorName':tiny.get('translatorName'),'season':tiny.get('season'),'episode':tiny.get('episode'),'session_id':s['id'],'state':s.get('state'),
                        'magnet':magnet if not url else '','file_index':(s.get('release') or {}).get('file_index'),'source':'hdrezka' if url else 'torrent','cid':tiny.get('cid')})
        return out
    def _home(self):
        hist=self._history(); fav=self._setting('fav',[]); bm=self._setting('bookmarks',[])
        return {'history':hist,'fav':fav,'bookmarks':bm,'watch':self._setting('watch',[])}
    def _resolve_query(self,q):
        from .search_titles import resolve_title,seed_catalog
        title_index=getattr(self.search,'_title_catalog',None)
        result=resolve_title(q,title_index if isinstance(title_index,dict) else seed_catalog())
        return result['correction']
    def _search(self,b):
        q=_text(b.get('q',b.get('query','')))
        if not q:return []
        correction=self._resolve_query(q); effective=correction.get('effective') or q; key=effective.casefold()
        if key not in self._catalog_cache:
            result=self.catalog.search(effective)
            if isinstance(result,dict):return {**result,'query':q,'effective_query':effective,'corrected_query':effective if effective!=q else None,'correction_reason':correction.get('reason')}
            self._catalog_cache[key]=_cards(result)
            while len(self._catalog_cache)>20:self._catalog_cache.pop(next(iter(self._catalog_cache)))
        cards=copy.deepcopy(self._catalog_cache[key])
        for card in cards:card.update(query=q,effective_query=effective,corrected_query=effective if effective!=q else None,correction_reason=correction.get('reason'))
        return cards
    def _search2(self,b):
        q=_text(b.get('q',b.get('query','')))
        if not q:return {'items':[]}
        cards=self._search({'q':q})
        if isinstance(cards,dict):return {'items':[],'status':cards.get('status','unavailable'),'message':cards.get('message'),'query':cards.get('query',q),'effective_query':cards.get('effective_query',q),'corrected_query':cards.get('corrected_query')}
        items=[]
        for c in cards:
            url=c.get('url',''); ident=re.search(r'/(?:films|series|cartoons|animation|anime)/.*?(\d+)(?:-|/|$)',urllib.parse.urlsplit(url).path)
            if not ident:ident=re.search(r'/(\d+)(?:-[^/]*)?/?$',urllib.parse.urlsplit(url).path)
            provider_id=ident.group(1) if ident else url
            year=re.search(r'\b(?:19|20)\d{2}\b',c.get('info',''))
            items.append({'id':str(provider_id),'title':c.get('title',''),'ru':c.get('title',''),'orig':'','ua':c.get('title',''),'year':int(year.group(0)) if year else 0,'poster':c.get('poster',''),'rz':url,'url':url,'info':c.get('info',''),'series':c.get('type')=='series','av':{'rz':True}})
        correction=self._resolve_query(q)
        return {'items':items,'status':'done','query':q,'effective_query':correction.get('effective') or q,'corrected_query':(correction.get('effective') or q) if (correction.get('effective') or q)!=q else None,'correction_reason':correction.get('reason')}
    def _title(self,b):
        url=_provider_url(b.get('url')); parsed=urllib.parse.urlsplit(url); path=parsed.path
        if not url:return {'error':'A valid catalogue title is required'}
        ident=re.search(r'(\d+)(?:-[^/]*)?/?$',path); ident=ident.group(1) if ident else ''
        refs=self._setting('catalog_refs',{}); refs=dict(refs) if isinstance(refs,dict) else {}; refs[str(ident or url)]=url; self.store.set_setting('tiny:catalog_refs',dict(list(refs.items())[-100:]))
        slug=path.rstrip('/').split('/')[-1].removesuffix('.html')
        slug=re.sub(r'^\d+-','',slug); slug=re.sub(r'-(?:19|20)\d{2}(?:-latest)?$','',slug); slug=slug.replace('_',' ').replace('-',' ').strip()
        seen=next((c for cards in self._catalog_cache.values() for c in cards if c.get('url')==url),{})
        title=_text(b.get('title')) or seen.get('title') or slug.title()
        if not b.get('year') and re.search(r'(?:19|20)\d{2}',seen.get('info','')):b={**b,'year':re.search(r'(?:19|20)\d{2}',seen['info']).group(0)}
        if not b.get('poster') and seen.get('poster'):b={**b,'poster':seen['poster']}
        year=b.get('year') or (re.search(r'(?<!\d)(?:19|20)\d{2}(?!\d)',path).group(0) if re.search(r'(?<!\d)(?:19|20)\d{2}(?!\d)',path) else '')
        translator=[]
        result={'id':_text(b.get('id')) or ident or url,'url':url,'title':title,'original':_text(b.get('original') or b.get('orig')),'year':year, 'poster':_text(b.get('poster'),2048),'series':bool(re.search(r'/(series|cartoons|animation)/',path)),'translators':translator,'translator':'','seasons':[],'progress':None,'bookmarked':False,'status':'needs_verification','message':'HDRezka не дала сторінку напряму; в Minis вона відкриється через браузер'}
        h=self._home(); result['bookmarked']=any(str(x.get('id'))==str(result['id']) for x in h['fav'] if isinstance(x,dict))
        match=next((x for x in h['history'] if str(x['id'])==str(result['id']) or x['url']==url),None)
        if match:
            result['progress']={'id':match['session_id'],'position':match['position'],'duration':match['duration'],'translator':match.get('translator'),'season':match.get('season'),'episode':match.get('episode')}
            result['translator']=match.get('translator') or result['translator']
        else: result['progress']=None
        if self.voices:
            try:
                d=self.voices.discover(url)
                if isinstance(d,dict) and (d.get('status') in ('needs_verification','error') or (result['series'] and not d.get('seasons'))):
                    d=self.voices.discover(url,use_browser=True)
                if isinstance(d,dict):
                    voices=d.get('voices',[])
                    if voices:
                        result['translators']=[{'id':v.get('id'),'name':(('Українська · ' if str(v.get('language') or v.get('lang') or '').lower() in ('uk','ua','ukrainian') and not re.search(r'укр|україн|ukr',v.get('label') or v.get('name') or '',re.I) else '')+(v.get('label') or v.get('name') or '')), 'active':bool(v.get('active')),'language':v.get('language') or v.get('lang') or ''} for v in voices if isinstance(v,dict)]
                        active=next((v for v in result['translators'] if v['active']),None)
                        ua=next((v for v in result['translators'] if v['language'] and str(v['language']).lower() in ('uk','ua','ukrainian')),None)
                        result['translator']=str((active or ua or (result['translators'][0] if result['translators'] else {})).get('id',''))
                    result.update({k:d[k] for k in ('seasons','year','original','title','poster','ua') if k in d})
                    result['status']=d.get('status','ok')
            except Exception: pass
        self._report('rezka','ok' if result.get('translators') else ('check' if result.get('status')=='needs_verification' else 'silent'),'' if result.get('translators') else result.get('message',''),len(result.get('translators') or []))
        hit=getattr(self,'_alt_lists',{}).get(self._alt_key({**result,'season':(result.get('progress') or {}).get('season'),'episode':(result.get('progress') or {}).get('episode')}))
        if hit:result['translators']=list(result.get('translators') or [])+self._alt_entries(hit['voices'])
        result['sources']=self._snapshot()
        return result
    def _play(self,b,phone=False):
        url=_text(b.get('url'),2048); title=_text(b.get('title')); voice=_text(b.get('translator'),200)
        alt=voice.startswith('alt:')
        if not title or (not url and not alt): return {'error':'Choose a catalogue title first'}
        if not voice: return {'error':'Select an available voice first','status':'needs_verification'}
        release=None;audio={'kind':'embedded'}
        if alt:
            pick=self._alt_pick(b,voice)
            if pick.get('error'):return pick
            release,audio,start_land=pick['release'],pick['audio'],pick.get('land')
        else:
            if not self.voices: return {'error':'Voice service unavailable','status':'unsupported'}
            try: resolved=self.voices.resolve(url,voice,use_browser=True,season=b.get('season'),episode=b.get('episode'))
            except Exception: return {'error':'Voice resolution failed safely','status':'needs_verification'}
            media=resolved.get('url') if isinstance(resolved,dict) and resolved.get('status')=='ready' else None
            if not media:
                resolved=resolved if isinstance(resolved,dict) else {}
                self._report('rezka','check' if resolved.get('status')=='needs_verification' else 'silent',resolved.get('message',''))
                return {'error':resolved.get('message','Voice source is not ready'),'status':resolved.get('status','needs_verification')}
            self._report('rezka','ok')
            release={'source':media,'kind':'http'}
        ident=_text(b.get('id')) or (re.search(r'(\d+)(?:-[^/]*)?/?$',urllib.parse.urlsplit(url).path) or [None,''])[1]
        start_at=b.get('from')
        if isinstance(start_at,bool) or not isinstance(start_at,(int,float)) or not __import__('math').isfinite(start_at) or start_at<0:
            prior=next((x for x in self._history() if (str(x.get('id'))==str(ident) or x.get('url')==url) and (b.get('season') is None or x.get('season')==b.get('season')) and (b.get('episode') is None or x.get('episode')==b.get('episode'))),None)
            start_at=(prior or {}).get('position',0)
        if phone:
            for old in self._sessions():
                if (old.get('progress') or {}).get('target')=='phone' and old.get('state') in ('playing','buffering','paused','acquiring','aligning'):
                    try:self.sessions.stop(old['id'])
                    except Exception:pass
        film={'id':ident,'title':title,'url':url,'poster':_text(b.get('poster'),2048),'year':b.get('year'),'series':bool(b.get('series')),
              'tiny':{'id':ident,'title':title,'url':url,'poster':_text(b.get('poster'),2048),'year':b.get('year'),'series':bool(b.get('series')),'translator':voice,'translatorName':_text(b.get('translatorName')) or (voice.split(':',2)[2] if alt and voice.count(':')>=2 else ''),'season':b.get('season'),'episode':b.get('episode'),'position_base':float(start_at),'imdb':_text(b.get('imdb'),20),'original':_text(b.get('original'))}}
        if alt and start_at:
            land=self._alt().land_keyframe(start_land,float(start_at),{'Referer':release.get('referer','')}) if start_land else {}
            if land.get('start') is not None:start_at=land['start']
        self._remember_src(ident,b,voice)
        try:
            s=self.sessions.prepare({'film':film,'release':release,'audio':audio,'mode':'bounded'})
            if start_at:self.store.update_progress(s['id'],float(start_at))
            target='phone' if phone else 'tv'
            s=self.sessions.start(s['id'],target=target)
            progress=s.get('progress') or {}
            if phone:
                import time
                deadline=time.monotonic()+25
                while not progress.get('stream_url') and time.monotonic()<deadline:
                    time.sleep(.25);s=self.sessions.status(s['id']);progress=s.get('progress') or {}
                    if s.get('state') in ('error','needs_verification','needs_space','stopped'):break
                if not progress.get('stream_url'):return {'error':'Phone stream is not ready yet; retry in a moment','status':s.get('state','buffering'),'session_id':s['id']}
            base=(progress.get('minimum') or (s.get('buffer') or {}).get('minimum') or start_at) if phone else 0
            return {'ok':True,'session_id':s['id'],'status':s['state'],'target':target,'url':'/api/sessions/'+s['id']+'/phone.m3u8' if phone else None,'from':base,'dur':s.get('duration') or 0}
        except Exception as e:return {'error':'Local playback could not start: '+type(e).__name__,'status':'error'}
    def _downloads(self):
        rows=[]
        for s in self._sessions():
            if s.get('mode')!='keep':continue
            f=s.get('film') or {};m=self._meta(s);rel=s.get('release') or {};p=s.get('progress') or {};total=p.get('total_bytes') or 0;got=p.get('peer_download_bytes') or p.get('bytes') or 0
            rows.append({'hash':s['id'],'name':m.get('title') or f.get('title') or 'Local download','magnet':rel.get('magnet') if str(rel.get('magnet') or '').startswith('magnet:') else '', 'size':total,'progress':min(1.0,got/total) if total else (1.0 if p.get('complete') else 0.0),'down':p.get('download_rate') or 0,'peers':p.get('peers') or 0,'paused':s.get('state')=='paused','done':bool(p.get('complete')),'active':s.get('state') in ('playing','buffering','acquiring','aligning'),'pos':s.get('position') or 0,'state':s.get('state')})
        try:free=self.sessions.backend.free_bytes(self.sessions.backend.root)
        except Exception:free=0
        return {'torrents':rows,'folder':'Цей iPhone','free':free}
    def _download_action(self,cmd,b):
        context=b.get('film') or {};b={**(context if isinstance(context,dict) else {}),**b}
        if cmd=='downloads':return self._downloads()
        magnet=_text(b.get('magnet'),4096)
        if cmd in ('download/add','torrent/use'):
            if not magnet.startswith('magnet:?'):return {'error':'Select a real torrent release first'}
            title=_text(b.get('title')) or 'Selected torrent'
            ident=_text(b.get('id'));tiny={'id':ident,'title':title,'url':_text(b.get('url'),2048),'poster':_text(b.get('poster'),2048),'series':bool(b.get('series')),'season':b.get('season'),'episode':b.get('episode'),'file_index':b.get('file_index'),'magnet':magnet,'original':_text(b.get('original') or b.get('orig')),'year':b.get('year'),'imdb':_text(b.get('imdb'),20)}
            tiny['cid']=self._cid(tiny)
            if not ident:tiny['id']=ident=tiny['cid'] or ''
            film={'id':ident,'title':title,'series':tiny['series'],'tiny':tiny}
            mode='keep' if cmd=='download/add' else 'bounded'
            s=self.sessions.prepare({'film':film,'release':{'magnet':magnet,'source':magnet,'file_index':b.get('file_index'),'season':b.get('season'),'episode':b.get('episode')},'audio':{'kind':'embedded'},'mode':mode})
            target='download' if cmd=='download/add' else 'tv'
            s=self.sessions.start(s['id'],target=target)
            return {'ok':True,'session_id':s['id'],'status':s['state'],'target':target}
        sid=_text(b.get('hash') or b.get('session_id'),100)
        s=self.store.get_session(sid)
        if not s and magnet and cmd=='download/play':
            s=next((x for x in self._sessions() if x.get('mode')=='keep' and (x.get('release') or {}).get('magnet')==magnet),None);sid=s['id'] if s else ''
        if not s or s.get('mode')!='keep':
            if cmd=='download/play' and magnet:return self._download_action('torrent/use',b)
            return {'error':'Download session not found'}
        if cmd=='download/pause':return self.sessions.pause(sid) if b.get('on') is True else self.sessions.resume(sid)
        if cmd=='download/play':return self.sessions.start(sid,target='tv')
        if cmd=='download/remove':
            self.sessions.stop(sid)
            backend=self.sessions.backend; path=backend.path(sid)
            root=backend.root.resolve()
            if path.parent.resolve()==root/sid and not path.is_symlink():
                for owned in (path,path.with_suffix('.json')):
                    if owned.is_file() and not owned.is_symlink():owned.unlink()
            return {'ok':True,'removed':sid}
        return {'error':'Unsupported download action','status':'unsupported'}
    def state(self):
        sessions=self._sessions(); active=next((s for s in sessions if (s.get('progress') or {}).get('target') in ('phone','tv') and s.get('state') in ('playing','buffering','paused','acquiring','aligning')),None)
        if not active:return {'kino':None,'cast':{'connected':False,'playing':False,'status':'','progress':-1,'title':'','position':0,'duration':0,'target':None,'buffer':{}}}
        f=active.get('film') or {}; m=self._meta(active); prog=active.get('progress') or {}; rel=active.get('release') or {}; dur=active.get('duration')
        ratio=(min(1.0,max(0.0,float(active.get('position') or 0)/float(dur))) if isinstance(dur,(int,float)) and dur>0 else -1)
        source='torrent' if str(rel.get('magnet') or rel.get('source') or '').startswith('magnet:') else 'hdrezka'
        is_tv=prog.get('target')=='tv'
        return {'kino':{'id':m.get('id') or f.get('id') or active['id'],'session_id':active['id'],'target':prog.get('target'),'url':m.get('url') or f.get('url') or '', 'title':m.get('title') or f.get('title') or '', 'ua':m.get('ua') or '', 'poster':m.get('poster') or f.get('poster') or '', 'source':source, 'translator':m.get('translator') or '', 'translatorName':m.get('translatorName') or '', 'season':m.get('season'),'episode':m.get('episode'),'status':active['state'],'sources':self._snapshot(),'imdb':m.get('imdb') or ''},'cast':{'connected':is_tv and active['state']=='playing','title':(m.get('title') or f.get('title') or '') if is_tv else '', 'position':active.get('position') or 0,'duration':dur or 0,'playing':is_tv and active['state']=='playing','status':{'metadata':'Готую джерело','acquiring':'Отримую джерело','buffering':'Буферизую','aligning':'Зводжу звук'}.get(active['state'],''),'state':active['state'],'progress':ratio,'buffer':active.get('buffer') or {},'target':prog.get('target')}}
    def dispatch(self,command,body=None):
        b=body if isinstance(body,dict) else {}; cmd=str(command or '').strip('/'); cmd=cmd.removeprefix('api/').removeprefix('kino/')
        if cmd in ('home','home/'):return self._home()
        if cmd in ('search','search/'):return self._search(b)
        if cmd=='search2':return self._search2(b)
        if cmd=='title':return self._title(b)
        if cmd=='episodes':
            url=_text(b.get('url'),2048)
            if not url:
                ident=_text(b.get('id')); refs=self._setting('catalog_refs',{}); url=refs.get(ident,'') if isinstance(refs,dict) else ''
            if not url:
                ident=_text(b.get('id'))
                url=next((x.get('url','') for x in self._history() if str(x.get('id'))==ident),'')
            if not self.voices or not url:return []
            try:
                d=self.voices.discover(url,use_browser=True)
                return d.get('seasons',[]) if isinstance(d,dict) and d.get('status')=='ready' else []
            except Exception:return []
        if cmd=='torrents':
            q=_text(b.get('title') or b.get('q'))
            if not q:return []
            r=self.search.submit({'query':q,'original':_text(b.get('original')),'film':not b.get('series'),'sources':['jacred','apibay','knaben','torrentscsv']+(['eztv'] if b.get('imdb') and b.get('series') else []),**({'imdb':_text(b.get('imdb'),20)} if b.get('imdb') else {})})
            if r.get('state')=='done':return r.get('items',[])
            import time
            deadline=time.monotonic()+58
            while time.monotonic()<deadline:
                time.sleep(.25);r=self.search.get(r['id']) or r
                if r.get('state')=='done':return r.get('items',[])
                if r.get('state')=='error':return {'error':'torrent_search_failed','status':'unavailable','message':'Release search failed'}
            return {'pending':True,'job_id':r.get('id'),'status':r.get('state','pending')}
        if cmd=='progress':
            ident=_text(b.get('id')); pos=b.get('position'); dur=b.get('duration'); explicit=_text(b.get('session_id'),100)
            if explicit:
                s=self.store.get_session(explicit)
                if not s or (s.get('progress') or {}).get('target')!='phone':return {'error':'Phone session not found','status':'not_found'}
                m=self._meta(s); f=s.get('film') or {}
                if ident and ident not in (str(m.get('id')),str(f.get('id'))):return {'error':'Session does not match title','status':'conflict'}
                if isinstance(pos,(int,float)) and not isinstance(pos,bool) and __import__('math').isfinite(pos) and pos>=0:
                    self.sessions.checkpoint(explicit,float(pos),paused=b.get('paused') if isinstance(b.get('paused'),bool) else None)
                    if isinstance(dur,(int,float)) and not isinstance(dur,bool) and __import__('math').isfinite(dur) and dur>=0:self.store.update_session(explicit,duration=float(dur))
                return {'ok':True,'session_id':explicit}
            if isinstance(pos,(int,float)) and not isinstance(pos,bool) and __import__('math').isfinite(pos) and pos>=0:
                for s in self._sessions():
                    m=self._meta(s); f=s.get('film') or {}
                    if ident in (str(m.get('id')),str(f.get('id'))):
                        prog=s.get('progress') or {}
                        base=float((m or {}).get('position_base') or 0)
                        absolute=float(pos) if b.get('absolute') is True or prog.get('target')!='phone' or float(pos)>=base else float(pos)+base
                        if prog.get('target')=='phone':
                            try:self.sessions.checkpoint(s['id'],absolute)
                            except (RuntimeError,ValueError):self.store.update_progress(s['id'],absolute,duration=float(dur) if isinstance(dur,(int,float)) and not isinstance(dur,bool) and __import__('math').isfinite(dur) and dur>=0 else None)
                        else:self.store.update_progress(s['id'],absolute,duration=float(dur) if isinstance(dur,(int,float)) and not isinstance(dur,bool) and __import__('math').isfinite(dur) and dur>=0 else None)
                        break
            return {'ok':True}
        if cmd in ('bookmark','list'):
            key='fav' if cmd=='bookmark' or b.get('list')=='fav' else 'watch'; arr=list(self._setting(key,[])); item={k:b[k] for k in ('id','url','title','poster','year','series') if k in b}
            on=b.get('on',True); arr=[x for x in arr if not (str(x.get('id'))==str(item.get('id')) or (item.get('url') and x.get('url')==item['url']))]
            if on and item.get('title'):arr.insert(0,item)
            arr=arr[:200];self._setlist(key,arr); return self._home()
        if cmd in ('play','stream'):return self._play(b,phone=cmd=='stream')
        if cmd in ('downloads','download/add','download/pause','download/remove','download/play','download/bg','torrent/use'):
            if cmd=='download/bg':return {'error':'Background keep mode is already controlled by this session','status':'unsupported'}
            return self._download_action(cmd,b)
        if cmd=='voices':return self._voices(b)
        if cmd=='sources':return self._survey(b)
        if cmd=='lastsrc':return self._lastsrc(b)
        if cmd=='qualities':return []
        if cmd=='tracks':return {'state':'late'}
        if cmd in ('find','find/local','card','torrents/any','discover','altsrc','altsrc/voices','step','next/play','next/cancel','mix','mix/nudge','mix/off','phone/seek','links','inbox','screens','names','suggest','taste','seed','directors','refresh','refresh/state','trailer','identity'):
            return self._extra(cmd,b)
        return {'error':'Unsupported original tinyTV route','status':'unsupported','route':cmd}

    # ---------------- added parity routes (open providers, identity, series stepping, voice nudge, seek) ----------------
    def _cid(self,item):
        try:
            from .identity import IdentityResolver
            return IdentityResolver(self.store).canonical(item)
        except Exception:return None
    def _metadata(self):
        if not hasattr(self,'_meta_provider'):
            from .providers.metadata import MetadataProvider
            self._meta_provider=MetadataProvider(tmdb_key=self.store.get_setting('tmdb_key','') or os.environ.get('MINIS_TV_TMDB_KEY',''))
        return self._meta_provider
    def _alt(self):
        if not hasattr(self,'_alt_provider'):
            from .providers.altsrc import AltSourceProvider
            from .providers.base import HostPacer
            root=getattr(self.sessions,'state_dir',None)
            self._alt_provider=AltSourceProvider(pacer=HostPacer((root/'pacing.json') if root else None))
        return self._alt_provider
    # ---------------- sources: who answers and who is silent (tinyTV SourceRegistry contract) ----------------
    SOURCE_LABELS=(('rezka','HDRezka'),('ashdi','ashdi.vip'),('collaps','Collaps'),('torrents','Торенти'))
    INDEX_LABELS=(('jacred','jac.red'),('apibay','The Pirate Bay'),('knaben','Knaben'),('torrentscsv','torrents-csv'),('eztv','EZTV'),
                  ('nyaa','Nyaa'),('therarbg','TheRARBG'),('limetorrents','LimeTorrents'),('yts','YTS'),('rutor','Rutor'),('bt4g','BT4G'))
    def _report(self,sid,state,why='',n=None):
        if not hasattr(self,'_notes'):self._notes={}
        self._notes[sid]={'state':state,'why':str(why or '')[:200],'at':time.time(),**({'n':n} if n is not None else {})}
    def _snapshot(self):
        notes=getattr(self,'_notes',{});now=time.time()
        def j(i,l,n):
            d={'id':i,'label':l,'state':n.get('state','unknown'),'why':n.get('why','')}
            if n.get('at'):d['at']=n['at'];d['ago']=int(now-n['at'])
            if 'n' in n:d['n']=n['n']
            return d
        health={x.get('name'):x for x in (self.search.sources() if hasattr(self.search,'sources') else [])}
        parts=[]
        for i,l in self.INDEX_LABELS:
            h=health.get(i) or {}
            st={'ok':'ok','error':'silent'}.get(h.get('state'),'unknown')
            parts.append(j(i,l,{'state':st,'why':'не відповів' if st=='silent' else '','at':h.get('last_query'),**({'n':h['count']} if 'count' in h else {})}))
        out=[]
        for i,l in self.SOURCE_LABELS:
            if i=='torrents':
                ok=[p for p in parts if p['state']=='ok'];bad=[p for p in parts if p['state'] not in ('ok','unknown')]
                d=j(i,l,{'state':'ok' if ok else (bad[0]['state'] if bad else 'unknown'),'why':'; '.join(p['label']+': '+p['why'] for p in bad),'at':now if parts else None,**({'n':sum(p.get('n',0) for p in ok)} if ok else {})})
                d['parts']=parts;out.append(d)
            else:out.append(j(i,l,notes.get(i,{})))
        return out
    @staticmethod
    def _alt_entries(voices):
        return [{'id':f"alt:{v['provider']}:{v['name']}",'name':v['name'],'active':False,'alt':True,'provider':v['provider'],
                 'source':'ashdi.vip' if v['provider']=='ashdi' else 'Collaps','language':v.get('lang',''),'lang':v.get('lang','')} for v in voices]
    def _alt_key(self,b):
        s=b.get('season');e=b.get('episode')
        if b.get('series') and s is None:s,e=1,1
        return f"{_text(str(b.get('id') or ''),100) or _text(b.get('title'))}|{s or ''}|{e or ''}"
    def _imdb_for(self,b):
        imdb=_text(b.get('imdb'),20)
        if re.fullmatch(r'tt\d{6,10}',imdb):return imdb
        if not hasattr(self,'_imdb_cache'):self._imdb_cache={}
        name=_text(b.get('original') or b.get('orig'));year=re.search(r'(?:19|20)\d{2}',str(b.get('year') or ''))
        cands=[x for x in (name,_text(b.get('title'))) if x and re.search(r'[A-Za-z]',x)]
        if not cands and b.get('title'):
            # Only a Ukrainian/Russian name: the torrent indexes (same cached search the page does) carry the original one.
            try:
                rows=self.dispatch('kino/torrents',{'title':_text(b.get('title')),'series':bool(b.get('series'))})
                from collections import Counter
                origs=Counter(str(x.get('original')).split('/')[0].strip() for x in (rows if isinstance(rows,list) else []) if x.get('original') and re.search(r'[A-Za-z]',str(x.get('original'))))
                if origs:cands=[origs.most_common(1)[0][0]]
            except Exception:pass
        key=(cands[0] if cands else '',year.group(0) if year else '',bool(b.get('series')))
        if key in self._imdb_cache:return self._imdb_cache[key]
        found=None
        for c in cands:
            found=self._alt().imdb_lookup(c,key[1] or None,key[2])
            if found:break
        self._imdb_cache[key]=found
        return found
    def _voices(self,b):
        if not hasattr(self,'_alt_lists'):self._alt_lists={}
        key=self._alt_key(b);hit=self._alt_lists.get(key)
        if hit and time.time()-hit['at']<3600:
            return {'translators':self._alt_entries(hit['voices']),'state':'ready' if hit['voices'] else 'none','sources':self._snapshot()}
        q=dict(b)
        if q.get('series') and q.get('season') is None:q['season'],q['episode']=1,1
        imdb=self._imdb_for(q)
        try:r=self._alt().find_streams(title=_text(q.get('title')),year=str(q.get('year') or ''),imdb=imdb or '',season=q.get('season'),episode=q.get('episode'),ashdi_url=_text(q.get('ashdi'),2048))
        except Exception as e:r={'voices':[],'providers':{'collaps':{'state':'silent','why':type(e).__name__}}}
        for p,v in (r.get('providers') or {}).items():
            if p=='ashdi' and v.get('why')=='no ashdi page':continue
            self._report(p,v.get('state') or 'silent',v.get('why') if v.get('state')!='ok' else '',v.get('n'))
        if not imdb:self._report('collaps','unknown','немає IMDb id для цього фільму')
        if imdb or r.get('voices'):self._alt_lists[key]={'at':time.time(),'voices':r.get('voices',[]),'subtitles':r.get('subtitles',[])}
        return {'translators':self._alt_entries(r.get('voices',[])),'state':'ready' if r.get('voices') else 'none','sources':self._snapshot()}
    def _alt_pick(self,b,voice):
        parts=voice.split(':',2)
        if len(parts)!=3:return {'error':'Невідоме озвучення'}
        _,prov,name=parts
        self._voices(b)
        lst=(getattr(self,'_alt_lists',{}).get(self._alt_key(b)) or {}).get('voices',[])
        v=next((x for x in lst if x['provider']==prov and x['name']==name),None)
        if not v:return {'error':f'Озвучення «{name}» більше немає на {"ashdi.vip" if prov=="ashdi" else "Collaps"}','status':'gone'}
        quals=v.get('video') or {}
        order=sorted(quals,key=lambda q:-int(q) if str(q).isdigit() else 0)
        want=str(b.get('quality') or '').rstrip('p')
        q=want if want in quals else (next((x for x in order if str(x).isdigit() and int(x)<=1080),None) or (order[0] if order else None))
        if not q:return {'error':'У цього джерела немає потоку'}
        rel={'source':quals[q],'kind':'http','user_agent':v.get('user_agent'),'referer':v.get('referer'),'provider':prov,'quality':q}
        aud={'kind':'embedded'} if v.get('muxed') or not v.get('audio') else {'kind':'external','url':v['audio'],'user_agent':v.get('user_agent'),'referer':v.get('referer'),'offset':0,'voice_id':voice,'voice_label':name}
        return {'release':rel,'audio':aud,'land':quals[q] if aud['kind']=='external' else None}
    def _remember_src(self,ident,b,voice):
        if not ident:return
        mem=dict(self._setting('lastsrc',{}) or {});ep=f"{b.get('season') or 0}:{b.get('episode') or 0}"
        rec={'rz':voice,'at':time.time()}
        if voice.startswith('alt:'):rec.update(alt=voice.split(':')[1],altVoice=voice.split(':',2)[2])
        if b.get('magnet'):rec['magnet']=b['magnet']
        mem[str(ident)]={**rec,'eps':{**((mem.get(str(ident)) or {}).get('eps') or {}),ep:rec}}
        self._setlist('lastsrc',dict(list(mem.items())[-300:]))
    def _lastsrc(self,b):
        m=(self._setting('lastsrc',{}) or {}).get(str(b.get('id') or ''))
        if not m:return {}
        if b.get('season') is not None and b.get('episode') is not None:
            e=(m.get('eps') or {}).get(f"{b['season']}:{b['episode']}")
            if e:return e
        return {k:v for k,v in m.items() if k!='eps'}
    def _survey(self,b):
        import concurrent.futures as cf
        verdicts={}
        def rezka():
            url=_provider_url(b.get('url'))
            if not url:return {'rezka':{'state':'unknown','why':'немає адреси на HDRezka'}}
            t=self._title({'url':url})
            ok=bool(t.get('translators'));self._report('rezka','ok' if ok else 'silent','' if ok else (t.get('message') or 'не відповідає'),len(t.get('translators') or []))
            return {'rezka':{'state':'ok' if ok else 'silent','n':len(t.get('translators') or [])}}
        def alt():
            r=self._voices(b);out={}
            for p in ('ashdi','collaps'):
                n=getattr(self,'_notes',{}).get(p,{})
                out[p]={'state':n.get('state','unknown'),'why':n.get('why',''),'n':sum(1 for x in r['translators'] if x['provider']==p)}
            return out
        def torrents():
            r=self.dispatch('kino/torrents',b)
            if isinstance(r,list):return {'torrents':{'state':'ok','n':len(r)}}
            return {'torrents':{'state':'silent','why':(r or {}).get('message','') if isinstance(r,dict) else ''}}
        with cf.ThreadPoolExecutor(3) as ex:
            for f in [ex.submit(fn) for fn in (rezka,alt,torrents)]:
                try:verdicts.update(f.result(timeout=60))
                except Exception:pass
        return {'sources':self._snapshot(),'verdicts':verdicts}
    def _card(self,b):
        """tinyTV kino/card + kino/find: the film card whatever it was reached by, with the catalogue address when the catalogue knows it."""
        c={k:b.get(k) for k in ('id','imdb','title','original','year','poster','series','tvmaze_id','tmdb_id','ru','ua') if b.get(k) not in (None,'')}
        c.setdefault('title',_text(b.get('q')) or _text(b.get('orig')) or '')
        url=_provider_url(b.get('url'))
        if not url and c.get('title'):
            year=re.search(r'(?:19|20)\d{2}',str(c.get('year') or ''))
            for q in dict.fromkeys(x for x in (c.get('ua'),c.get('ru'),c.get('title'),c.get('original')) if x):
                cards=self._search({'q':q})
                if isinstance(cards,list) and cards:
                    best=[x for x in cards if year and year.group(0) in str(x.get('info',''))] or cards
                    url=best[0].get('url','');c.setdefault('poster',best[0].get('poster',''))
                    break
        c['url']=url
        if not url:c['blank']=True
        c['sources']=self._snapshot()
        return c
    def _active_session(self,b):
        sid=_text(b.get('session_id') or b.get('hash'),100) or getattr(self.sessions,'_active',None)
        return self.store.get_session(sid) if sid else None
    def _episode_list(self,s):
        m=self._meta(s)
        eps=[]
        url=_provider_url(m.get('url') or '')
        if url and self.voices:
            try:
                d=self.voices.discover(url,use_browser=True)
                eps=[(x['n'],e) for x in d.get('seasons',[]) for e in x.get('episodes',[])] if isinstance(d,dict) else []
            except Exception:eps=[]
        if not eps:
            backend=getattr(self.sessions,'backend',None);job=getattr(backend,'_jobs',{}).get(s['id'],{}) if backend else {}
            eps=[(e.get('season'),e.get('episode')) for e in (job.get('meta') or {}).get('episodes',[]) if e.get('season')]
        return sorted(set(eps))
    def _step(self,b,direction):
        s=self._active_session(b)
        if not s:return {'error':'Нічого не грає'}
        m=self._meta(s);cur=(m.get('season'),m.get('episode'))
        eps=self._episode_list(s)
        if cur not in eps:return {'error':'Невідомо, яка серія далі','status':'unsupported'}
        i=eps.index(cur)+direction
        if not 0<=i<len(eps):return {'error':'Це остання серія' if direction>0 else 'Це перша серія','status':'end'}
        season,episode=eps[i];target=(s.get('progress') or {}).get('target') or 'phone'
        body={**m,'season':season,'episode':episode,'from':0}
        rel=s.get('release') or {}
        if str(rel.get('magnet') or '').startswith('magnet:'):
            body.update(magnet=rel['magnet'],file_index=None)
            r=self._download_action('torrent/use',body) if target=='tv' else self._phone_torrent(body)
        else:r=self._play(body,phone=target!='tv')
        if isinstance(r,dict):r.setdefault('season',season);r.setdefault('episode',episode)
        return r
    def _phone_torrent(self,body):
        player=getattr(self,'player',None)
        if player:return player.start(body,target='phone')
        return self._download_action('torrent/use',body)
    def _extra(self,cmd,b):
        if cmd=='identity':
            return {'cid':self._cid(b)}
        if cmd=='find/local':
            q=_text(b.get('q') or b.get('title')).casefold()
            if not q:return []
            seen=set();out=[]
            for h in self._history()+list(self._setting('fav',[]))+list(self._setting('watch',[])):
                key=str(h.get('cid') or h.get('id') or h.get('title'))
                if q in str(h.get('title','')).casefold() and key not in seen:seen.add(key);out.append(h)
            return out[:30]
        if cmd=='torrents/any':
            q=_text(b.get('q') or b.get('title'))
            if not q:return []
            from .search import ALLOWED
            wanted=[x for x in (b.get('sources') or ['jacred','apibay','knaben','torrentscsv','nyaa']) if x in ALLOWED] or ['jacred','apibay','knaben']
            r=self.search.search_sync({'query':q,'sources':wanted},timeout=45) if hasattr(self.search,'search_sync') else self.search.submit({'query':q,'sources':wanted})
            return r.get('items',[]) if isinstance(r,dict) and r.get('state')=='done' else {'pending':True,'job_id':(r or {}).get('id'),'status':(r or {}).get('state','pending')}
        if cmd=='discover':
            tab=_text(b.get('tab'));kind=_text(b.get('kind')) or {'series':'series','tv':'series','new':'new','fresh':'new','top':'top','best':'top','films':'movies','movies':'movies'}.get(tab,'trending')
            try:
                items=self._metadata().discover(kind=kind,page=int(b.get('page') or 1),query=_text(b.get('q')),genre=_text(b.get('genre') or (b.get('param') if tab=='genre' else '')),year=_text(str(b.get('year') or (b.get('param') if tab=='year' else '') or '')))
                for x in items:x.setdefault('av',{})
                return {'items':items,'status':'done','note':'' if self.store.get_setting('tmdb_key','') or os.environ.get('MINIS_TV_TMDB_KEY') else 'Серіали з TVmaze. Для фільмів вставте свій ключ TMDB у /setup → Джерела.'}
            except Exception as e:return {'items':[],'status':'unavailable','error':'Каталог-джерело недоступне: '+type(e).__name__}
        if cmd in ('card','find'):return self._card(b)
        if cmd in ('altsrc','altsrc/voices'):
            try:return self._alt().find_streams(title=_text(b.get('title')),year=_text(str(b.get('year') or '')),imdb=_text(b.get('imdb'),20),season=b.get('season'),episode=b.get('episode'),ashdi_url=_text(b.get('ashdi'),2048))
            except Exception as e:return {'voices':[],'providers':{},'error':type(e).__name__}
        if cmd=='step':return self._step(b,1 if int(b.get('dir') or 1)>0 else -1)
        if cmd=='next/play':return self._step(b,1)
        if cmd=='next/cancel':return {'ok':True}
        if cmd in ('mix','mix/nudge','mix/off'):
            s=self._active_session(b)
            if not s:return {'error':'Нічого не грає'}
            audio=s.get('audio') or {}
            if cmd=='mix':return {'kind':audio.get('kind'),'offset':audio.get('offset',0),'track':audio.get('track',0),'alignment':s.get('alignment')}
            m=self._meta(s);key='|'.join(str(x) for x in (m.get('cid') or m.get('id'),(s.get('release') or {}).get('magnet') or (s.get('release') or {}).get('source'),audio.get('voice_id') or audio.get('track',0)))
            offset=0.0 if cmd=='mix/off' else float(audio.get('offset',0))+float(b.get('delta',b.get('d',0)) or 0) if 'delta' in b or 'd' in b else float(b.get('offset',0))
            self.store.set_audio_nudge(key[:500],offset,verified=bool(b.get('verified')))
            if hasattr(self.sessions,'select_audio'):return self.sessions.select_audio(s['id'],offset=offset)
            return {'ok':True,'offset':offset}
        if cmd=='phone/seek':
            s=self._active_session(b);t=b.get('t',b.get('position'))
            if not s or not hasattr(self.sessions,'seek'):return {'error':'Нічого не грає'}
            r=self.sessions.seek(s['id'],float(t or 0))
            deadline=time.monotonic()+30
            while not (r.get('seek') or {}).get('in_buffer') and not (r.get('buffer') or {}).get('ready') and time.monotonic()<deadline:
                time.sleep(.25);r={**self.store.get_session(s['id']),'seek':r.get('seek')}
                if r.get('state') in ('error','stopped'):break
            return {'ok':True,'url':'/api/sessions/'+s['id']+'/phone.m3u8','from':(r.get('buffer') or {}).get('base',t),'in_buffer':bool((r.get('seek') or {}).get('in_buffer')),'session_id':s['id']}
        if cmd=='sources':
            return {'trackers':list(__import__('app_core.search',fromlist=['ALLOWED']).ALLOWED),'catalog':sorted(_catalog_hosts())}
        if cmd in ('links','inbox','names','suggest','taste','seed','directors','trailer'):return []
        if cmd=='screens':return getattr(self,'screens_provider',lambda:[])()
        return {'ok':True}
