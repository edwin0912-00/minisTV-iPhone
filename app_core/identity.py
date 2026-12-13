"""One film = one identity, whatever it was opened from (catalogue page, IMDb, torrent hash, local file, alt provider).

History, Continue, bookmarks and per-episode memory hang off the canonical id, so a torrent opened from
TinySearch and the same film opened from the catalogue share progress, and nothing needs a catalogue URL.
"""
from __future__ import annotations

import re
import unicodedata
import urllib.parse


def norm_title(s):
    s = unicodedata.normalize("NFKD", str(s or "")).lower().replace("ё", "е")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^0-9a-zа-яіїєґ]+", "", s)


def keys_for(item):
    """All external keys this item is known by. Stable order: strongest first."""
    item = item or {}
    keys = []
    imdb = str(item.get("imdb") or "")
    m = re.search(r"tt\d{5,10}", imdb)
    if m:
        keys.append("imdb:" + m.group(0))
    url = str(item.get("url") or item.get("rz") or "")
    if url:
        path = urllib.parse.urlsplit(url).path
        rid = re.search(r"/(\d+)(?:-[^/]*)?(?:\.html)?/?$", path)
        if rid and re.search(r"/(films|series|cartoons|animation|anime)/", path):
            keys.append("rz:" + rid.group(1))
    for prov in ("ashdi", "collaps", "tvmaze", "tmdb"):
        if item.get(prov + "_id"):
            keys.append(f"alt:{prov}:{item[prov + '_id']}")
    magnet = str(item.get("magnet") or "")
    h = re.search(r"btih:([0-9a-zA-Z]{32,40})", magnet) or re.fullmatch(r"([0-9a-fA-F]{40})", str(item.get("hash") or ""))
    if h:
        keys.append("tor:" + h.group(1).upper())
    if item.get("path"):
        keys.append("file:" + str(item["path"]).replace("\\", "/").split("/")[-1].lower())
    title = item.get("original") or item.get("orig") or item.get("title")
    year = re.search(r"(?:19|20)\d{2}", str(item.get("year") or ""))
    if title and norm_title(title):
        keys.append(f"nm:{norm_title(title)}|{year.group(0) if year else ''}")
    return list(dict.fromkeys(keys))


class IdentityResolver:
    def __init__(self, store):
        self.store = store

    def resolve(self, item, create=True):
        keys = keys_for(item)
        if not keys:
            return None
        found = self.store.resolve_identity(keys)
        if found:
            if create:
                self.store.upsert_identity(found["canonical_id"], title=item.get("title") or found["title"], original=item.get("original") or "",
                                           year=_year(item) or found["year"], poster=item.get("poster") or "", series=bool(item.get("series")) or found["series"],
                                           data={**found["data"], **_extra(item)}, keys=keys)
                return self.store.get_identity(found["canonical_id"])
            return found
        if not create or not item.get("title"):
            return None
        return self.store.upsert_identity(keys[0], title=item["title"], original=item.get("original") or "", year=_year(item),
                                          poster=item.get("poster") or "", series=bool(item.get("series")), data=_extra(item), keys=keys)

    def canonical(self, item):
        x = self.resolve(item, create=True)
        return x["canonical_id"] if x else None


def _year(item):
    m = re.search(r"(?:19|20)\d{2}", str(item.get("year") or ""))
    return int(m.group(0)) if m else None


def _extra(item):
    return {k: item[k] for k in ("url", "imdb", "rz") if item.get(k) and isinstance(item[k], str)}
