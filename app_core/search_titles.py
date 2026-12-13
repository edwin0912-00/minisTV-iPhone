"""Offline title normalization, typo correction, and private alias catalog."""
from __future__ import annotations
import difflib, re, unicodedata

SEEDS = [
    ("Everybody Hates Chris", ["Everybody Hates Chris", "Всі ненавидять Кріса", "Усі ненавидять Кріса", "Все ненавидят Криса"]),
    ("CatDog", ["CatDog", "Cat Dog", "Кіт Пес", "КітПес", "Котопес"]),
    ("Goodfellas", ["Goodfellas", "Славні хлопці", "Славные парни"]),
]
MAX_ENTRIES = 1000
MAX_ALIASES = 2000

_TRANSLIT = str.maketrans({"а":"a","б":"b","в":"v","г":"h","ґ":"g","д":"d","е":"e","є":"ye","ж":"zh","з":"z","и":"y","і":"i","ї":"yi","й":"i","к":"k","л":"l","м":"m","н":"n","о":"o","п":"p","р":"r","с":"s","т":"t","у":"u","ф":"f","х":"kh","ц":"ts","ч":"ch","ш":"sh","щ":"shch","ь":"","ю":"yu","я":"ya","ы":"y","э":"e","ё":"yo","ъ":""})

def normalize(value):
    value = unicodedata.normalize("NFKC", str(value or "")).casefold().translate(_TRANSLIT)
    value = value.replace("’", "'").replace("ʼ", "'").replace("`", "'")
    return re.sub(r"[^a-z0-9]+", " ", value).strip()

def seed_catalog():
    return {canonical: list(dict.fromkeys(aliases)) for canonical, aliases in SEEDS}

def _alias_map(catalog):
    result = {}
    for canonical, aliases in catalog.items():
        for alias in [canonical, *(aliases if isinstance(aliases, list) else [])]:
            n = normalize(alias)
            if n: result.setdefault(n, canonical)
    return result

def resolve_title(query, catalog, *, authoritative=False):
    """Return effective title and explicit correction/suggestion metadata."""
    q = str(query or "").strip()
    base = {"original": q, "effective": q, "reason": None, "confidence": 1.0}
    if authoritative or not q:
        return {"correction": base, "suggestions": []}
    norm = normalize(q)
    aliases = _alias_map(catalog)
    if norm in aliases:
        canonical = aliases[norm]
        base.update(effective=canonical, reason="localized_title" if canonical.casefold()!=q.casefold() else None,
                    confidence=1.0)
        return {"correction": base, "suggestions": []}
    # Strong fuzzy match only. Require a clear winner; ambiguity is suggested, never applied.
    scores = {}
    for alias, canonical in aliases.items():
        score = difflib.SequenceMatcher(None, norm, alias).ratio()
        scores[canonical] = max(scores.get(canonical, 0), score)
    ranked = sorted(scores.items(), key=lambda x: (-x[1], x[0]))
    if not ranked: return {"correction": base, "suggestions": []}
    best, score = ranked[0]
    second = ranked[1][1] if len(ranked)>1 else 0.0
    suggestions = [{"title": title, "confidence": round(s, 3)} for title, s in ranked[:5] if s >= 0.55]
    if score >= 0.78 and score-second >= 0.12:
        base.update(effective=best, reason="high_confidence_typo", confidence=round(score, 3))
        return {"correction": base, "suggestions": []}
    return {"correction": base, "suggestions": suggestions}

def learn_catalog(catalog, query, items):
    """Learn aliases from successful local results, with strict storage bounds."""
    for row in items if isinstance(items, list) else []:
        if not isinstance(row, dict): continue
        names = [str(row.get(k) or "").strip()[:180] for k in ("original", "name", "title")]
        names = list(dict.fromkeys(n for n in names if n))
        if not names: continue
        canonical = next((str(row.get(k)).strip()[:180] for k in ("original", "name", "title") if row.get(k)), names[0])
        aliases = catalog.setdefault(canonical, [])
        for alias in [*names, str(query or "").strip()[:180]]:
            if alias and alias.casefold()!=canonical.casefold() and alias not in aliases and len(aliases)<MAX_ALIASES:
                aliases.append(alias)
    while len(catalog)>MAX_ENTRIES: catalog.pop(next(iter(catalog)))
    return catalog
