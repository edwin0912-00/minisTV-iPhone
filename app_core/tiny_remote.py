"""Universal remote adapter: optional brand remote (MQTT) + standalone DLNA transport/volume for any TV."""
from __future__ import annotations

import math
import os
import re
import socket
import threading
import time
import xml.etree.ElementTree as ET

from .dlna_client import DlnaClient, parse_clock, xml_map

KEYS = {"KEY_UP", "KEY_DOWN", "KEY_LEFT", "KEY_RIGHT", "KEY_OK", "KEY_BACK", "KEY_RETURNS", "KEY_HOME", "KEY_MENU",
        "KEY_VOLUMEUP", "KEY_VOLUMEDOWN", "KEY_MUTE", "KEY_EXIT", "KEY_PLAY", "KEY_PAUSE", "KEY_STOP", "KEY_POWER", "KEY_LEFTMOUSEKEYS"}
WAKE_PROBE_PORTS = (36669, 38400, 8001, 8060, 3000, 1925)


class RemoteBridge:
    def __init__(self, state_provider, status, playback, soap, tv_command, dlna_provider=None):
        self.state_provider = state_provider; self.status = status; self.playback = playback
        self.soap = soap; self.tv_command = tv_command; self.dlna_provider = dlna_provider
        self.lock = threading.RLock(); self.cached = None; self.checked = 0

    def _setting(self, s, key, env):
        return s.store.get_setting(key, "") or os.environ.get(env, "")

    def _dlna(self, s):
        if self.dlna_provider:
            return self.dlna_provider(s)
        host, ctrl = self._setting(s, "tv_ip", "MINIS_TV_IP"), self._setting(s, "tv_control_url", "MINIS_TV_CONTROL_URL")
        if not host and not ctrl:
            return None
        return DlnaClient(host=host, control_url=ctrl, rendering_url=self._setting(s, "tv_rendering_url", "MINIS_TV_RENDERING_URL"))

    def state(self, s=None):
        s = s or self.state_provider()
        with self.lock:
            if self.cached is None or time.monotonic() - self.checked > 5:
                try: self.cached = self.status().get("tv", {})
                except Exception: self.cached = {"connected": False, "volume": None}
                self.checked = time.monotonic()
            tv = dict(self.cached)
        mqtt = bool(tv.get("connected"))
        result = s.tiny().state()
        result.update(connected=mqtt, offline=not mqtt, volume=tv.get("volume") or 0, transport="mqtt" if mqtt else "")
        # DLNA is probed on its own: a TV without a paired brand remote is still a working TV.
        try:
            position = xml_map(self.soap("GetPositionInfo", read=True))
            transport = xml_map(self.soap("GetTransportInfo", read=True))
            if transport.get("CurrentTransportState") or position.get("TrackURI") or position.get("RelTime"):
                result.update(connected=True, offline=False, transport="mqtt+dlna" if mqtt else "dlna")
            if position.get("TrackURI"):
                title = None
                try:
                    title = next((e.text for e in ET.fromstring(position.get("TrackMetaData") or "<x/>").iter() if e.tag.split("}")[-1] == "title"), None)
                except ET.ParseError:
                    pass
                result["cast"].update(title=title or result["cast"].get("title") or "Відео на ТВ", position=parse_clock(position.get("RelTime")),
                                      duration=parse_clock(position.get("TrackDuration")), playing=transport.get("CurrentTransportState") == "PLAYING",
                                      status="", target="tv", progress=-1)
        except Exception:
            pass
        if not mqtt:
            d = self._dlna(s)
            if d and d.rendering_url:
                try:
                    v = d.get_volume()
                    if v is not None:
                        result.update(volume=v, connected=True, offline=False)
                except Exception:
                    pass
        result["tv_name"] = self._setting(s, "tv_name", "MINIS_TV_NAME")
        result["tv_mode"] = self._setting(s, "tv_mode", "MINIS_TV_MODE") or ("dlna" if result["connected"] else "phone")
        for k, v in (("apps", []), ("sources", []), ("shortcuts", []), ("picture", {}), ("movie", {"on": False}), ("sound", {"preset": "original", "bands": [0] * 5})):
            result.setdefault(k, v)
        return result

    def _session(self, s):
        m = s.sessions; sid = getattr(m, "_active", None); x = m.status(sid) if sid else None
        if x and x.get("state") in ("playing", "paused", "buffering", "acquiring") and x.get("progress", {}).get("target") == "tv":
            return m, sid, x
        return m, None, None

    def _dlna_volume(self, s, fn):
        d = self._dlna(s)
        if not d or not d.rendering_url:
            return False
        try:
            fn(d); self.checked = 0; return True
        except Exception:
            return False

    def command(self, command, body):
        s = self.state_provider(); m, sid, session = self._session(s)
        if command == "key":
            key = body.get("key")
            if key not in KEYS:
                return {"error": "Ця кнопка не підтримується"}
            ok, _ = self.tv_command(key)
            if ok:
                return self.state(s)
            if key == "KEY_POWER":
                return self.command("power", {})
            if key == "KEY_PLAY":
                return self.command("cast/pause", {"play": True})
            if key == "KEY_PAUSE":
                return self.command("cast/pause", {"play": False})
            if key == "KEY_STOP":
                return self.command("cast/stop", {})
            if key == "KEY_MUTE" and self._dlna_volume(s, lambda d: d.set_mute(not d.get_mute())):
                return self.state(s)
            if key in ("KEY_VOLUMEUP", "KEY_VOLUMEDOWN") and self._dlna_volume(s, lambda d: d.set_volume((d.get_volume() or 0) + (2 if key == "KEY_VOLUMEUP" else -2))):
                return self.state(s)
            return {"error": "Цю кнопку ТВ приймає лише через брендовий пульт; меню відкрийте пультом ТВ"}
        if command == "power":
            host = os.environ.get("MINIS_TV_IP") or s.store.get_setting("tv_ip", "")
            if not host:
                return {"error": "Адресу ТВ ще не налаштовано"}
            online = False
            for port in WAKE_PROBE_PORTS:
                try:
                    with socket.create_connection((host, port), timeout=.6):
                        online = True; break
                except OSError:
                    continue
            if online:
                self.checked = 0; r = self.state(s); r["wake"] = {"sent": False, "online": True, "message": "Телевізор уже в мережі"}; return r
            clean = re.sub(r"[:-]", "", str(os.environ.get("MINIS_TV_WAKE_MAC") or s.store.get_setting("tv_wake_mac", "")))
            if not re.fullmatch(r"[0-9A-Fa-f]{12}", clean):
                return {"error": "MAC-адресу мережевого пробудження ще не налаштовано"}
            broadcast = os.environ.get("MINIS_TV_WAKE_BROADCAST") or s.store.get_setting("tv_wake_broadcast", "")
            if not broadcast:
                try: broadcast = socket.inet_ntoa(socket.inet_aton(host)[:3] + b"\xff")
                except OSError: return {"error": "Не вдалося визначити домашню Wi-Fi мережу"}
            packet = b"\xff" * 6 + bytes.fromhex(clean) * 16; sent = 0
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
                udp.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                for address in (broadcast, host):
                    for port in (7, 9):
                        try: udp.sendto(packet, (address, port)); sent += 1
                        except OSError: pass
            self.checked = 0; r = self.state(s)
            r["wake"] = {"sent": bool(sent), "online": bool(r.get("connected")),
                         "message": "Пробудження надіслано; очікуємо відповіді ТВ" if sent else "iPhone не зміг надіслати мережеве пробудження"}
            if not sent: r["error"] = r["wake"]["message"]
            return r
        if command == "volume":
            v = body.get("v")
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 <= v <= 100:
                raise ValueError("Invalid volume")
            ok, _ = self.tv_command(volume=int(v))
            if ok or self._dlna_volume(s, lambda d: d.set_volume(int(v))):
                self.checked = 0; return self.state(s)
            return {"error": "Не вдалося змінити гучність"}
        if command == "cast/stop":
            m.stop(sid) if session else self.soap("Stop")
            return self.state(s)
        if command == "cast/pause":
            play = body.get("play")
            if session:
                want = (session["state"] != "playing") if play is None else bool(play)
                m.resume(sid) if want else m.pause(sid)
            else:
                if play is None:
                    play = xml_map(self.soap("GetTransportInfo", read=True)).get("CurrentTransportState") != "PLAYING"
                self.soap("Play", "<Speed>1</Speed>") if play else self.soap("Pause")
            return self.state(s)
        if command == "cast/seek":
            t = body.get("t", body.get("target"))
            if isinstance(t, bool) or not isinstance(t, (int, float)) or not math.isfinite(t):
                raise ValueError("Invalid seek")
            if session and hasattr(m, "seek"):
                m.seek(sid, max(0.0, float(t))); return self.state(s)
            p = self.playback(); t = int(max(p["minimum"], min(t, max(p["minimum"], p["maximum"] - 2)))); rel = max(0, int(t - p.get("base", 0)))
            self.soap("Seek", f"<Unit>REL_TIME</Unit><Target>{rel // 3600:02d}:{rel // 60 % 60:02d}:{rel % 60:02d}</Target>")
            return self.state(s)
        return {"error": "Ця дія поки недоступна в локальній версії"}
