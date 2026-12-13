"""Explicit MinisTV app roles and bounded compatibility forwarding.

Roles describe where this app provides media services. They do not change the
TV playback destination (`tv_mode`) and selecting a role never starts a TV or
media operation.
"""
from __future__ import annotations

import ipaddress
import json
import re
import threading
import urllib.error
import urllib.parse
import urllib.request


ROLES = ("connect_home", "standalone", "remote_only")
DEFAULT_ROLE = "standalone"
_ACTIVE_STATES = {"acquiring", "aligning", "buffering", "playing", "paused"}
_JSON_LIMIT = 2_000_000
_PROBE_LIMIT = 256_000
_IMAGE_LIMIT = 3_000_000
_TIMEOUT = 4
_PROBE_TIMEOUT = 2.5
_CORE_VERSION = re.compile(r"^0\.2\.(?:0|[1-9][0-9]*)$")
_SAFE_KINO_PATH = re.compile(r"^/api/kino/[A-Za-z0-9_./-]{1,160}$")
_REMOTE_POST_PATHS = {
    "/api/key", "/api/power", "/api/volume", "/api/open",
    "/api/page/open", "/api/page/screen", "/api/page/idle", "/api/type",
    "/api/picture", "/api/launch", "/api/source", "/api/shortcut",
    "/api/shortcut/delete", "/api/shortcut/rename", "/api/refresh",
    "/api/cast/pause", "/api/cast/stop", "/api/cast/audio", "/api/cast/seek",
    "/api/cast/cap", "/api/cast/file", "/api/cast/shift", "/api/airplay",
    "/api/sound", "/api/picfix", "/api/settings", "/api/screen",
    "/api/screen/preset", "/api/screen/latency", "/api/movie",
}
_LOCAL_API_PATHS = {
    "/api/system/capabilities", "/api/system/connection", "/api/settings",
    "/api/onboarding", "/api/screen", "/api/screen/cmd",
}


class RoleError(Exception):
    """A safe, user-facing configuration or compatibility error."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class AppRoles:
    """SQLite-backed role selection plus an explicit, allowlisted home proxy."""

    def __init__(self, store, sessions, transport=None):
        self.store = store
        self.sessions = sessions
        self._transport = transport or urllib.request.build_opener(_NoRedirect())
        self._lock = threading.RLock()
        self._last_status = None

    def _get(self, key, default=None):
        return self.store.get_setting(key, default)

    @property
    def role(self):
        value = self._get("app_role", DEFAULT_ROLE)
        return value if value in ROLES else DEFAULT_ROLE

    def _home_url(self):
        value = self._get("server_url", "")
        return value if isinstance(value, str) else ""

    def _connection_status(self):
        if self.role != "connect_home":
            return "local"
        if not self._home_url():
            return "unconfigured"
        return self._last_status or "unavailable"

    def snapshot(self):
        role = self.role
        remote_url = self._home_url() if role == "connect_home" else ""
        remote_name = self._get("server_name", "") if role == "connect_home" else ""
        tv_name = self._get("tv_name", "") or __import__("os").environ.get("MINIS_TV_NAME", "")
        tv_configured = bool(
            self._get("tv_ip", "") or self._get("tv_control_url", "")
            or __import__("os").environ.get("MINIS_TV_IP", "")
            or __import__("os").environ.get("MINIS_TV_CONTROL_URL", "")
        )
        enabled = role != "remote_only"
        reason = "" if enabled else "Media jobs are disabled in remote_only; direct TV control and local metadata remain available."
        return {
            "protocol": 1,
            "runtime": "ministv",
            "app_role": role,
            "role_configurable": True,
            "supported_roles": list(ROLES),
            "tv": {
                "name": str(tv_name or ""),
                "configured": tv_configured,
                "commands": ["key", "power", "volume", "cast/pause", "cast/seek", "cast/stop"],
            },
            "media": {"enabled": enabled, "reason": reason},
            "connection": {
                "url": remote_url,
                "name": str(remote_name or ""),
                "status": self._connection_status(),
            },
        }

    @staticmethod
    def _validate_url(value):
        if not isinstance(value, str) or not value or len(value) > 2048 or any(ord(c) < 32 for c in value):
            raise RoleError(400, "Enter a valid home server origin.")
        try:
            parsed = urllib.parse.urlsplit(value)
            port = parsed.port
        except ValueError:
            raise RoleError(400, "Enter a valid home server origin.") from None
        if (
            parsed.scheme.lower() not in ("http", "https")
            or not parsed.hostname
            or parsed.username is not None or parsed.password is not None
            or "@" in parsed.netloc
            or parsed.path not in ("", "/")
            or parsed.query or parsed.fragment
            or "\\" in value
        ):
            raise RoleError(400, "Use an HTTP(S) origin without credentials, path, query, or fragment.")
        if port is not None and not 1 <= port <= 65535:
            raise RoleError(400, "Enter a valid home server origin.")
        host = parsed.hostname
        try:
            ipaddress.ip_address(host)
        except ValueError:
            if not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", host) or host.startswith(".") or host.endswith("."):
                raise RoleError(400, "Enter a valid home server origin.") from None
        return f"{parsed.scheme.lower()}://{parsed.netloc}"

    @staticmethod
    def _validate_name(value, default):
        if value is None:
            return default
        if not isinstance(value, str) or len(value) > 100 or any(ord(c) < 32 for c in value):
            raise RoleError(400, "Server name must be 100 characters or fewer.")
        return value.strip()

    def _active_sessions(self):
        manager = self.sessions
        tracked = set(getattr(manager, "_downloads", set()) or set())
        active = getattr(manager, "_active", None)
        if active:
            tracked.add(active)
        try:
            sessions = self.store.list_sessions(200)
        except (AttributeError, TypeError):
            sessions = []
        for row in sessions:
            if row.get("state") in _ACTIVE_STATES:
                return True
        for ident in tracked:
            try:
                row = manager.status(ident)
            except (KeyError, AttributeError, TypeError):
                row = None
            if row and row.get("state") in _ACTIVE_STATES:
                return True
        return False

    @staticmethod
    def _read_response(response, limit):
        try:
            status = response.getcode() if hasattr(response, "getcode") else getattr(response, "status", 200)
            headers = getattr(response, "headers", {})
            body = response.read(limit + 1)
            if len(body) > limit:
                raise RoleError(502, "Home server response exceeded the size limit.")
            content_type = headers.get("Content-Type", "application/json; charset=utf-8")
            return status, body, content_type
        finally:
            close = getattr(response, "close", None)
            if close:
                close()

    def _request(self, method, url, body=None, *, limit, timeout):
        headers = {"Accept": "application/json, image/*"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            response = self._transport.open(request, timeout=timeout)
        except urllib.error.HTTPError as error:
            response = error
        except (urllib.error.URLError, OSError, TimeoutError, ValueError) as error:
            raise RoleError(502, "Home server is unavailable.") from error
        try:
            status, raw, content_type = self._read_response(response, limit)
        except RoleError:
            raise
        except (OSError, TimeoutError, ValueError) as error:
            raise RoleError(502, "Home server response could not be read.") from error
        return status, raw, content_type

    def _probe(self, origin):
        version_status, version_raw, _ = self._request(
            "GET", origin + "/api/version", limit=_PROBE_LIMIT, timeout=_PROBE_TIMEOUT
        )
        state_status, state_raw, _ = self._request(
            "GET", origin + "/api/state", limit=_PROBE_LIMIT, timeout=_PROBE_TIMEOUT
        )
        if version_status != 200 or state_status != 200:
            raise RoleError(502, "Home server version/state read probe failed.")
        try:
            version = json.loads(version_raw)
            state = json.loads(state_raw)
        except (json.JSONDecodeError, UnicodeDecodeError, TypeError):
            raise RoleError(422, "Home server returned an unsupported version or state response.") from None
        if not isinstance(version, dict) or not isinstance(state, dict):
            raise RoleError(422, "Home server returned an unsupported version or state response.")
        core = version.get("core")
        proto = version.get("proto")
        if (
            not isinstance(core, str) or not _CORE_VERSION.fullmatch(core)
            or isinstance(proto, bool) or proto != 1
            or not isinstance(state.get("cast"), dict)
        ):
            raise RoleError(422, "Unsupported home server; expected tinyTV native core 0.2.x, proto 1, and cast state.")

    def _commit(self, updates):
        lock = getattr(self.store, "_lock", self._lock)
        db = getattr(self.store, "_db", None)
        if db is not None:
            with lock:
                db.execute("BEGIN IMMEDIATE")
                try:
                    for key, value in updates.items():
                        self.store.set_setting(key, value)
                    db.commit()
                except Exception:
                    db.rollback()
                    raise
            return
        previous = {key: self._get(key, None) for key in updates}
        written = []
        try:
            for key, value in updates.items():
                self.store.set_setting(key, value)
                written.append(key)
        except Exception:
            for key in written:
                old = previous[key]
                if old is not None:
                    self.store.set_setting(key, old)
            raise

    def update_connection(self, body):
        if not isinstance(body, dict) or set(body) - {"app_role", "server_url", "server_name"}:
            raise RoleError(400, "Only app_role, server_url, and server_name are supported.")
        target = body.get("app_role")
        if target not in ROLES:
            raise RoleError(400, "Choose connect_home, standalone, or remote_only.")
        previous_role = self.role
        previous_url = self._home_url()
        updates = {"app_role": target}
        new_url = previous_url
        new_name = self._get("server_name", "") or ""
        if target == "connect_home":
            raw_url = body.get("server_url", previous_url)
            if not raw_url:
                raise RoleError(400, "Choose a home server origin before connecting.")
            new_url = self._validate_url(raw_url)
            default_name = urllib.parse.urlsplit(new_url).hostname or "Home server"
            new_name = self._validate_name(body.get("server_name"), default_name)
        elif "server_url" in body:
            new_url = self._validate_url(body["server_url"])
            new_name = self._validate_name(body.get("server_name"), new_name)

        connection_changed = target == "connect_home" and (new_url != previous_url or target != previous_role)
        if (target != previous_role or connection_changed) and self._active_sessions():
            raise RoleError(409, "Stop active media sessions before changing the app role or home server.")
        if target == "connect_home":
            self._probe(new_url)
            updates.update(server_url=new_url, server_name=new_name)
        elif "server_url" in body:
            updates.update(server_url=new_url, server_name=new_name)
        try:
            self._commit(updates)
        except Exception as error:
            raise RoleError(500, "The role settings could not be saved.") from error
        self._last_status = "ready" if target == "connect_home" else "local"
        return self.snapshot()

    @staticmethod
    def local_path(path):
        return path in _LOCAL_API_PATHS or path.startswith("/api/onboarding/")

    @staticmethod
    def compatible_path(method, path):
        if method == "GET":
            return path in {"/api/state", "/api/version", "/api/page", "/poster"} or (
                bool(_SAFE_KINO_PATH.fullmatch(path)) and ".." not in path.split("/")
            )
        if method == "POST":
            return path in _REMOTE_POST_PATHS or (
                bool(_SAFE_KINO_PATH.fullmatch(path))
                and ".." not in path.split("/")
                and path != "/api/kino/kids/sync"
            )
        return False

    def should_proxy(self, method, path):
        return self.role == "connect_home" and not self.local_path(path)

    @staticmethod
    def _path_limit(path):
        return _IMAGE_LIMIT if path == "/poster" else _JSON_LIMIT

    def proxy(self, method, request_target, body=None):
        parsed = urllib.parse.urlsplit(request_target)
        path = parsed.path
        if not self.compatible_path(method, path):
            raise RoleError(501, "This API route is not supported by the selected home server.")
        if len(request_target) > 4096 or parsed.fragment or "\\" in request_target:
            raise RoleError(400, "Invalid backend request path.")
        origin = self._home_url()
        if not origin:
            self._last_status = "unconfigured"
            raise RoleError(503, "Choose a home server before using this route.")
        payload = None
        if body is not None:
            try:
                payload = json.dumps(body, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
            except (TypeError, ValueError, OverflowError):
                raise RoleError(400, "Invalid backend request body.") from None
            if len(payload) > _JSON_LIMIT:
                raise RoleError(413, "Backend request body exceeded the size limit.")
        url = origin + path + (("?" + parsed.query) if parsed.query else "")
        try:
            status, raw, content_type = self._request(
                method, url, payload, limit=self._path_limit(path), timeout=_TIMEOUT
            )
        except RoleError:
            self._last_status = "unavailable"
            raise
        if 300 <= status < 400:
            self._last_status = "unavailable"
            raise RoleError(502, "Home server redirects are not followed.")
        if not 200 <= status < 300:
            self._last_status = "ready"
        else:
            self._last_status = "ready"
        if path == "/poster" and status == 200 and not content_type.lower().startswith("image/"):
            raise RoleError(502, "Home server returned an unsupported cover response.")
        return status, raw, content_type


def remote_only_rejection(method, path, body):
    """Return a message for local media/search mutations forbidden by remote_only."""
    if method != "POST":
        return None
    if path in {"/api/search", "/api/search/jobs", "/api/sessions"}:
        return "Media jobs are disabled in remote_only."
    if re.fullmatch(r"/api/search/jobs/[A-Za-z0-9_-]{1,100}", path):
        return "Media jobs are disabled in remote_only."
    if re.fullmatch(r"/api/sessions/[A-Za-z0-9_-]{1,100}", path):
        action = body.get("action") if isinstance(body, dict) else None
        if action in {"start", "pause", "resume", "stop", "checkpoint"}:
            return "Media sessions are disabled in remote_only."
    if path == "/api/kino/torrents":
        return "Search jobs are disabled in remote_only."
    if path.startswith("/api/kino/"):
        command = path.removeprefix("/api/kino/")
        if command in {
            "play", "stream", "resume", "step", "next/play", "torrent/use",
            "media/play", "media/phone", "media/progress", "download/add",
            "download/play", "download/pause", "download/remove", "here/start",
            "prepare", "phone/torrent", "buffer/play", "buffer/cancel", "refresh",
        }:
            return "Media jobs and playback are disabled in remote_only."
    return None
