"""Open catalogue metadata: TVmaze (free, no key) always; TMDB when the user supplies their own key."""
from __future__ import annotations

import json
import re
import urllib.parse

from .base import HostPacer, fetch

TVMAZE = "https://api.tvmaze.com"
TMDB = "https://api.themoviedb.org/3"
TMDB_IMG = "https://image.tmdb.org/t/p/w342"


def _strip(html_text):
    return re.sub(r"<[^>]+>", "", html_text or "").strip()


class MetadataProvider:
    def __init__(self, pacer=None, tmdb_key="", http=None, lang="uk-UA"):
        self.pacer = pacer or HostPacer(page_gap=1.0)  # JSON APIs with published rate limits, not scraped sites
        self.tmdb_key = (tmdb_key or "").strip()
        self.http = http
        self.lang = lang

    def _json(self, url):
        st, text = self.http(url) if self.http else fetch(url, self.pacer, "page", headers={"Accept": "application/json"})
        if st != 200:
            return None
        try:
            return json.loads(text)
        except ValueError:
            return None

    @staticmethod
    def _maze_card(s):
        s = s.get("show", s)
        ext = s.get("externals") or {}
        return {"id": f"tvmaze:{s.get('id')}", "tvmaze_id": s.get("id"), "imdb": ext.get("imdb") or "", "title": s.get("name") or "",
                "original": s.get("name") or "", "year": int((s.get("premiered") or "0")[:4] or 0), "poster": (s.get("image") or {}).get("medium") or "",
                "series": True, "rating": (s.get("rating") or {}).get("average"), "genres": s.get("genres") or [], "overview": _strip(s.get("summary")), "badges": []}

    def _tmdb_card(self, x, kind):
        date = x.get("release_date") or x.get("first_air_date") or ""
        return {"id": f"tmdb:{kind}:{x.get('id')}", "tmdb_id": x.get("id"), "imdb": "", "title": x.get("title") or x.get("name") or "",
                "original": x.get("original_title") or x.get("original_name") or "", "year": int(date[:4] or 0) if date[:4].isdigit() else 0,
                "poster": TMDB_IMG + x["poster_path"] if x.get("poster_path") else "", "series": kind == "tv", "rating": x.get("vote_average"),
                "genres": [], "overview": x.get("overview") or "", "badges": []}

    def _tmdb(self, path, **params):
        q = urllib.parse.urlencode({"api_key": self.tmdb_key, "language": self.lang, **params})
        return self._json(f"{TMDB}{path}?{q}")

    def discover(self, kind="trending", page=1, query="", genre="", year=""):
        page = max(1, int(page or 1))
        if self.tmdb_key:
            if query:
                d = self._tmdb("/search/multi", query=query, page=page) or {}
                return [self._tmdb_card(x, x.get("media_type")) for x in d.get("results", []) if x.get("media_type") in ("movie", "tv")]
            path = {"trending": "/trending/all/week", "movies": "/movie/popular", "series": "/tv/popular", "top": "/movie/top_rated", "new": "/movie/now_playing"}.get(kind, "/trending/all/week")
            extra = {"primary_release_year": year} if year and kind in ("movies", "top") else {}
            d = self._tmdb(path, page=page, **extra) or {}
            return [self._tmdb_card(x, x.get("media_type") or ("tv" if kind == "series" else "movie")) for x in d.get("results", []) if (x.get("media_type") or "movie") in ("movie", "tv")]
        if query:
            d = self._json(f"{TVMAZE}/search/shows?q={urllib.parse.quote(query)}") or []
            return [self._maze_card(x) for x in d]
        d = self._json(f"{TVMAZE}/shows?page={page - 1}") or []
        cards = [self._maze_card(x) for x in d]
        if genre:
            cards = [c for c in cards if genre.lower() in [g.lower() for g in c["genres"]]]
        cards.sort(key=lambda c: -(c["rating"] or 0))
        return cards[:60]

    def title_info(self, query="", imdb="", tvmaze_id=""):
        if tvmaze_id or imdb:
            d = self._json(f"{TVMAZE}/shows/{int(tvmaze_id)}?embed=episodes") if tvmaze_id else self._json(f"{TVMAZE}/lookup/shows?imdb={imdb}")
            if d and not tvmaze_id and d.get("id"):
                d = self._json(f"{TVMAZE}/shows/{d['id']}?embed=episodes") or d
            if d:
                card = self._maze_card(d)
                seasons = {}
                for e in (d.get("_embedded") or {}).get("episodes", []):
                    if e.get("season") and e.get("number"):
                        seasons.setdefault(e["season"], []).append(e["number"])
                card["seasons"] = [{"n": n, "episodes": sorted(v)} for n, v in sorted(seasons.items())]
                return card
        if self.tmdb_key and (query or imdb):
            if imdb:
                d = self._tmdb(f"/find/{imdb}", external_source="imdb_id") or {}
                hit = (d.get("movie_results") or []) + (d.get("tv_results") or [])
                if hit:
                    c = self._tmdb_card(hit[0], "tv" if d.get("tv_results") else "movie"); c["imdb"] = imdb; return c
            res = self.discover(query=query)
            return res[0] if res else None
        if query:
            d = self._json(f"{TVMAZE}/singlesearch/shows?q={urllib.parse.quote(query)}")
            return self._maze_card(d) if d else None
        return None
