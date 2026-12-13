"""First-run wizard: Wi-Fi check, TV discovery, diagnostic questionnaire, test clip, choice of target."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

from .dlna_client import DlnaClient
from .runtime_config import detect_wifi_network
from .tv_compatibility import annotate_discovered_devices, assess_device
from .tv_discovery import discover_tvs, inspect_tv

MODES = ("dlna", "screen", "phone")
HOST_RE = re.compile(r"[A-Za-z0-9.:-]{1,253}")


def _null_ts():
    # Valid MPEG-TS (sync byte 0x47, null PID 0x1FFF) used only when no ffmpeg exists (tests / bare shells).
    return (b"\x47\x1f\xff\x10" + b"\xff" * 184) * 2000


def build_test_clip(path, ffmpeg=None):
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    binary = ffmpeg or shutil.which(os.environ.get("FFMPEG_BIN", "ffmpeg-ish")) or shutil.which("ffmpeg")
    if binary:
        cmd = [binary, "-y", "-hide_banner", "-loglevel", "error",
               "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=25:duration=6",
               "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=6",
               "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-f", "mpegts", str(path)]
        try:
            if subprocess.run(cmd, capture_output=True, timeout=30).returncode == 0 and path.stat().st_size > 10_000:
                return path, True
        except (OSError, subprocess.SubprocessError):
            pass
    path.write_bytes(_null_ts())
    return path, False


class OnboardingManager:
    def __init__(self, store, dlna_factory=None, discover_fn=None, inspect_fn=None, wifi_fn=None, ffmpeg=None, on_select=None, state_dir=None):
        self.store = store
        self.dlna_factory = dlna_factory or DlnaClient
        self.discover_fn = discover_fn or discover_tvs
        self.inspect_fn = inspect_fn or inspect_tv
        self.wifi_fn = wifi_fn or detect_wifi_network
        self.ffmpeg = ffmpeg
        self.on_select = on_select
        self.state_dir = Path(state_dir or os.environ.get("MINIS_TV_STATE_DIR") or Path(__file__).resolve().parents[1] / ".local")
        self._server = None
        self._lock = threading.Lock()
        self._test_in_flight = False
        self._test_attempts = {}

    def tv(self):
        g = self.store.get_setting
        ip = g("tv_ip", "") or os.environ.get("MINIS_TV_IP", "")
        ip = "" if ip in ("127.0.0.1", "localhost") else ip
        ctrl = g("tv_control_url", "") or os.environ.get("MINIS_TV_CONTROL_URL", "")
        return {"ip": ip, "name": g("tv_name", "") or os.environ.get("MINIS_TV_NAME", ""), "brand": g("tv_brand", ""),
                "manufacturer": g("tv_manufacturer", ""), "model": g("tv_model", ""),
                "udn": g("tv_udn", ""), "room": g("tv_room", ""),
                "mode": g("tv_mode", "") or os.environ.get("MINIS_TV_MODE", "") or ("dlna" if ip or ctrl else "phone"),
                "control_url": ctrl, "rendering_url": g("tv_rendering_url", "") or os.environ.get("MINIS_TV_RENDERING_URL", ""),
                "wake_mac": g("tv_wake_mac", "") or os.environ.get("MINIS_TV_WAKE_MAC", "")}

    def status(self):
        wifi, tv = self.wifi_fn(), self.tv()
        done = bool(self.store.get_setting("onboarding_done", False))
        compat = assess_device(tv)
        video_verified = bool(self.store.get_setting("tv_video_verified", False))
        viewer_name = str(self.store.get_setting("viewer_name", "") or "")
        ev = compat["evidence"]
        if wifi.get("permission_denied") or not wifi.get("on_wifi"):
            wizard_state = "no_permission"
        elif not done:
            wizard_state = "tv_not_found"
        elif tv["mode"] == "dlna" and not video_verified:
            wizard_state = "remote_ready_video_untested" if (ev["dlna_transport"]["available"] or ev["dlna_volume"]["available"]) else "tv_found_awaiting_confirm"
        else:
            wizard_state = "ready"
        return {"configured": done, "step": "done" if done else ("wifi" if not wifi.get("on_wifi") else "discover"),
                "wizard_state": wizard_state, "viewer_name": viewer_name,
                "wifi": wifi, "tv": tv, "mode": tv["mode"], "compatibility": compat,
                "video_verified": video_verified, "power_test_allowed": False,
                "capabilities": {"dlna": bool(tv["ip"] or tv["control_url"]), "volume": bool(tv["rendering_url"]),
                                 "dlna_transport": ev["dlna_transport"]["available"],
                                 "dlna_volume": ev["dlna_volume"]["available"],
                                 "wake": ev["wake"]["available"],
                                 "screen": True, "phone": True,
                                 "hisense_mqtt": bool(os.environ.get("MINIS_TV_CERT") and os.environ.get("MINIS_TV_KEY"))}}

    def scan(self, manual_ip=None, port=None):
        wifi = self.wifi_fn()
        saved = self.tv()
        if manual_ip:
            ip = str(manual_ip).strip()
            if not HOST_RE.fullmatch(ip) or ip.startswith("-"):
                raise ValueError("Невірна адреса ТВ")
            d = self.inspect_fn(ip, port_hint=port)
            devices = annotate_discovered_devices([d] if d else [], saved_tv=saved)
            return {"wifi": wifi, "devices": devices, "ssdp_blocked": False, "manual": True,
                    "wizard_state": "tv_found_awaiting_confirm" if devices else "tv_not_found"}
        if wifi.get("permission_denied") or not wifi.get("on_wifi"):
            return {"wifi": wifi, "devices": [], "ssdp_blocked": False, "wizard_state": "no_permission",
                    "hint": "iPhone не в Wi-Fi. Підключіться до тієї ж мережі, що й ТВ, або дивіться на iPhone."}
        found = self.discover_fn(subnet=wifi.get("subnet"), host_ip=wifi.get("ip"))
        devices = annotate_discovered_devices(found.get("devices") or [], saved_tv=saved)
        return {"wifi": wifi, **found, "devices": devices,
                "wizard_state": "tv_found_awaiting_confirm" if devices else "tv_not_found"}

    @staticmethod
    def diagnose(a):
        if not isinstance(a, dict):
            raise ValueError("answers must be an object")
        pref = str(a.get("target_preference") or "").lower()
        brand = str(a.get("tv_brand") or "").strip() or "ваш ТВ"
        if pref in ("phone", "airplay"):
            return {"status": "ready", "recommended_mode": "phone", "actions": [
                "Дивіться на iPhone. Для Apple TV / AirPlay-телевізора натисніть AirPlay у плеєрі."]}
        if pref == "screen" or a.get("vpn_or_ap_isolation") is True or a.get("dlna_supported") is False:
            return {"status": "ready", "recommended_mode": "screen", "actions": [
                "Відкрийте браузер на ТВ і введіть адресу приймача (показана нижче).",
                "Телефон стане пультом: фільм грає в браузері ТВ, без DLNA.",
                "Гостьовий Wi-Fi чи готельна мережа часто блокують DLNA, а браузер працює."]}
        steps = []
        if a.get("tv_on") is False:
            steps.append("Увімкніть ТВ. Для увімкнення з телефону задайте MAC-адресу ТВ (Wake-on-LAN).")
        if a.get("same_wifi") is False:
            steps.append("Підключіть iPhone і ТВ до одного Wi-Fi (не гостьового) і вимкніть VPN на iPhone.")
        if a.get("popup_seen") is False:
            steps.append(f"У налаштуваннях {brand} увімкніть DLNA / Media Renderer / Screen Share / «Керування з мобільного».")
        if a.get("popup_seen") is True:
            steps.append("На ТВ виберіть «Дозволити» пультом, потім надішліть тест ще раз.")
        if not steps:
            steps.append("Надішліть тестовий кліп і, якщо ТВ спитає, дозвольте підключення.")
        steps.append("Якщо ТВ так і не з'являється, введіть його IP вручну (Налаштування ТВ, Мережа) або виберіть режим браузера ТВ.")
        return {"status": "check", "recommended_mode": "dlna", "actions": steps}

    def select(self, p):
        if not isinstance(p, dict):
            raise ValueError("payload must be an object")
        ip = str(p.get("ip") or "").strip()
        ctrl = str(p.get("control_url") or "").strip()[:1024]
        mode = str(p.get("mode") or ("dlna" if ip or ctrl else "phone")).lower()
        if mode not in MODES:
            raise ValueError("mode must be dlna, screen or phone")
        if ip and (not HOST_RE.fullmatch(ip) or ip.startswith("-")):
            raise ValueError("Невірна адреса ТВ")
        mac = str(p.get("wake_mac") or p.get("mac") or "").strip()
        if mac and not re.fullmatch(r"[0-9A-Fa-f]{2}([:-]?[0-9A-Fa-f]{2}){5}", mac):
            raise ValueError("Невірна MAC-адреса")
        upd = {"tv_ip": ip, "tv_name": str(p.get("name") or ip or {"screen": "Браузер ТВ", "phone": "Цей iPhone"}.get(mode, "ТВ"))[:120],
               "tv_brand": str(p.get("brand") or "")[:40],
               "tv_manufacturer": str(p.get("manufacturer") or "").strip()[:80],
               "tv_model": str(p.get("model") or "").strip()[:80],
               "tv_udn": str(p.get("udn") or "").strip()[:160],
               "tv_room": str(p.get("room") or "").strip()[:60],
               "tv_mode": mode, "tv_control_url": ctrl,
               "tv_rendering_url": str(p.get("rendering_url") or "").strip()[:1024], "tv_wake_mac": mac,
               "tv_video_verified": False, "onboarding_done": True}
        if "viewer_name" in p and p.get("viewer_name") is not None:
            vname = "".join(ch for ch in str(p.get("viewer_name")) if ord(ch) >= 32).strip()[:80]
            upd["viewer_name"] = vname
        for k, v in upd.items():
            self.store.set_setting(k, v)
        if self.on_select:
            self.on_select(upd)
        return self.status()

    def stop_test(self, verified=False):
        with self._lock:
            srv, self._server = self._server, None
        if srv:
            srv.shutdown(); srv.server_close()
        if verified:
            self.store.set_setting("tv_video_verified", True)

    def send_test(self, host_ip=None, attempt_id=None):
        tv = self.tv()
        if not tv["ip"] and not tv["control_url"]:
            raise ValueError("Спершу виберіть телевізор")
        lan = host_ip or self.wifi_fn().get("ip") or "127.0.0.1"
        if lan in ("127.0.0.1", "localhost", "::1"):
            raise ValueError("Для тесту на ТВ iPhone має бути в Wi-Fi")
        token = str(attempt_id).strip()[:64] if attempt_id else ""
        with self._lock:
            if token and token in self._test_attempts:
                return {**self._test_attempts[token], "duplicate_prevented": True}
            if self._test_in_flight:
                return {"ok": False, "in_flight": True, "duplicate_prevented": True,
                        "message": "Тестова команда вже надсилається. Зачекайте завершення, щоб не дублювати команду ТВ."}
            self._test_in_flight = True
        try:
            clip, real = build_test_clip(self.state_dir / "onboarding-test.ts", self.ffmpeg)
            data = clip.read_bytes()
            self.stop_test()

            class H(BaseHTTPRequestHandler):
                def log_message(self, *a): pass
                def _head(self):
                    self.send_response(200)
                    for k, v in (("Content-Type", "video/mp2t"), ("Content-Length", str(len(data))), ("Accept-Ranges", "none"),
                                 ("transferMode.dlna.org", "Streaming"), ("contentFeatures.dlna.org", "DLNA.ORG_OP=00;DLNA.ORG_CI=0")):
                        self.send_header(k, v)
                    self.end_headers()
                def do_HEAD(self): self._head()
                def do_GET(self):
                    self._head()
                    try: self.wfile.write(data)
                    except OSError: pass

            srv = ThreadingHTTPServer((lan, 0), H)
            with self._lock:
                self._server = srv
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            url = f"http://{lan}:{srv.server_port}/minis-test.ts"
            client = self.dlna_factory(host=tv["ip"], control_url=tv["control_url"], rendering_url=tv["rendering_url"])
            try:
                client.set_uri(url, title="minisTV тест")
                client.play()
            except Exception as e:
                self.stop_test()
                return {"ok": False, "clip_url": url, "message": "ТВ не прийняв тест: " + str(e)[:160]}
            res = {"ok": True, "clip_url": url, "real_video": real,
                   "message": "Тест надіслано. Бачите кольорові смуги й чуєте тон? Якщо ТВ питає дозвіл, натисніть «Дозволити»."}
            if token:
                with self._lock:
                    if len(self._test_attempts) >= 32:
                        self._test_attempts.pop(next(iter(self._test_attempts)))
                    self._test_attempts[token] = dict(res)
            return res
        finally:
            with self._lock:
                self._test_in_flight = False
