"""Alternative HLS servers with Ukrainian voices: Collaps (by IMDb id) and ashdi (Playerjs pages).

Collaps: one HLS master, video-only qualities + one audio playlist per voice; its CDN answers 410 to ffmpeg's own
User-Agent, so every stream carries the desktop Safari UA it was proven with. Picture and voice start together only
when both inputs start at the picture segment boundary: `land_keyframe`.
ashdi: voice muxed into the HLS, no token/cookie/Referer needed.
"""
from __future__ import annotations

import json
import math
import re
import urllib.parse

from .base import SAFARI_UA, Blocked, HostPacer, fetch

COLLAPS_HOSTS = ("api.nextembed.ws", "api.ortified.ws", "api.atomics.ws")
ASHDI_RX = re.compile(r"^https?://(?:[\w-]+\.)?ashdi\.vip/(?:vod|serial)/\d+")


def balanced(text, start):
    op = text[start]; cl = "}" if op == "{" else "]"; depth = 0; instr = False; i = start
    while i < len(text):
        c = text[i]
        if instr:
            if c == "\\": i += 1
            elif c == '"': instr = False
        elif c == '"': instr = True
        elif c == op: depth += 1
        elif c == cl:
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
        i += 1
    return None


def _json_after(text, key):
    m = re.search(r"\b" + key + r":\s*(?=[\[{])", text)
    if not m:
        return None
    try:
        return json.loads(balanced(text, m.end()) or "null")
    except ValueError:
        return None


def _label(w, h):
    x = w * 9 / 16 if w else h
    return str(min((240, 360, 480, 720, 1080, 1440, 2160), key=lambda q: abs(q - x)))


def parse_master(text, url):
    audio, variants, lines = {}, [], text.splitlines()
    attrs = lambda ln: {k: v.strip('"') for k, v in re.findall(r'([A-Z\-]+)=("[^"]*"|[^,]*)', ln)}
    for i, ln in enumerate(lines):
        if ln.startswith("#EXT-X-MEDIA") and "TYPE=AUDIO" in ln:
            d = attrs(ln)
            if "failover" not in d.get("GROUP-ID", ""):
                audio[d.get("NAME", "")] = (d.get("LANGUAGE", ""), urllib.parse.urljoin(url, d.get("URI", "")))
        elif ln.startswith("#EXT-X-STREAM-INF"):
            d = attrs(ln)
            if "failover" in d.get("AUDIO", ""):
                continue
            j = i + 1
            while j < len(lines) and (not lines[j] or lines[j].startswith("#")):
                j += 1
            w, h = (d.get("RESOLUTION", "0x0").split("x") + ["0"])[:2]
            variants.append({"bw": int(d.get("BANDWIDTH", 0) or 0), "w": int(w or 0), "h": int(h or 0), "codecs": d.get("CODECS", ""),
                             "url": urllib.parse.urljoin(url, lines[j]) if j < len(lines) else ""})
    q = {}
    for v in sorted(variants, key=lambda x: -x["bw"]):
        q.setdefault(_label(v["w"], v["h"]), v["url"])
    return audio, q


def _lang(name, lang=""):
    s = f"{name} {lang}".lower()
    return "uk" if re.search(r"укр|ukr|\bua\b|україн", s) else "ru" if re.search(r"рус|\brus\b|\bru\b", s) else "en" if re.search(r"eng|\ben\b|orig|оригін", s) else lang


class AltSourceProvider:
    def __init__(self, pacer=None, http=None):
        self.pacer = pacer or HostPacer()
        self.http = http  # (url, kind, headers) -> (status, text); tests inject this

    def _get(self, url, kind="page", headers=None):
        if self.http:
            return self.http(url, kind, headers or {})
        return fetch(url, self.pacer, kind, headers=headers)

    def collaps(self, imdb, season=None, episode=None):
        m = re.search(r"tt\d{6,10}", str(imdb or ""))
        if not m:
            return {"voices": [], "state": "ok", "why": "no IMDb id"}
        last = "unreachable"
        for host in COLLAPS_HOSTS:
            embed = f"https://{host}/embed/imdb/{m.group(0)}"
            try:
                st, emb = self._get(embed)
            except Blocked as e:
                last = str(e); continue
            except Exception as e:
                last = type(e).__name__; continue
            if st == 404:
                return {"voices": [], "state": "ok", "why": "Collaps has no such title"}
            if st != 200 or re.search(r"\bblocked:\s*true", emb):
                last = f"embed status {st}"; continue
            hls = re.search(r'\bhls:\s*"([^"]+)"', emb)
            master, names, subs = (hls.group(1) if hls else ""), (_json_after(emb, "audio") or {}).get("names", []), _json_after(emb, "cc") or []
            if season is not None:
                one = next((e for se in _json_after(emb, "seasons") or [] if int(se.get("season") or 0) == int(season)
                            for e in se.get("episodes", []) if str(e.get("episode")) == str(episode)), None)
                if not one or not one.get("hls"):
                    return {"voices": [], "state": "ok", "why": f"no S{season}E{episode}"}
                master, names, subs = one["hls"], (one.get("audio") or {}).get("names", []), one.get("cc") or []
            if not master:
                return {"voices": [], "state": "ok", "why": "no stream"}
            st, text = self._get(master, "media", {"Referer": embed})
            if st != 200 or "#EXTM3U" not in text:
                last = f"master status {st}"; continue
            audio, quals = parse_master(text, master)
            voices = []
            for hls_name, (lang, uri) in audio.items():
                idx = re.search(r"(\d+)$", hls_name)
                i = int(idx.group(1)) if idx else None
                name = names[i] if i is not None and i < len(names) else hls_name
                voices.append({"id": f"collaps:{len(voices)}", "name": name, "lang": _lang(name, lang), "provider": "collaps",
                               "video": quals, "audio": uri, "user_agent": SAFARI_UA, "referer": embed, "muxed": False})
            sub = [{"name": s.get("name", ""), "lang": _lang(s.get("name", "")), "url": s.get("url")} for s in subs if isinstance(s, dict) and s.get("url")]
            return {"voices": voices, "subtitles": sub, "state": "ok", "why": host}
        return {"voices": [], "state": "check" if "verification" in last else "silent", "why": last}

    def ashdi(self, player_url, season=None, episode=None):
        if not ASHDI_RX.search(str(player_url or "")):
            return {"voices": [], "state": "ok", "why": "not an ashdi player"}
        url = player_url if ("multivoice" in player_url or "/serial/" in player_url) else player_url + ("&" if "?" in player_url else "?") + "multivoice"
        try:
            st, page = self._get(url)
        except Blocked as e:
            return {"voices": [], "state": "check", "why": str(e)}
        if st != 200:
            return {"voices": [], "state": "refused", "why": f"status {st}"}
        m = re.search(r"\bfile\s*:\s*'(\[.*?\])'\s*,\s*\w+\s*:", page, re.S)
        entries = []
        if m:
            try:
                entries = json.loads(m.group(1).replace("\\'", "'"))
            except ValueError:
                entries = []
        else:
            m = re.search(r"""\bfile\s*:\s*["'](https?://[^"']+\.m3u8[^"']*)["']""", page)
            entries = [{"title": "Українська", "file": m.group(1)}] if m else []
        if season is not None:
            num = lambda t: int(re.search(r"\d+", t or "0").group(0)) if re.search(r"\d+", t or "") else None
            entries = [{"title": v.get("title"), "file": e["file"], "subtitle": e.get("subtitle")}
                       for v in entries for s in v.get("folder") or [] if num(s.get("title")) == int(season)
                       for e in s.get("folder") or [] if num(e.get("title")) == int(episode) and e.get("file")]
        voices, subs = [], []
        for e in entries:
            if not e.get("file") or "folder" in e:
                continue
            name = (e.get("title") or "ashdi").strip()
            orig = bool(re.match(r"^\s*субтитри\s*$", name, re.I))
            st2, master = self._get(e["file"], "media", {"Referer": url})
            if st2 != 200 or "#EXTM3U" not in master:
                continue
            _, quals = parse_master(master, e["file"])
            voices.append({"id": f"ashdi:{len(voices)}", "name": "Оригінал + субтитри" if orig else name, "lang": "en" if orig else "uk",
                           "provider": "ashdi", "video": quals or {"auto": e["file"]}, "audio": None, "user_agent": SAFARI_UA, "referer": url, "muxed": True})
            sm = re.match(r"\[([^\]]*)\](\S+)", e.get("subtitle") or "")
            if sm:
                subs.append({"name": sm.group(1), "lang": "uk", "url": sm.group(2)})
        return {"voices": voices, "subtitles": subs, "state": "ok", "why": f"{len(voices)} voices"}

    def find_streams(self, title="", year="", imdb="", season=None, episode=None, ashdi_url="", lang="uk"):
        providers, voices, subs = {}, [], []
        for name, fn in (("collaps", lambda: self.collaps(imdb, season, episode)), ("ashdi", lambda: self.ashdi(ashdi_url, season, episode) if ashdi_url else {"voices": [], "state": "ok", "why": "no ashdi page"})):
            try:
                r = fn()
            except Exception as e:
                r = {"voices": [], "state": "silent", "why": type(e).__name__}
            providers[name] = {"state": r.get("state"), "why": r.get("why"), "n": len(r.get("voices", []))}
            voices += r.get("voices", []); subs += r.get("subtitles", [])
        voices = [v for v in voices if v["lang"] != "ru"] or voices
        voices.sort(key=lambda v: (v["lang"] != lang, v["provider"] != "ashdi"))
        return {"voices": voices, "subtitles": subs, "providers": providers}

    def land_keyframe(self, playlist, seconds, headers=None):
        """Whole second to pass as -ss to BOTH inputs so Collaps picture and voice start together."""
        text = playlist
        if str(playlist).startswith("http"):
            st, text = self._get(playlist, "media", headers or {})
            if st != 200:
                return {"error": f"playlist status {st}"}
        t = 0.0
        for d in (float(x) for x in re.findall(r"#EXTINF:([\d.]+)", text or "")):
            if t + d > seconds:
                break
            t += d
        return {"start": float(math.ceil(t)), "segment_start": round(t, 2)}

    def imdb_lookup(self, title, year=None, series=False):
        """ASCII title (+year) -> IMDb id via IMDb's public suggestion JSON (what its own search box uses). None when unsure."""
        q = re.sub(r"[^a-z0-9]+", "_", str(title or "").lower()).strip("_")
        if not q:
            return None
        try:
            st, text = self._get(f"https://v2.sg.media-imdb.com/suggestion/{q[0]}/{q}.json", "page", {"Accept": "application/json"})
            rows = json.loads(text).get("d", []) if st == 200 else []
        except Exception:
            return None
        kinds = ("tvSeries", "tvMiniSeries") if series else ("movie", "tvMovie")
        y = int(year) if str(year or "").isdigit() else None
        films = [r for r in rows if str(r.get("id", "")).startswith("tt") and r.get("qid") in kinds and (not y or r.get("y") == y)]
        norm = lambda s: re.sub(r"[\W_]+", "", str(s or "").lower())
        best = [r for r in films if norm(r.get("l")) == norm(title)] or films
        return best[0]["id"] if best else None

    def has_availability(self, imdb):
        r = self.collaps(imdb)
        return {"collaps": bool(r["voices"]) if r["state"] == "ok" else None, "providers": {"collaps": {k: r.get(k) for k in ("state", "why")}}}
