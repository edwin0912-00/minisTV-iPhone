"""Local asynchronous TinySearch adapter with private bounded persistence."""
from __future__ import annotations
import copy, json, os, queue, subprocess, sys, tempfile, threading, time, uuid
from pathlib import Path
from app_core.search_titles import seed_catalog, resolve_title, learn_catalog

ALLOWED = ('jacred', 'apibay', 'knaben', 'torrentscsv', 'eztv', 'nyaa', 'therarbg', 'limetorrents', 'yts', 'rutor', 'bt4g')
DEFAULT = ('jacred', 'apibay', 'knaben')
TTL = 600
MAX_JOBS = 30
MAX_ITEMS = 100
MAX_BYTES = 2_000_000

class SearchService:
    def __init__(self, state_dir=None, script=None, *, _clock=None, _runner=None):
        self.state_dir = Path(state_dir or os.environ.get('MINIS_TV_STATE_DIR') or '.local')
        self.script = Path(script or Path(__file__).resolve().parent.parent / 'tsearch.py')
        self._clock = _clock or time.time
        self._runner = _runner or self._run_child
        self._lock = threading.RLock()
        self._q = queue.Queue(maxsize=20)
        self._jobs, self._cache, self._health = {}, {}, {}
        self._title_catalog = seed_catalog()
        self._last_search = None
        self._closed = False
        self._stop=threading.Event()
        self.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        try: os.chmod(self.state_dir, 0o700)
        except OSError: pass
        self._load()
        self._load_title_catalog()
        self._worker = threading.Thread(target=self._work, name='tinysearch-local', daemon=True)
        self._worker.start()

    @staticmethod
    def _run_child(args, timeout):
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)

    def _copy(self, j):
        return copy.deepcopy({k:v for k,v in j.items() if not k.startswith('_')})

    def _load_title_catalog(self):
        p = self.state_dir / 'tinysearch-titles.json'
        try:
            d = json.loads(p.read_text())
            if isinstance(d, dict):
                for canonical, aliases in list(d.items())[:1000]:
                    if isinstance(canonical, str) and isinstance(aliases, list):
                        self._title_catalog[canonical[:180]] = [str(a)[:180] for a in aliases[:2000] if isinstance(a, str)]
        except (OSError, ValueError, TypeError): pass

    def _save_title_catalog(self):
        raw = json.dumps(self._title_catalog, ensure_ascii=False, separators=(',', ':')).encode()
        if len(raw) > 2_000_000: return
        fd, tmp = tempfile.mkstemp(prefix='.titles-', dir=str(self.state_dir))
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, 'wb') as f: f.write(raw); f.flush(); os.fsync(f.fileno())
            os.replace(tmp, self.state_dir / 'tinysearch-titles.json')
            os.chmod(self.state_dir / 'tinysearch-titles.json', 0o600)
        finally:
            if os.path.exists(tmp): os.unlink(tmp)

    def _save(self):
        data = {'jobs': sorted(self._jobs.values(), key=lambda x: x['created_at'])[-MAX_JOBS:],
                'cache': self._cache, 'health': self._health, 'last_search': self._last_search}
        raw = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode()
        if len(raw) > MAX_BYTES:
            data['cache'] = {}; data['jobs'] = data['jobs'][-10:]
            raw = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode()
            while len(raw)>MAX_BYTES and len(data['jobs'])>1:
                data['jobs'].pop(0);raw=json.dumps(data,ensure_ascii=False,separators=(',',':')).encode()
        fd, tmp = tempfile.mkstemp(prefix='.search-', dir=str(self.state_dir))
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, 'wb') as f: f.write(raw); f.flush(); os.fsync(f.fileno())
            os.replace(tmp, self.state_dir / 'tinysearch.json')
            os.chmod(self.state_dir / 'tinysearch.json', 0o600)
        finally:
            if os.path.exists(tmp): os.unlink(tmp)

    def _load(self):
        p = self.state_dir / 'tinysearch.json'
        if not p.exists(): return
        try:
            d = json.loads(p.read_text())
            for j in d.get('jobs', [])[-MAX_JOBS:]:
                if j.get('state') in ('queued','running'):
                    j['state']='error'; j['errors']=['Interrupted before completion']; j['updated_at']=self._clock()
                if 'query' in j:
                    j.setdefault('original_query', j['query'])
                    j.setdefault('effective_query', j['query'])
                    j.setdefault('display_query', j['effective_query'])
                    j.setdefault('corrected_query', None)
                    j.setdefault('correction_reason', None)
                    j.setdefault('correction', {'original': j['original_query'], 'effective': j['effective_query'], 'reason': None, 'confidence': 1.0})
                    j.setdefault('alternatives', [])
                self._jobs[j['id']] = j
            self._cache = d.get('cache', {})
            self._health = d.get('health', {})
            self._last_search = d.get('last_search')
            self._save()
        except (OSError, ValueError, TypeError):
            self._jobs = {}; self._cache = {}; self._health = {}

    def submit(self, payload):
        if not isinstance(payload, dict): raise ValueError('payload must be a dict')
        query = payload.get('query', payload.get('q', ''))
        if not isinstance(query, str) or not query.strip() or len(query) > 180: raise ValueError('query must be 1–180 characters')
        query = query.strip()
        orig = payload.get('original', payload.get('orig', ''))
        if not isinstance(orig, str) or len(orig) > 180: raise ValueError('original must be at most 180 characters')
        orig.encode('utf-8');query.encode('utf-8')
        film = payload.get('film', False)
        if not isinstance(film, bool): raise ValueError('film must be boolean')
        src = payload.get('sources', list(DEFAULT))
        if not isinstance(src, list) or not src or any(not isinstance(s,str) or s not in ALLOWED for s in src): raise ValueError('invalid sources')
        src = list(dict.fromkeys(src))
        title_match = resolve_title(query, self._title_catalog, authoritative=bool(orig.strip()))
        correction = title_match['correction']
        effective_query = correction['effective']
        key = json.dumps([effective_query.lower(), orig.strip().lower(), film, src], separators=(',',':'))
        now = self._clock()
        with self._lock:
            if self._closed: raise RuntimeError('SearchService is closed')
            for j in self._jobs.values():
                if j.get('_key') == key and j['state'] in ('queued','running'):
                    duplicate = self._copy(j)
                    duplicate.update(query=query, original_query=query, effective_query=effective_query,
                                     display_query=effective_query,
                                     corrected_query=effective_query if effective_query != query else None,
                                     correction_reason=correction['reason'], correction=copy.deepcopy(correction),
                                     alternatives=copy.deepcopy(title_match['suggestions']))
                    return duplicate
            cached = self._cache.get(key)
            if cached and now - cached.get('time',0) < TTL:
                job = {'id':uuid.uuid4().hex, 'query':query, 'original_query':query, 'effective_query':effective_query,
                       'display_query':effective_query, 'corrected_query':effective_query if effective_query != query else None,
                       'correction_reason':correction['reason'], 'correction':copy.deepcopy(correction), 'alternatives':title_match['suggestions'],
                       'state':'done','created_at':now,'updated_at':now,
                       'items':copy.deepcopy(cached['items']), 'count':cached['count'],'errors':copy.deepcopy(cached['errors']),
                       'cached':True,'sources':copy.deepcopy(cached['sources']), '_key':key}
                self._jobs[job['id']]=job; self._prune(); self._save(); return self._copy(job)
            job = {'id':uuid.uuid4().hex, 'query':query, 'original_query':query, 'effective_query':effective_query,
                   'display_query':effective_query, 'corrected_query':effective_query if effective_query != query else None,
                   'correction_reason':correction['reason'], 'correction':copy.deepcopy(correction), 'alternatives':title_match['suggestions'],
                   'state':'queued','created_at':now,'updated_at':now,
                   'items':[],'count':0,'errors':[],'cached':False,
                   'sources':{s:{'state':'queued','count':0} for s in src}, '_key':key,
                   '_original':orig.strip(),'_film':film,'_source_list':src,
                   '_imdb':payload.get('imdb') if isinstance(payload.get('imdb'),str) and len(payload.get('imdb'))<=20 else ''}
            self._jobs[job['id']]=job; self._prune()
            try: self._q.put_nowait(job['id'])
            except queue.Full:
                self._jobs.pop(job['id'],None); raise RuntimeError('search queue is full')
            self._save(); return self._copy(job)

    def _prune(self):
        completed=sorted((j for j in self._jobs.values() if j['state'] not in ('queued','running')),key=lambda x:x['created_at'])
        for job in completed:
            if len(self._jobs)<=MAX_JOBS:break
            self._jobs.pop(job['id'],None)
        now=self._clock();hot=[(k,v) for k,v in self._cache.items() if now-v.get('time',0)<TTL]
        self._cache=dict(sorted(hot,key=lambda x:x[1].get('time',0))[-MAX_JOBS:])

    def _work(self):
        while True:
            ident = self._q.get()
            if ident is None: self._q.task_done(); return
            try: self._execute(ident)
            finally: self._q.task_done()

    def _execute(self, ident):
        with self._lock:
            j=self._jobs.get(ident)
            if not j or self._closed: return
            j['state']='running'; j['updated_at']=self._clock(); self._save()
            gap = 10 - (self._clock()-self._last_search) if self._last_search is not None else 0
        if gap > 0 and self._stop.wait(gap):return
        with self._lock:
            if self._closed:return
            self._last_search=self._clock(); self._save()
        args=[sys.executable, str(self.script), j['effective_query'], '--sources', ','.join(j['_source_list']), '--json', '--top', str(MAX_ITEMS)]
        if j['_original']: args += ['--orig',j['_original']]
        if j['_film']: args += ['--film']
        if j.get('_imdb'): args += ['--imdb', j['_imdb']]
        try: args += ['--free-bytes', str(int(__import__('shutil').disk_usage(self.state_dir).free))]
        except OSError: pass
        try:
            proc=self._runner(args, 60)
            if isinstance(proc, dict): out, err, code=proc.get('stdout',''),proc.get('stderr',''),proc.get('returncode',0)
            else: out, err, code=proc.stdout,proc.stderr,proc.returncode
            if code: raise RuntimeError('tsearch exited with status %s'%code)
            if len(out.encode('utf-8') if isinstance(out,str) else out)>1_000_000:raise ValueError('Search result exceeds size limit')
            data=json.loads(out)
            json.dumps(data,ensure_ascii=False).encode('utf-8')
            if not isinstance(data,dict) or not isinstance(data.get('items',[]),list): raise ValueError('invalid JSON result')
            items=data.get('items',[])[:MAX_ITEMS]
            errors=[]
            raw_errors=data.get('errors',{})
            if isinstance(raw_errors,dict): errors=[{'source':str(k),'error':str(v)[:160]} for k,v in raw_errors.items()]
            srcstates={}
            for s in j['_source_list']:
                failed=any(e['source']==s for e in errors)
                srcstates[s]={'state':'error' if failed else 'ok','count':sum(1 for r in items if isinstance(r,dict) and r.get('tracker')==s)}
            # Source status reflects this query only; no stderr/source claims are trusted as health.
            with self._lock:
                for s,v in srcstates.items(): self._health[s]={'state':v['state'],'last_query':self._clock(),'count':v['count']}
                learn_catalog(self._title_catalog, j['original_query'], items)
                self._save_title_catalog()
                j.update(state='done',updated_at=self._clock(),items=items,count=len(items),errors=errors,sources=srcstates)
                self._cache[j['_key']]={'time':self._clock(),'items':items,'count':len(items),'errors':errors,'sources':srcstates}
                self._save()
        except Exception as e:
            msg='Search failed: '+type(e).__name__
            if isinstance(e, subprocess.TimeoutExpired): msg='Search timed out (60s)'
            with self._lock:
                j.update(state='error',updated_at=self._clock(),errors=[msg])
                for s in j['_source_list']:
                    self._health[s]={'state':'error','last_query':self._clock(),'count':0}
                j['sources']={s:{'state':'error','count':0} for s in j['_source_list']}; self._save()

    def get(self, job_id):
        with self._lock: return self._copy(self._jobs[job_id]) if job_id in self._jobs else None
    def search_sync(self, payload, timeout=40):
        """Blocking search through the same queue, 10 s gap and cache (never a second, unpaced path)."""
        j=self.submit(payload); deadline=time.monotonic()+timeout
        while j and j['state'] in ('queued','running') and time.monotonic()<deadline:
            if self._stop.wait(.2): break
            j=self.get(j['id']) or j
        return j
    def recent(self, limit=20):
        if not isinstance(limit,int) or limit<0: raise ValueError('limit must be nonnegative')
        with self._lock: return [self._copy(j) for j in sorted(self._jobs.values(),key=lambda x:x['created_at'],reverse=True)[:min(limit,MAX_JOBS)]]
    def sources(self):
        with self._lock: return [{'name':s,'state':self._health.get(s,{}).get('state','unknown'), **copy.deepcopy(self._health.get(s,{}))} for s in ALLOWED]
    def close(self):
        with self._lock:
            if self._closed: return
            self._closed=True;self._stop.set()
            for job in self._jobs.values():
                if job['state'] in ('queued','running'):job.update(state='error',errors=['Interrupted by service shutdown'],updated_at=self._clock())
            while True:
                try:self._q.get_nowait();self._q.task_done()
                except queue.Empty:break
            self._save()
        self._q.put(None)
        if threading.current_thread() is not self._worker: self._worker.join(timeout=65)
