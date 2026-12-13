"""Film-first catalogue discovery via ordinary HDRezka-style HTML/browser flow on a user-chosen public mirror."""
from __future__ import annotations
import html, os, re, urllib.parse, urllib.request, zlib
from html.parser import HTMLParser

BASE=os.environ.get('MINIS_TV_CATALOG_BASE','https://rezka.ag').rstrip('/')
CHALLENGE=('captcha','verify you are human','access denied','підтвердіть, що ви не робот','подтвердите, что вы не робот')
_PATH=re.compile(r'/(films|series|cartoons|animation|anime)/')
_VOID={'area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr'}
class _Cards(HTMLParser):
    def __init__(self): super().__init__(convert_charrefs=True); self.cards=[]; self.card=None; self.depth=0; self.field=None
    def handle_starttag(self,t,attrs):
        a=dict(attrs); cls=(a.get('class') or '').split()
        if 'b-content__inline_item' in cls:
            self.card={'url':a.get('data-url',''),'title':'','poster':'','info':'','type':'film'}; self.cards.append(self.card); self.depth=1
        elif self.card:
            if t not in _VOID:self.depth+=1
            if t=='a' and re.match(r'https://[^/]+/(films|series|cartoons|animation|anime)/',a.get('href') or ''):self.card['url']=a['href']
            if t=='img':self.card['poster']=a.get('src') or a.get('data-src') or ''
            if 'b-content__inline_item-link' in cls or 'b-content__inline_item__title' in cls:self.field='title'
            elif self.field=='title' and t=='div':self.field='info'
    def handle_data(self,d):
        if self.card:
            if self.field=='info':self.card['info']=(self.card['info']+' '+d).strip()
            elif self.field=='title':self.card['title']=(self.card['title']+' '+d).strip()
    def handle_endtag(self,t):
        if self.card and t not in _VOID:
            self.depth-=1
            if self.depth<=0:self.card=None;self.field=None

class Catalog:
    def __init__(self,opener=None,timeout=12,browser_runner=None,base_url=None):
        self.opener,self.timeout,self.browser_runner=opener,timeout,browser_runner;self._tab=None
        self.base=(base_url or BASE).rstrip('/');host=(urllib.parse.urlsplit(self.base).hostname or 'rezka.ag').removeprefix('www.')
        self.hosts={host,'www.'+host}
    def _ok(self,u):
        p=urllib.parse.urlsplit(u or '')
        return p.hostname in self.hosts and bool(_PATH.search(p.path))
    def _type(self,u):return 'series' if re.search(r'/(series|cartoons|animation)/',urllib.parse.urlsplit(u).path) else 'film'
    def _browser_search(self,url):
        run=self.browser_runner
        if not run:return None
        try:
            info=run('get_page_info',tab_id=self._tab) if self._tab is not None else {}
            data=info.get('data',info) if isinstance(info,dict) else {}
            if not data.get('success') or data.get('page_url')!=url:
                r=run('new_tab',url=url);data=r.get('data',r) if isinstance(r,dict) else {}
                self._tab=data.get('tab_id')
            if self._tab is None:return None
            run('wait_for_dom_stable',timeout=10,tab_id=self._tab)
            js='return Array.from(document.querySelectorAll(".b-content__inline_item")).map(e=>({url:e.getAttribute("data-url")||e.querySelector("a[href]")?.href||"",title:e.querySelector(".b-content__inline_item-link a,.b-content__inline_item__title a")?.innerText||"",poster:e.querySelector("img")?.getAttribute("src")||e.querySelector("img")?.getAttribute("data-src")||"",info:e.querySelector(".b-content__inline_item-link div")?.innerText||""})).filter(x=>x.url&&x.title)'
            r=run('execute_js',script=js,tab_id=self._tab);data=r.get('data',r) if isinstance(r,dict) else {}
            result=data.get('result',[])
            if isinstance(result,dict):result=result.get('result',[])
            cards=[dict(c,type=self._type(c.get('url',''))) for c in (result if isinstance(result,list) else []) if isinstance(c,dict) and self._ok(c.get('url',''))]
            if cards:return cards[:30]
            readable=run('get_readable',tab_id=self._tab);text=str((readable.get('data',readable) if isinstance(readable,dict) else {}).get('text','')).lower()
            if any(x in text for x in CHALLENGE):
                return {'error':'catalog_unavailable','status':'needs_verification','message':'Provider verification is required in the opened browser tab'}
            return {'error':'catalog_unavailable','status':'needs_verification','message':'Provider search returned no verifiable result cards'}
        except Exception:return {'error':'catalog_unavailable','status':'unavailable','message':'Normal browser catalogue search failed'}
    def search(self,q):
        q=str(q or '').strip()
        if not q:return []
        url=self.base+'/search/?do=search&subaction=search&q='+urllib.parse.quote_plus(q)
        req=urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Safari/604.1','Accept':'text/html','Accept-Encoding':'gzip, deflate'})
        try:
            if self.opener:raw=self.opener(req,self.timeout)
            else:
                with urllib.request.urlopen(req,timeout=self.timeout) as r:
                    if (urllib.parse.urlsplit(r.geturl()).hostname or '') not in self.hosts:return {'error':'catalog_unavailable','status':'needs_verification','message':'Provider redirected to another host; set that mirror in settings if you trust it'}
                    raw=r.read(2_000_001)
            if isinstance(raw,bytes):
                if raw.startswith(b'\x1f\x8b'):raw=zlib.decompressobj(16+zlib.MAX_WBITS).decompress(raw,2_000_000)
                raw=raw[:2_000_000].decode('utf-8','replace')
            if any(x in str(raw)[:50000].lower() for x in CHALLENGE):
                return self._browser_search(url) or {'error':'catalog_unavailable','status':'needs_verification','message':'Provider verification required; no challenge was bypassed'}
            p=_Cards();p.feed(str(raw)[:2_000_000]);out=[]
            for c in p.cards:
                u=c['url']
                if not self._ok(u) or not c['title']:continue
                c['title']=html.unescape(c['title']).strip();c['info']=html.unescape(c['info']).strip();c['url']=u.split('#',1)[0];c['type']=self._type(u);out.append(c)
            if out:return out[:30]
            return self._browser_search(url) or {'error':'catalog_unavailable','status':'needs_verification','message':'Provider search returned no verifiable result cards'}
        except Exception:
            return self._browser_search(url) or {'error':'catalog_unavailable','status':'unavailable','message':'Provider search could not be verified'}
