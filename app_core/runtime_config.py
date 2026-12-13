"""Private, whitelisted runtime configuration for minisTV.

Secrets are only accepted from explicit environment keys and stored in .local;
never log or commit this file. The caller should pass only its authorized env.
"""
from __future__ import annotations
import ipaddress
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.parse
from pathlib import Path

CONFIG_KEYS = frozenset({
    "MINIS_TV_IP", "MINIS_TV_HOST_IP", "MINIS_TV_BIND_IP",
    "MINIS_TV_CERT", "MINIS_TV_KEY", "MINIS_TV_CLIENT_ID",
    "MINIS_TV_MQTT_USER", "MINIS_TV_MQTT_PASSWORD",
    "MINIS_TV_PANEL_PORT", "MINIS_TV_SOURCE_PORT", "MINIS_TV_STREAM_PORT",
    "MINIS_TV_STATE_DIR", "MINIS_TV_LEGACY_STATE_DIR",
    "MINIS_TV_SOURCE", "MINIS_TV_AUDIO_URL",
    "MINIS_TV_NODE", "MINIS_TV_FFMPEG", "NODE_BIN", "FFMPEG_BIN",
    "MINIS_TV_WAKE_MAC", "MINIS_TV_WAKE_BROADCAST",
    "MINIS_TV_MODE", "MINIS_TV_NAME",
    "MINIS_TV_CONTROL_URL", "MINIS_TV_RENDERING_URL",
    "MINIS_TV_CATALOG_BASE", "MINIS_TV_TMDB_KEY",
    "MINIS_TV_TINYSEARCH_URL", "MINIS_TV_UI_LANG",
})
_SECRET_KEYS = {"MINIS_TV_MQTT_PASSWORD", "MINIS_TV_TMDB_KEY"}
_IP_KEYS = {"MINIS_TV_IP", "MINIS_TV_HOST_IP", "MINIS_TV_BIND_IP"}
_URL_KEYS = {"MINIS_TV_CONTROL_URL", "MINIS_TV_RENDERING_URL", "MINIS_TV_CATALOG_BASE", "MINIS_TV_TINYSEARCH_URL"}


def _valid(key: str, value: object) -> bool:
    if not isinstance(value, str) or not value or len(value) > 4096 or "\x00" in value:
        return False
    if key in _IP_KEYS:
        if value.startswith("-"):
            return False
        try:
            ipaddress.ip_address(value)
            return True
        except ValueError:
            return bool(re.fullmatch(r"[A-Za-z0-9.-]{1,253}", value))
    if key.endswith("_PORT"):
        return value.isdecimal() and 1024 <= int(value) <= 65535
    if key in {"MINIS_TV_CERT", "MINIS_TV_KEY"}:
        return Path(value).is_absolute()
    if key in _URL_KEYS:
        try:
            p = urllib.parse.urlsplit(value)
            return p.scheme in ("http", "https") and bool(p.hostname) and not p.username and not p.password
        except ValueError:
            return False
    return True


def _wifi_details() -> dict:
    """en0 IPv4 + subnet: Alpine `ip addr` first (Minis/iSH), macOS `ifconfig` fallback."""
    ip_bin = shutil.which("ip")
    if ip_bin:
        try:
            text = subprocess.check_output([ip_bin, "addr", "show", "en0"], text=True, stderr=subprocess.DEVNULL, timeout=2)
            m = re.search(r"\binet (\d+(?:\.\d+){3})/(\d+)", text)
            if m:
                net = ipaddress.ip_network(f"{m.group(1)}/{m.group(2)}", strict=False)
                return {"ip": m.group(1), "prefix": net.prefixlen, "subnet": str(net)}
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    ifc = shutil.which("ifconfig")
    if ifc:
        try:
            text = subprocess.check_output([ifc, "en0"], text=True, stderr=subprocess.DEVNULL, timeout=2)
            m = re.search(r"\binet (\d+(?:\.\d+){3})\s+netmask\s+(0x[0-9a-fA-F]+|\d+(?:\.\d+){3})", text)
            if m:
                mask = str(ipaddress.IPv4Address(int(m.group(2), 16))) if m.group(2).startswith("0x") else m.group(2)
                net = ipaddress.ip_network(f"{m.group(1)}/{mask}", strict=False)
                return {"ip": m.group(1), "prefix": net.prefixlen, "subnet": str(net)}
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    return {"ip": None, "prefix": None, "subnet": None}


def _wifi_ip() -> str | None:
    # Do not confuse the cellular/default route with the Wi-Fi LAN interface.
    return _wifi_details().get("ip")


def detect_wifi_network() -> dict:
    d = _wifi_details()
    addr = _wifi_ip()
    if not addr:
        return {"ip": "127.0.0.1", "prefix": None, "subnet": None, "on_wifi": False, "interface": "en0"}
    if d.get("ip") != addr:
        d = {"prefix": 24, "subnet": str(ipaddress.ip_network(f"{addr}/24", strict=False))}
    return {"ip": addr, "prefix": d["prefix"], "subnet": d["subnet"], "on_wifi": True, "interface": "en0"}


def _path(state_dir=None) -> Path:
    root = Path(state_dir or os.environ.get("MINIS_TV_STATE_DIR") or Path(__file__).resolve().parents[1] / ".local").expanduser()
    return root / "runtime-env.json"


def save_runtime_env(env=None, state_dir=None) -> Path:
    """Persist only whitelisted values from an explicitly supplied environment."""
    source = os.environ if env is None else env
    data = {k: source[k] for k in CONFIG_KEYS if k in source and _valid(k, source[k])}
    path = _path(state_dir)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try: path.parent.chmod(0o700)
    except OSError: pass
    fd, tmp = tempfile.mkstemp(prefix=".runtime-env-", dir=str(path.parent))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, separators=(",", ":")); f.write("\n"); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, path)
        path.chmod(0o600)
    finally:
        try: os.unlink(tmp)
        except FileNotFoundError: pass
    return path


def load_runtime_env(state_dir=None, environ=None, discover_wifi=True) -> dict[str, str]:
    """Merge persisted authorized settings, then current env (current wins)."""
    target = os.environ if environ is None else environ
    path = _path(state_dir)
    loaded = {}
    try:
        if path.stat().st_mode & 0o077:
            raise PermissionError("runtime config permissions must be 0600")
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            loaded = {k: v for k, v in raw.items() if k in CONFIG_KEYS and _valid(k, v)}
    except (OSError, ValueError, TypeError):
        pass
    merged = {**loaded, **{k: target[k] for k in CONFIG_KEYS if k in target and _valid(k, target[k])}}
    if discover_wifi:
        addr = _wifi_ip()
        if addr:
            merged["MINIS_TV_HOST_IP"] = addr; merged["MINIS_TV_BIND_IP"] = addr
        elif "MINIS_TV_HOST_IP" not in target:
            merged["MINIS_TV_HOST_IP"] = "127.0.0.1"; merged["MINIS_TV_BIND_IP"] = "127.0.0.1"
    target.update(merged)
    return merged


persist_config = save_runtime_env
