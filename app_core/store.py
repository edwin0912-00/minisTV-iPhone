"""Private, durable local state for minisTV sessions."""
from __future__ import annotations

import json
import math
import os
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

MAX_JSON_BYTES = 1_000_000
MAX_EVENTS = 500
MAX_LIST = 200
STATES = {"idle", "metadata", "acquiring", "aligning", "buffering", "playing", "paused", "completed", "stopped", "error", "needs_verification", "needs_space"}


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _json(value):
    try:
        text = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        if len(text.encode("utf-8")) > MAX_JSON_BYTES:
            raise ValueError("JSON payload exceeds 1MB")
        return text
    except (TypeError, ValueError, OverflowError) as exc:
        if isinstance(exc, ValueError) and str(exc) == "JSON payload exceeds 1MB":
            raise
        raise ValueError(f"invalid JSON payload: {exc}") from exc


def _loads(value):
    return json.loads(value)


def _object(value, name):
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a dict")
    _json(value)
    return value


def _id(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 200 or "\x00" in value:
        raise ValueError("invalid session id")
    return value


def _number(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} must be finite and nonnegative")
    return float(value)


class Store:
    """SQLite WAL store. One serialized connection is safe across threads."""
    def __init__(self, path=None):
        if path is None:
            root = Path(__file__).resolve().parents[1]
            state_dir = Path(os.environ.get("MINIS_TV_STATE_DIR", root / ".local"))
            state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            try: os.chmod(state_dir, 0o700)
            except OSError: pass
            path = state_dir / "minis-tv.sqlite3"
        else:
            path = Path(path).expanduser()
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = str(path)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self.path, timeout=30, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA foreign_keys=ON")
            self._db.execute("PRAGMA busy_timeout=30000")
            self._db.executescript("""
                CREATE TABLE IF NOT EXISTS sessions (
                  id TEXT PRIMARY KEY, film TEXT NOT NULL, release TEXT NOT NULL,
                  mode TEXT NOT NULL CHECK(mode IN ('bounded','keep')), audio TEXT,
                  state TEXT NOT NULL, position REAL NOT NULL DEFAULT 0, duration REAL,
                  progress TEXT NOT NULL DEFAULT '{}', buffer TEXT NOT NULL DEFAULT '{}',
                  alignment TEXT NOT NULL DEFAULT '{}', error TEXT,
                  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS sessions_updated ON sessions(updated_at DESC);
                CREATE TABLE IF NOT EXISTS voices (film_key TEXT PRIMARY KEY, voices TEXT NOT NULL, updated_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE, kind TEXT NOT NULL, data TEXT NOT NULL, created_at TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS events_session_seq ON events(session_id, seq DESC);
                CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS identities (canonical_id TEXT PRIMARY KEY, title TEXT NOT NULL, original TEXT, year INTEGER, poster TEXT, series INTEGER NOT NULL DEFAULT 0, data TEXT NOT NULL DEFAULT '{}', updated_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS identity_links (ext_key TEXT PRIMARY KEY, canonical_id TEXT NOT NULL REFERENCES identities(canonical_id) ON DELETE CASCADE);
                CREATE TABLE IF NOT EXISTS audio_nudges (nudge_key TEXT PRIMARY KEY, offset_sec REAL NOT NULL DEFAULT 0, ratio REAL NOT NULL DEFAULT 1.0, verified INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL);
            """)
            version = self._db.execute("PRAGMA user_version").fetchone()[0]
            if version > 2: raise RuntimeError(f"unsupported database schema version {version}")
            self._db.execute("PRAGMA user_version=2")
        try: os.chmod(self.path, 0o600)
        except OSError: pass

    def close(self):
        with self._lock: self._db.close()

    def _transaction(self):
        return self._db.execute("BEGIN IMMEDIATE")

    @staticmethod
    def _row(row):
        if row is None: return None
        result = dict(row)
        for key in ("film", "release", "audio", "progress", "buffer", "alignment"):
            value = result.pop(key)
            result[key] = None if value is None else _loads(value)
        return result

    def create_session(self, film, release, mode, audio=None):
        _object(film, "film"); _object(release, "release")
        if audio is not None: _object(audio, "audio")
        if mode not in ("bounded", "keep"): raise ValueError("mode must be 'bounded' or 'keep'")
        sid, now = str(uuid.uuid4()), _now()
        with self._lock:
            self._transaction()
            try:
                self._db.execute("INSERT INTO sessions(id,film,release,mode,audio,state,created_at,updated_at) VALUES(?,?,?,?,?,'idle',?,?)", (sid,_json(film),_json(release),mode,None if audio is None else _json(audio),now,now))
                self._db.commit()
            except Exception: self._db.rollback(); raise
            return self.get_session(sid)

    def get_session(self, session_id):
        sid = _id(session_id)
        with self._lock: return self._row(self._db.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone())

    def list_sessions(self, limit=50):
        if isinstance(limit,bool) or not isinstance(limit,int) or limit < 0: raise ValueError("limit must be a nonnegative integer")
        limit = min(limit, MAX_LIST)
        with self._lock: return [self._row(r) for r in self._db.execute("SELECT * FROM sessions ORDER BY updated_at DESC, rowid DESC LIMIT ?", (limit,))]

    def update_session(self, session_id, **changes):
        sid = _id(session_id)
        allowed = {"film","release","mode","audio","state","position","duration","progress","buffer","alignment","error"}
        unknown = changes.keys() - allowed
        if unknown: raise ValueError(f"unknown session field(s): {', '.join(sorted(unknown))}")
        if not changes:
            result=self.get_session(sid)
            if result is None: raise KeyError(f"session not found: {sid}")
            return result
        if "mode" in changes and changes["mode"] not in ("bounded","keep"): raise ValueError("mode must be 'bounded' or 'keep'")
        if "state" in changes and changes["state"] not in STATES: raise ValueError("invalid session state")
        for k in ("film","release","audio","progress","buffer","alignment"):
            if k in changes and changes[k] is not None: _object(changes[k], k)
        for k in ("position","duration"):
            if k in changes and changes[k] is not None: changes[k]=_number(changes[k],k)
        if "error" in changes and changes["error"] is not None and not isinstance(changes["error"],str): raise ValueError("error must be text or None")
        with self._lock:
            self._transaction()
            try:
                if self._db.execute("SELECT 1 FROM sessions WHERE id=?",(sid,)).fetchone() is None: raise KeyError(f"session not found: {sid}")
                cols=[]; vals=[]
                for k,v in changes.items():
                    cols.append(f"{k}=?"); vals.append(None if v is None else _json(v) if k in ("film","release","audio","progress","buffer","alignment") else v)
                cols.append("updated_at=?"); vals.extend((_now(),sid))
                self._db.execute(f"UPDATE sessions SET {','.join(cols)} WHERE id=?",vals); self._db.commit()
            except Exception: self._db.rollback(); raise
            return self.get_session(sid)

    def update_progress(self, session_id, position, duration=None, **metrics):
        pos=_number(position,"position")
        changes={"position":pos}
        if duration is not None: changes["duration"]=_number(duration,"duration")
        for key in ("progress","buffer","alignment"):
            if key in metrics: changes[key]=metrics.pop(key)
        # Other named telemetry is retained under progress, without losing prior keys.
        if metrics:
            previous=self.get_session(session_id)
            if previous is None: raise KeyError(f"session not found: {_id(session_id)}")
            progress=dict(previous["progress"]); progress.update(metrics); changes["progress"]=progress
        return self.update_session(session_id, **changes)

    def save_voices(self, film_key, voices):
        if not isinstance(film_key,str) or not film_key or len(film_key)>500: raise ValueError("invalid film_key")
        if not isinstance(voices,list): raise ValueError("voices must be a list")
        for voice in voices: _object(voice,"voice")
        encoded=_json(voices)
        with self._lock: self._db.execute("INSERT INTO voices VALUES(?,?,?) ON CONFLICT(film_key) DO UPDATE SET voices=excluded.voices, updated_at=excluded.updated_at",(film_key,encoded,_now()))

    def get_voices(self, film_key):
        with self._lock:
            row=self._db.execute("SELECT voices FROM voices WHERE film_key=?",(film_key,)).fetchone()
            return [] if row is None else _loads(row[0])

    def add_event(self, session_id, kind, data=None):
        sid=_id(session_id)
        if not isinstance(kind,str) or not kind or len(kind)>200: raise ValueError("invalid event kind")
        if data is None: data={}
        _object(data,"event data")
        with self._lock:
            self._transaction()
            try:
                cur=self._db.execute("INSERT INTO events(session_id,kind,data,created_at) VALUES(?,?,?,?)",(sid,kind,_json(data),_now()))
                self._db.execute("DELETE FROM events WHERE session_id=? AND seq NOT IN (SELECT seq FROM events WHERE session_id=? ORDER BY seq DESC LIMIT ?)",(sid,sid,MAX_EVENTS))
                self._db.commit(); return cur.lastrowid
            except sqlite3.IntegrityError as exc: self._db.rollback(); raise KeyError(f"session not found: {sid}") from exc
            except Exception: self._db.rollback(); raise

    def get_events(self, session_id, limit=100):
        sid=_id(session_id)
        if isinstance(limit,bool) or not isinstance(limit,int) or limit<0: raise ValueError("limit must be a nonnegative integer")
        with self._lock:
            rows=self._db.execute("SELECT kind,data,created_at FROM events WHERE session_id=? ORDER BY seq DESC LIMIT ?",(sid,min(limit,MAX_EVENTS))).fetchall()
            return [{"kind":r[0],"data":_loads(r[1]),"created_at":r[2]} for r in reversed(rows)]

    def get_setting(self,key,default=None):
        if not isinstance(key,str) or not key: raise ValueError("invalid setting key")
        with self._lock:
            row=self._db.execute("SELECT value FROM settings WHERE key=?",(key,)).fetchone()
            return default if row is None else _loads(row[0])

    def set_setting(self,key,value):
        if not isinstance(key,str) or not key: raise ValueError("invalid setting key")
        encoded=_json(value)
        with self._lock: self._db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(key,encoded))


    # ---- v2: one film identity across catalogue ids, torrents, local files and alt providers ----
    def upsert_identity(self, canonical_id, *, title, original="", year=None, poster="", series=False, data=None, keys=()):
        cid=_id(canonical_id)
        if not isinstance(title,str) or not title.strip(): raise ValueError("identity title required")
        payload=_json(_object(data or {},"data"))
        if year is not None and (isinstance(year,bool) or not isinstance(year,int)): year=None
        with self._lock:
            self._transaction()
            try:
                self._db.execute("INSERT INTO identities VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(canonical_id) DO UPDATE SET title=excluded.title, original=COALESCE(NULLIF(excluded.original,''),identities.original), year=COALESCE(excluded.year,identities.year), poster=COALESCE(NULLIF(excluded.poster,''),identities.poster), series=MAX(identities.series,excluded.series), data=excluded.data, updated_at=excluded.updated_at",
                                 (cid,title.strip()[:300],original or "",year,poster or "",1 if series else 0,payload,_now()))
                for k in {cid,*keys}:
                    if isinstance(k,str) and k and len(k)<=500:
                        self._db.execute("INSERT INTO identity_links VALUES(?,?) ON CONFLICT(ext_key) DO UPDATE SET canonical_id=excluded.canonical_id",(k,cid))
                self._db.commit()
            except Exception: self._db.rollback(); raise
        return self.get_identity(cid)

    def _identity_row(self,row):
        if row is None: return None
        d=dict(row); d["data"]=_loads(d["data"]); d["series"]=bool(d["series"]); return d

    def get_identity(self, canonical_id):
        with self._lock: return self._identity_row(self._db.execute("SELECT * FROM identities WHERE canonical_id=?",(canonical_id,)).fetchone())

    def resolve_identity(self, keys):
        keys=[k for k in keys if isinstance(k,str) and k]
        if not keys: return None
        with self._lock:
            row=self._db.execute(f"SELECT canonical_id FROM identity_links WHERE ext_key IN ({','.join('?'*len(keys))}) LIMIT 1",keys).fetchone()
        return self.get_identity(row[0]) if row else None

    def identity_keys(self, canonical_id):
        with self._lock: return [r[0] for r in self._db.execute("SELECT ext_key FROM identity_links WHERE canonical_id=?",(canonical_id,))]

    def list_identities(self, limit=100):
        with self._lock: return [self._identity_row(r) for r in self._db.execute("SELECT * FROM identities ORDER BY updated_at DESC LIMIT ?",(min(max(0,int(limit)),MAX_LIST),))]

    def set_audio_nudge(self, nudge_key, offset_sec, ratio=1.0, verified=False):
        if not isinstance(nudge_key,str) or not nudge_key or len(nudge_key)>500: raise ValueError("invalid nudge key")
        for v in (offset_sec,ratio):
            if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v): raise ValueError("nudge must be finite")
        if not 0.5<=ratio<=2.0 or abs(offset_sec)>3600: raise ValueError("nudge out of range")
        with self._lock: self._db.execute("INSERT INTO audio_nudges VALUES(?,?,?,?,?) ON CONFLICT(nudge_key) DO UPDATE SET offset_sec=excluded.offset_sec, ratio=excluded.ratio, verified=excluded.verified, updated_at=excluded.updated_at",(nudge_key,float(offset_sec),float(ratio),1 if verified else 0,_now()))
        return self.get_audio_nudge(nudge_key)

    def get_audio_nudge(self, nudge_key):
        with self._lock: row=self._db.execute("SELECT offset_sec,ratio,verified FROM audio_nudges WHERE nudge_key=?",(nudge_key,)).fetchone()
        return None if row is None else {"offset":row[0],"ratio":row[1],"verified":bool(row[2])}
