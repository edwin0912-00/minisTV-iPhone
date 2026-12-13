import tempfile, unittest
from pathlib import Path
from app_core.store import Store
from app_core.tiny_compat import TinyCompat

class Search:
    def submit(self,p): return {'id':'j1','state':'done','items':[{'title':'Result'}]}
class Sessions: pass
class Catalog:
    def search(self,q): return [{'title':'Arrival','url':'https://rezka.ag/films/123-arrival.html','poster':'p','info':'2016'}]
class TinyCompatTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.store=Store(Path(self.tmp.name)/'x.db')
        self.c=TinyCompat(self.store,Search(),Sessions(),catalog=Catalog())
    def tearDown(self): self.store.close(); self.tmp.cleanup()
    def test_catalog_search_contract_and_query(self):
        r=self.c.dispatch('kino/search',{'q':'Arrival'})
        self.assertEqual(r[0]['title'],'Arrival'); self.assertEqual(r[0]['url'],'https://rezka.ag/films/123-arrival.html'); self.assertEqual(r[0]['type'],'film')
    def test_search2_is_real_discovery_card_and_reuses_catalog_query(self):
        a=self.c.dispatch('kino/search',{'q':'Arrival'})
        r=self.c.dispatch('kino/search2',{'q':'Arrival'})
        self.assertEqual(r['items'][0]['title'],'Arrival'); self.assertEqual(r['items'][0]['id'],'123'); self.assertEqual(r['items'][0]['url'],a[0]['url'])
        self.assertEqual(r['items'][0]['av'],{'rz':True}); self.assertEqual(r['status'],'done')
    def test_favorite_persists_home_and_title_progress(self):
        self.c.dispatch('kino/bookmark',{'id':'123','url':'https://rezka.ag/films/123-arrival.html','title':'Arrival','on':True})
        self.assertEqual(self.c.dispatch('kino/home')['fav'][0]['title'],'Arrival')
        title=self.c.dispatch('kino/title',{'url':'https://rezka.ag/films/123-arrival.html'})
        self.assertTrue(title['bookmarked']); self.assertEqual(title['id'],'123')
    def test_title_rejects_non_provider_and_manual_urls(self):
        self.assertIn('error',self.c.dispatch('kino/title',{'url':'https://example.com/x'}))
        self.assertIn('error',self.c.dispatch('kino/title',{}))
        self.assertIn('error',self.c.dispatch('kino/title',{'url':'https://user:pass@rezka.ag/films/123.html'}))
        self.assertIn('error',self.c.dispatch('kino/title',{'url':'https://rezka.ag:8443/films/123.html'}))
    def test_download_list_is_real_local_keep_session_list(self):
        r=self.c.dispatch('kino/downloads'); self.assertEqual(r['torrents'],[]); self.assertEqual(r['folder'],'Цей iPhone')

if __name__=='__main__': unittest.main()

class Voice:
    def __init__(self):self.resolved=None
    def discover(self,url,use_browser=False,season=None,episode=None):
        return {'status':'ready','title':'Arrival','voices':[{'id':'ua1','label':'Dubbing','language':'uk'}],'seasons':[{'n':1,'episodes':[1,2]}]}
    def resolve(self,url,voice_id,use_browser=False,season=None,episode=None):
        self.resolved=(url,voice_id,season,episode);return {'status':'ready','url':'https://rezka.ag/media.mp4'}
class LocalSessions:
    def __init__(self,store):self.store=store;self.checkpoints=[]
    def prepare(self,p):return self.store.create_session(p['film'],p['release'],p['mode'],p.get('audio'))
    def start(self,sid,target=None):return self.store.update_session(sid,state='buffering',progress={'target':target,'stream_url':'/api/sessions/'+sid+'/phone.m3u8'})
    def status(self,sid):return self.store.get_session(sid)
    def checkpoint(self,sid,pos,paused=None):
        self.checkpoints.append((sid,pos,paused)); changes={'position':pos}
        if paused is not None:changes['state']='paused' if paused else 'playing'
        return self.store.update_session(sid,**changes)

class TinyFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.store=Store(Path(self.tmp.name)/'flow.db');self.voice=Voice();self.sessions=LocalSessions(self.store)
        self.c=TinyCompat(self.store,Search(),self.sessions,voices=self.voice,catalog=Catalog())
    def tearDown(self):self.store.close();self.tmp.cleanup()
    def test_query_card_title_voice_phone_session_and_checkpoint(self):
        card=self.c.dispatch('kino/search',{'q':'Arrival'})[0]
        detail=self.c.dispatch('kino/title',{'url':card['url']})
        self.assertEqual(detail['translator'],'ua1');self.assertEqual(detail['seasons'],[{'n':1,'episodes':[1,2]}])
        result=self.c.dispatch('kino/stream',{'id':detail['id'],'url':card['url'],'title':detail['title'],'series':False,'translator':detail['translator'],'from':37})
        self.assertIn('/api/sessions/',result['url']);self.assertEqual(result['target'],'phone')
        session=self.store.get_session(result['session_id']);self.assertEqual(session['position'],37);self.assertEqual(session['film']['tiny']['translator'],'ua1')
        self.c.dispatch('kino/progress',{'id':detail['id'],'session_id':result['session_id'],'position':44,'duration':120,'absolute':True,'paused':True})
        self.assertEqual(self.sessions.checkpoints,[(result['session_id'],44.0,True)])
        state=self.c.state();self.assertEqual(state['cast']['target'],'phone');self.assertFalse(state['cast']['connected']);self.assertEqual(state['cast']['title'],'');self.assertEqual(state['kino']['target'],'phone');self.assertEqual(state['kino']['id'],detail['id'])
    def test_cartoon_title_accepted_and_seasons_resolve_by_cached_id(self):
        url='https://rezka.ag/cartoons/1890-kotopes-1998.html'
        d=self.c.dispatch('kino/title',{'url':url});self.assertTrue(d['series']);self.assertEqual(d['id'],'1890')
        self.assertEqual(self.c.dispatch('kino/episodes',{'id':'1890','translator':'ua1'}),[{'n':1,'episodes':[1,2]}])


class RecordingCatalog:
    def __init__(self):self.queries=[]
    def search(self,q):
        self.queries.append(q)
        return [{'title':'Котопес','url':'https://rezka.ag/cartoons/1-kotopes.html','info':'1998','type':'series'}]
class QueryNormalizationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.store=Store(Path(self.tmp.name)/'norm.db');self.catalog=RecordingCatalog();self.c=TinyCompat(self.store,Search(),Sessions(),catalog=self.catalog)
    def tearDown(self):self.store.close();self.tmp.cleanup()
    def test_localized_seed_is_resolved_and_both_routes_share_fetch(self):
        card=self.c.dispatch('kino/search',{'q':'Котопес'})[0]
        d=self.c.dispatch('kino/search2',{'q':'Котопес'})
        self.assertEqual(self.catalog.queries,['CatDog']);self.assertEqual(card['effective_query'],'CatDog');self.assertEqual(d['effective_query'],'CatDog')
        self.assertEqual(d['items'][0]['id'],'1')

    def test_home_history_excludes_unopenable_legacy_rows_without_deleting_them(self):
        old=self.store.create_session({'title':'Old torrent row'}, {'magnet':'magnet:?xt=urn:btih:abcd'}, 'bounded')
        self.store.update_session(old['id'],state='stopped')
        provider=self.store.create_session({'title':'Arrival','tiny':{'id':'123','title':'Arrival','url':'https://rezka.ag/films/123-arrival.html'}},{'source':'https://example.org/media.mp4'},'bounded')
        self.store.update_progress(provider['id'],75)
        rows=self.c.dispatch('kino/home')['history']
        self.assertEqual([x['title'] for x in rows],['Arrival']);self.assertIsNotNone(self.store.get_session(old['id']))
