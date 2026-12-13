"""Discover and resolve Rezka voiceover providers through normal site flow.

No challenge solving, opaque URL decoding, or media downloading is performed.
"""
from __future__ import annotations

import html
import http.client
import ipaddress
import json
import os
import re
import socket
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Version/17.0 Mobile/15E148 Safari/604.1"
MAX_BYTES = 2 * 1024 * 1024
TIMEOUT = 15
DEFAULT_HOSTS = {"rezka.ag"}


class _VoiceParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items, self._current = [], None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "b-translator__item" in a.get("class", "").split() and (a.get("data-id") or a.get("data-translator_id")):
            ident = a.get("data-translator_id") or a.get("data-id")
            self._current = {"id": ident, "title": a.get("title") or a.get("data-title") or "", "text": "", "lang": a.get('data-language') or a.get('data-lang') or ''}
            self.items.append(self._current)
        elif tag=='img' and self._current is not None and re.search(r'/ua\.|украин|україн|ukrain', ' '.join(a.get(k,'') for k in ('src','alt','title')),re.I):
            self._current['lang']='uk'

    def handle_data(self, data):
        if self._current is not None:
            self._current["text"] += data

    def handle_endtag(self, tag):
        if self._current is not None and tag in ("div", "li", "a", "span", "button"):
            self._current = None


def _private_host(host):
    try:
        ips = {ipaddress.ip_address(host.strip("[]"))}
    except ValueError:
        try:
            ips = {ipaddress.ip_address(x[4][0]) for x in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)}
        except (OSError, ValueError):
            return False
    return any(not ip.is_global for ip in ips)


def _clean_url(url, allowed):
    try:
        p = urllib.parse.urlsplit(str(url))
        host = (p.hostname or "").lower().rstrip(".")
        if p.scheme.lower() != "https" or not host or p.username is not None or p.password is not None:
            return None
        if _private_host(host) or not any(host == x or host.endswith("." + x) for x in allowed):
            return None
        port = p.port
        if port not in (None, 443):
            return None
        return urllib.parse.urlunsplit(("https", host, p.path or "/", p.query, ""))
    except (ValueError, TypeError):
        return None


def _extract_id(url):
    p = urllib.parse.urlsplit(url)
    if not re.search(r"/(?:films|series|cartoons|animation)/", p.path, re.I):
        return ""
    m = re.search(r"(\d+)(?:-[^/]*)?/?$", p.path)
    return m.group(1) if m else ""


def _challenge(text, title=""):
    s = (title + " " + text[:30000]).lower()
    return any(x in s for x in ("captcha", "verify you are human", "підтвердіть, що ви не робот", "подтвердите, что вы не робот", "проверяем, что вы не бот", "що ви не бот", "access denied", "login required"))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, allowed):
        super().__init__(); self.allowed = allowed
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _clean_url(newurl, self.allowed):
            raise urllib.error.HTTPError(req.full_url, code, "Redirect to unapproved host", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class VoiceService:
    def __init__(self, state_dir=None, browser_runner=None, http_client=None):
        self.state_dir = Path(state_dir or os.environ.get("MINIS_TV_STATE_DIR") or (Path(__file__).resolve().parents[1] / ".local"))
        self.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            self.state_dir.chmod(0o700)
        except OSError:
            pass
        self.browser_runner, self.http_client = browser_runner, http_client
        raw = os.environ.get("MINISTV_VOICE_HOST_ALLOWLIST", "")
        self.allowed = set(DEFAULT_HOSTS) | {x.lower().strip(".") for x in raw.split(",") if x.strip()}
        mirror = (urllib.parse.urlsplit(os.environ.get("MINIS_TV_CATALOG_BASE", "")).hostname or "").lower().removeprefix("www.")
        if mirror:
            self.allowed.add(mirror)

    def allow_host(self, host):
        """User-chosen public mirror (settings). Private/LAN hosts are still refused by _clean_url."""
        h = (host or "").lower().strip(".").removeprefix("www.")
        if h and re.fullmatch(r"[a-z0-9.-]{3,253}", h):
            self.allowed.add(h)

    def _run_browser(self, action, **kw):
        if self.browser_runner:
            return self.browser_runner(action, **kw)
        args = ["minis-browser-use", action]
        for k, v in kw.items():
            args += ["--" + k.replace("_", "-"), str(v)]
        try:
            p = subprocess.run(args, capture_output=True, text=True, timeout=40, check=False)
            out = json.loads(p.stdout or "{}")
            return out.get("data", out)
        except Exception:
            return {"success": False, "text": "Browser bridge unavailable"}

    @staticmethod
    def _payload(result):
        if not isinstance(result,dict):return {'success':False,'text':'Invalid browser result'}
        data=result.get('data',result)
        if not isinstance(data,dict):return {'success':False,'text':'Invalid browser result'}
        data=dict(data);text=data.get('text','')
        if isinstance(text,str):
            match=re.search(r'\btab_id:\s*(\d+)\s*$',text)
            if match:
                data.setdefault('tab_id',int(match.group(1)));text=text[:match.start()].rstrip()
            title=re.search(r'^Title:\s*(.*)',text)
            if title:data.setdefault('title',title.group(1))
            try:data.setdefault('result',json.loads(text))
            except (ValueError,TypeError):pass
        return data

    def _browser_discover(self, url, film_id):
        cache_file=self.state_dir/'voice-tabs.json'
        try:tabs=json.loads(cache_file.read_text())
        except (OSError,ValueError):tabs={}
        tab=tabs.get(url)
        r=self._payload(self._run_browser('get_page_info',tab_id=tab)) if isinstance(tab,int) else {}
        if not r.get('success') or r.get('page_url')!=url:
            r=self._payload(self._run_browser('new_tab',url=url));tab=r.get('tab_id')
        if tab is None:
            tab=self._payload(self._run_browser('get_page_info')).get('tab_id')
        if isinstance(tab,int):
            tabs[url]=tab;tabs=dict(list(tabs.items())[-20:])
            try:
                temporary=cache_file.with_suffix('.tmp');temporary.write_text(json.dumps(tabs));temporary.chmod(0o600);os.replace(temporary,cache_file)
            except OSError:pass
        if tab is None:
            info = self._payload(self._run_browser("get_page_info"))
            tab = info.get("tab_id")
        if not r.get("success", True):
            return self._result("error", film_id, url, tab, "Could not open the provider page")
        self._run_browser('wait_for_dom_stable',timeout=10,**({'tab_id':tab} if tab is not None else {}))
        r = self._payload(self._run_browser("get_readable", **({"tab_id": tab} if tab is not None else {})))
        text = str(r.get("text", ""))
        title = str(r.get("title", ""))
        if _challenge(text, title):
            return self._result("needs_verification", film_id, url, tab, "Complete verification in the opened browser tab, then retry")
        js = 'return Array.from(document.querySelectorAll(".b-translator__item[data-id],.b-translator__item[data-translator_id]")).map(e=>({id:e.getAttribute("data-translator_id")||e.getAttribute("data-id"),label:e.getAttribute("title")||e.innerText||"",lang:(e.querySelector("img[src*=flags][src*=ua],img[alt*=Украин],img[title*=Украин]")?"uk":(e.getAttribute("data-language")||e.getAttribute("data-lang")||""))}))'
        d = self._payload(self._run_browser("execute_js", script=js, **({"tab_id": tab} if tab is not None else {})))
        voices = self._voices(d.get("result", d.get("text", [])))
        meta_js = 'const seasons=Array.from(document.querySelectorAll(".b-simple_season__item[data-tab_id],.b-simple_season__item[data-season_id]")).map(s=>{const n=Number(s.getAttribute("data-season_id")||s.getAttribute("data-tab_id"));const selector=`.b-simple_episode__item[data-id],.b-simple_episode__item[data-episode_id]`;const episodes=Array.from(document.querySelectorAll(selector)).filter(e=>!e.getAttribute("data-season_id")||Number(e.getAttribute("data-season_id"))===n).map(e=>Number(e.getAttribute("data-episode_id")||e.getAttribute("data-id"))).filter(Number.isInteger);return {n,episodes:Array.from(new Set(episodes)).sort((a,b)=>a-b)}}).filter(x=>Number.isInteger(x.n)&&x.n>0&&x.episodes.length);return {seasons,title:document.querySelector("h1")?.innerText||document.title||"",original:document.querySelector(".b-post__origtitle")?.innerText||"",poster:document.querySelector(".b-sidecover img")?.src||"",series_id:(location.pathname.split("/").pop().match(/^(\\d+)/)||[])[1]||""}'
        metadata=self._payload(self._run_browser("execute_js",script=meta_js,**({"tab_id":tab} if tab is not None else {}))).get("result",{})
        if not isinstance(metadata,dict): metadata={}
        if not voices:
            return self._result("error", film_id, url, tab, "No voice providers found in the page")
        return {"status":"ready", "provider":"hdrezka", "film_id":film_id, "voices":voices, "url":url, "tab_id":tab, **metadata}

    def _result(self, status, film_id, url, tab, message):
        return {"status":status, "provider":"hdrezka", "film_id":film_id, "voices":[], "url":url, "tab_id":tab, "message":message}

    @staticmethod
    def _voices(items):
        if isinstance(items, str):
            try: items=json.loads(items)
            except ValueError: return []
        if not isinstance(items, list): return []
        out, seen = [], set()
        for x in items:
            if not isinstance(x, dict): continue
            ident = str(x.get("id", "")).strip()
            if not ident or not re.fullmatch(r"[\w.-]{1,80}", ident, re.UNICODE) or ident in seen: continue
            seen.add(ident)
            label = html.unescape(str(x.get("label") or x.get("title") or x.get("text") or "")).strip()
            if not label: continue
            lang = str(x.get("lang") or x.get("language") or ("uk" if re.search(r"укр|україн|ukrain|\bua\b", label, re.I) else ""))
            out.append({"id":ident, "label":label, "provider":"hdrezka", "language":lang})
        return out

    def discover(self, url, use_browser=False, season=None, episode=None):
        safe = _clean_url(url, self.allowed)
        if not safe: return self._result("error", "", "", None, "URL must be HTTPS on an approved public provider host")
        film_id = _extract_id(safe)
        if not film_id: return self._result("error", "", safe, None, "Unsupported provider film URL")
        if use_browser: return self._browser_discover(safe, film_id)
        try:
            if self.http_client:
                res = self.http_client(safe, timeout=TIMEOUT, max_bytes=MAX_BYTES)
                status, body = res if isinstance(res, tuple) else (res.status_code, res.content)
            else:
                opener = urllib.request.build_opener(_NoRedirect(self.allowed))
                req = urllib.request.Request(safe, headers={"User-Agent":UA, "Accept":"text/html"})
                with opener.open(req, timeout=TIMEOUT) as response:
                    status = response.status
                    body = response.read(MAX_BYTES + 1)
            if status in (401, 403, 429): return self._result("needs_verification", film_id, safe, None, "Provider requires verification; open it in the browser")
            if len(body) > MAX_BYTES: return self._result("error", film_id, safe, None, "Provider page exceeds size limit")
            text = body.decode("utf-8", "replace") if isinstance(body, bytes) else str(body)
            title_m = re.search(r"<title[^>]*>(.*?)</title", text, re.I|re.S)
            title = html.unescape(title_m.group(1)) if title_m else ""
            if _challenge(text, title): return self._result("needs_verification", film_id, safe, None, "Provider requires verification; open it in the browser")
            parser = _VoiceParser(); parser.feed(text)
            voices = self._voices([{"id":x["id"],"label":x["title"] or x["text"],"lang":x.get('lang') or ("uk" if re.search(r"укр|україн|ukrain|\bua\b",x["title"]+x["text"],re.I) else "")} for x in parser.items])
            if not voices: return self._result("error", film_id, safe, None, "No voice providers found; try the normal browser flow")
            return {"status":"ready","provider":"hdrezka","film_id":film_id,"voices":voices,"url":safe}
        except urllib.error.HTTPError as e:
            return self._result("needs_verification" if e.code in (401,403,429) else "error", film_id, safe, None, "Provider requires verification" if e.code in (401,403,429) else "Provider request failed")
        except Exception:
            return self._result("error", film_id, safe, None, "Provider request failed safely")

    def resolve(self, url, voice_id, use_browser=False, season=None, episode=None):
        safe = _clean_url(url, self.allowed)
        ident = str(voice_id or "").strip()
        if not safe or not re.fullmatch(r"[\w.-]{1,80}", ident, re.UNICODE):
            return {"status":"error","provider":"hdrezka","voice_id":ident if len(ident)<81 else "","message":"Invalid provider URL or voice identifier"}
        if not use_browser:
            return {"status":"needs_verification","provider":"hdrezka","voice_id":ident,"message":"Select the voice in the normal browser player; direct media resolution is unavailable"}
        d = self._browser_discover(safe, _extract_id(safe))
        tab = d.get("tab_id")
        if d["status"] != "ready":
            return {"status":d["status"],"provider":"hdrezka","voice_id":ident,"tab_id":tab,"message":d.get("message", "Voice unavailable")}
        voice = next((x for x in d["voices"] if x["id"] == ident), None)
        if not voice:
            return {"status":"error","provider":"hdrezka","voice_id":ident,"tab_id":tab,"message":"Voice is not available for this title"}
        if (season is None) != (episode is None):
            return {"status":"error","provider":"hdrezka","voice_id":ident,"tab_id":tab,"message":"Season and episode must be provided together"}
        original_episode_src = "";original_episode_selected=False
        if season is not None:
            selected=self._payload(self._run_browser('execute_js',script='return {season:(document.querySelector(".b-simple_season__item.active")?.getAttribute("data-season_id")||document.querySelector(".b-simple_season__item.active")?.getAttribute("data-tab_id")),episode:(document.querySelector(".b-simple_episode__item.active")?.getAttribute("data-episode_id")||document.querySelector(".b-simple_episode__item.active")?.getAttribute("data-id"))}',**({'tab_id':tab} if tab is not None else {}))).get('result',{})
            original_episode_selected=isinstance(selected,dict) and str(selected.get('season'))==str(season) and str(selected.get('episode'))==str(episode)
            original_episode_src = self._payload(self._run_browser("execute_js", script='return (document.querySelector("video")||{}).currentSrc||""', **({"tab_id":tab} if tab is not None else {}))).get("result", "")
            if not isinstance(original_episode_src, str): original_episode_src = ""
            try: season, episode = int(season), int(episode)
            except (TypeError, ValueError): return {"status":"error","provider":"hdrezka","voice_id":ident,"tab_id":tab,"message":"Invalid season or episode"}
            if season < 1 or episode < 1 or not any(x['n']==season and episode in x['episodes'] for x in d.get('seasons', [])):
                return {"status":"error","provider":"hdrezka","voice_id":ident,"tab_id":tab,"message":"Episode is not available for this title"}
            select_js = 'const s='+json.dumps(season)+';const e='+json.dumps(episode)+';const season=document.querySelector(`.b-simple_season__item[data-season_id="${s}"],.b-simple_season__item[data-tab_id="${s}"]`);if(!season)return {error:"season_not_found"};season.click();return {ok:true}'
            result=self._payload(self._run_browser('execute_js',script=select_js,**({'tab_id':tab} if tab is not None else {}))).get('result',{})
            if not isinstance(result,dict) or not result.get('ok'):
                return {"status":"error","provider":"hdrezka","voice_id":ident,"tab_id":tab,"message":"Could not select season"}
            self._run_browser('wait_for_dom_stable',timeout=10,**({'tab_id':tab} if tab is not None else {}))
            ep_js='const s='+json.dumps(season)+';const e='+json.dumps(episode)+';const items=Array.from(document.querySelectorAll(".b-simple_episode__item[data-id],.b-simple_episode__item[data-episode_id]"));const item=items.find(x=>Number(x.getAttribute("data-episode_id")||x.getAttribute("data-id"))===e&&(!x.getAttribute("data-season_id")||Number(x.getAttribute("data-season_id"))===s));if(!item)return {error:"episode_not_found"};item.click();return {ok:true}'
            result=self._payload(self._run_browser('execute_js',script=ep_js,**({'tab_id':tab} if tab is not None else {}))).get('result',{})
            if not isinstance(result,dict) or not result.get('ok'):
                return {"status":"error","provider":"hdrezka","voice_id":ident,"tab_id":tab,"message":"Could not select episode"}
            self._run_browser('wait_for_dom_stable',timeout=10,**({'tab_id':tab} if tab is not None else {}))
        before=self._payload(self._run_browser('execute_js',script='return {src:(document.querySelector("video")||{}).currentSrc||"",active:(document.querySelector(".b-translator__item.active")||{}).getAttribute("data-translator_id")||(document.querySelector(".b-translator__item.active")||{}).getAttribute("data-id")||"",season:(document.querySelector(".b-simple_season__item.active")||{}).getAttribute("data-season_id"),episode:(document.querySelector(".b-simple_episode__item.active")||{}).getAttribute("data-episode_id")||(document.querySelector(".b-simple_episode__item.active")||{}).getAttribute("data-id")}',**({'tab_id':tab} if tab is not None else {}))).get('result',{})
        before=before if isinstance(before,dict) else {}
        selector = '.b-translator__item[data-translator_id="' + ident + '"], .b-translator__item[data-id="' + ident + '"]'
        click = self._payload(self._run_browser("click", selector=selector, **({"tab_id":tab} if tab is not None else {})))
        if not click.get("success", True):
            return {"status":"error","provider":"hdrezka","voice_id":ident,"label":voice["label"],"tab_id":tab,"message":"Could not select this voice"}
        self._run_browser("wait_for_dom_stable", timeout=10, **({"tab_id":tab} if tab is not None else {}))
        js = 'const wanted='+json.dumps(ident)+';const previous='+json.dumps(before.get('src',''))+';const oldEpisodeSrc='+json.dumps('' if original_episode_selected else original_episode_src)+';const already='+json.dumps(before.get('active')==ident)+';const wantedSeason='+json.dumps(season)+';const wantedEpisode='+json.dumps(episode)+';for(let i=0;i<60;i++){const el=document.querySelector(".b-translator__item.active");const active=el&&(el.getAttribute("data-translator_id")||el.getAttribute("data-id"));const v=document.querySelector("video");const src=v&&(v.currentSrc||v.src);const se=document.querySelector(".b-simple_season__item.active");const ep=document.querySelector(".b-simple_episode__item.active");const season=se&&(se.getAttribute("data-season_id")||se.getAttribute("data-tab_id"));const episode=ep&&(ep.getAttribute("data-episode_id")||ep.getAttribute("data-id"));const episodeOk=wantedSeason===null||(Number(season)===Number(wantedSeason)&&Number(episode)===Number(wantedEpisode));if(episodeOk&&active===wanted&&src&&(!previous||already||src!==previous)&&(!oldEpisodeSrc||src!==oldEpisodeSrc)){v.pause();return {value:src,selected:active};}await new Promise(r=>setTimeout(r,250));}return {pending:true};'
        media = self._payload(self._run_browser("execute_js", script=js, **({"tab_id":tab} if tab is not None else {})))
        media_url = media.get("result", media.get("text", ""))
        if isinstance(media_url, dict): media_url=media_url.get("value", "")
        try:
            p=urllib.parse.urlsplit(str(media_url)); host=p.hostname or ""
            safe_media=p.scheme in ("https","http") and not p.username and not p.password and not _private_host(host) and p.port in (None,80,443)
        except ValueError: safe_media=False
        if not safe_media:
            return {"status":"needs_verification","provider":"hdrezka","voice_id":ident,"label":voice["label"],"tab_id":tab,"message":"Player source is not yet available; retry after playback setup"}
        return {"status":"ready","provider":"hdrezka","voice_id":ident,"label":voice["label"],"url":str(media_url),"tab_id":tab}
