"""Per-host pacing, challenge detection and provider health shared by all providers."""
from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

SAFARI_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
             "(KHTML, like Gecko) Version/17.4 Safari/605.1.15")
CHALLENGE_MARKERS = ("captcha", "cf-chl", "challenge-platform", "verify you are human", "just a moment...",
                     "anubis", "проверяем, что вы не бот", "що ви не бот", "підтвердіть, що ви не робот", "attention required")


def is_challenge(text, status=200):
    if status in (403, 429, 503):
        return True
    low = str(text or "")[:40000].lower()
    return any(m in low for m in CHALLENGE_MARKERS)


class Blocked(RuntimeError):
    """Host answered with a challenge or refusal; it is paused, never bypassed."""


class HostPacer:
    """One page request per host per `page_gap` seconds (persisted across restarts) + cooldowns after refusals."""

    def __init__(self, state_path=None, page_gap=10.0, segment_gap=2.0, silent_cooldown=600.0, block_cooldown=1800.0, clock=time.time, sleep=time.sleep):
        self.path = Path(state_path) if state_path else None
        self.page_gap, self.segment_gap = page_gap, segment_gap
        self.silent_cooldown, self.block_cooldown = silent_cooldown, block_cooldown
        self.clock, self.sleep = clock, sleep
        self.lock = threading.Lock()
        self.state = {}
        if self.path:
            try:
                self.state = json.loads(self.path.read_text())
            except (OSError, ValueError):
                self.state = {}

    def _save(self):
        if not self.path:
            return
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), prefix=".pace-")
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump(self.state, f)
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def paused_until(self, host):
        return float(self.state.get(host, {}).get("paused_until", 0))

    def wait(self, host, kind="page"):
        with self.lock:
            now = self.clock()
            if self.paused_until(host) > now:
                raise Blocked(f"{host} paused after a refusal; retry later")
            gap = self.page_gap if kind == "page" else self.segment_gap
            last = float(self.state.get(host, {}).get("last", 0))
            delay = max(0.0, last + gap - now)
            self.state.setdefault(host, {})["last"] = now + delay
            self._save()
        if delay:
            self.sleep(delay)

    def report(self, host, state, why="", n=None):
        with self.lock:
            rec = self.state.setdefault(host, {})
            rec.update(state=state, why=str(why)[:160], at=self.clock())
            if n is not None:
                rec["n"] = n
            if state == "check" or state == "refused":
                rec["paused_until"] = self.clock() + self.block_cooldown
            elif state == "silent":
                rec["paused_until"] = self.clock() + self.silent_cooldown
            else:
                rec.pop("paused_until", None)
            self._save()

    def health(self):
        with self.lock:
            return {h: {k: v for k, v in r.items() if k != "last"} for h, r in self.state.items()}


def fetch(url, pacer=None, kind="page", headers=None, timeout=12, max_bytes=4_000_000, opener=None):
    """GET with pacing + challenge detection. Returns (status, text). Raises Blocked on challenge/refusal."""
    host = urllib.parse.urlsplit(url).hostname or ""
    if pacer:
        pacer.wait(host, kind)
    h = {"User-Agent": SAFARI_UA, "Accept": "*/*", "Accept-Language": "uk,en;q=0.8"}
    h.update(headers or {})
    req = urllib.request.Request(url, headers=h)
    try:
        if opener:
            status, raw = opener(req, timeout)
        else:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                status, raw = r.status, r.read(max_bytes)
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read(65536) if hasattr(e, "read") else b""
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        if pacer:
            pacer.report(host, "silent", type(e).__name__)
        raise
    text = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
    if status != 404 and is_challenge(text, status):
        if pacer:
            pacer.report(host, "check" if status not in (403, 429) else "refused", f"status {status}")
        raise Blocked(f"{host}: verification or refusal (status {status})")
    if pacer and kind == "page":
        pacer.report(host, "ok")
    return status, text
